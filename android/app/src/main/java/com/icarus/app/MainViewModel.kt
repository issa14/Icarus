package com.icarus.app

import android.app.Application
import android.net.Uri
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class UiState(
    val server: Server? = null,
    /** Adresse proposée sur l'écran de connexion. */
    val suggestedUrl: String = ServerUrl.LOCAL,
    val live: Live? = null,
    /** Vrai seulement quand [live] arrive en temps réel ; sinon ce sont d'anciens chiffres. */
    val online: Boolean = false,
    /** Heure des chiffres affichés, en secondes. */
    val liveAt: Long? = null,
    val connectionError: String? = null,
    val equity: List<EquityPoint> = emptyList(),
    val equityDays: Int = 7,
    val events: List<Event> = emptyList(),
    val eventsEnd: Boolean = false,
    val fills: List<Fill> = emptyList(),
    val fillsEnd: Boolean = false,
    val loadingMore: Boolean = false,
    val stats: Stats? = null,
    val targets: List<Target> = emptyList(),
    val botSettings: BotSettings? = null,
    /** Le serveur ne connaît pas les routes de la 4.1. */
    val outdated: Boolean = false,
    /** Paire dont on regarde le détail, et ses derniers ordres (nuls pendant le chargement). */
    val symbol: String? = null,
    val symbolFills: List<Fill>? = null,
    val pendingAction: String? = null,
    val exporting: Boolean = false,
    val message: String? = null,
    val connecting: Boolean = false,
    val alerts: AlertPrefs = AlertPrefs(),
    val lock: Boolean = false,
    val locked: Boolean = false,
)

class MainViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = Settings(app)
    private val _state = MutableStateFlow(
        fresh(settings.server).copy(locked = settings.lock).let { s ->
            val saved = if (s.server != null) settings.snapshot else null
            s.copy(live = saved?.live, liveAt = saved?.at)
        },
    )
    val state = _state.asStateFlow()
    private var savedAt = 0L
    private var hiddenAt: Long? = null

    private fun fresh(server: Server?) =
        UiState(server = server, suggestedUrl = settings.lastUrl, alerts = settings.alerts, lock = settings.lock)

    /** N'écrit que si l'on parle toujours du même serveur. */
    private fun updateFor(server: Server, change: (UiState) -> UiState) =
        _state.update { if (it.server == server) change(it) else it }

    /** Flux temps réel : appelé tant que l'écran est visible, annulé sinon. */
    suspend fun stream() {
        try {
            _state.map { it.server }.distinctUntilChanged().collectLatest { if (it != null) follow(it) }
        } finally {
            _state.update { it.copy(online = false) }
        }
    }

    private suspend fun follow(server: Server): Unit = coroutineScope {
        while (true) {
            val closed = CompletableDeferred<String>()
            val socket = Api(server).live(
                onData = { live -> onLive(server, live) },
                onClosed = { closed.complete(it) },
            )
            val refresh = launch {
                while (true) {
                    delay(if (refreshHistory(server)) 60_000 else 5_000)
                }
            }
            try {
                val why = closed.await()
                updateFor(server) { it.copy(connectionError = why, online = false) }
            } finally {
                refresh.cancel()
                socket.cancel()
            }
            delay(3_000)
        }
    }

    private fun onLive(server: Server, live: Live) {
        val now = System.currentTimeMillis() / 1000
        updateFor(server) { it.copy(live = live, liveAt = now, online = true, connectionError = null) }
        if (now - savedAt >= 30 && _state.value.server == server) {
            savedAt = now
            settings.saveSnapshot(live)
            settings.failures = 0
            StatusWidget.refresh(getApplication())
        }
    }

    /** Faux s'il faut réessayer bientôt, par exemple pendant le démarrage du bot. */
    private suspend fun refreshHistory(server: Server): Boolean {
        val api = Api(server)
        return try {
            val days = _state.value.equityDays
            val equity = api.equity(days)
            val events = api.events()
            val fills = api.fills()
            updateFor(server) {
                val allEvents = mergeHistory(events, it.events, Event::id)
                val allFills = mergeHistory(fills, it.fills, Fill::id)
                it.copy(
                    equity = if (it.equityDays == days) equity else it.equity,
                    // Rien d'ancien conservé : c'est cette page qui dit s'il en reste.
                    eventsEnd = if (allEvents.size == events.size) events.size < Api.PAGE else it.eventsEnd,
                    fillsEnd = if (allFills.size == fills.size) fills.size < Api.PAGE else it.fillsEnd,
                    events = allEvents, fills = allFills,
                )
            }
            val stats = api.stats()
            val targets = api.targets()
            val bot = _state.value.botSettings ?: api.settings()
            updateFor(server) { it.copy(stats = stats, targets = targets, botSettings = bot, outdated = false) }
            true
        } catch (e: ApiException) {
            // Le bandeau de connexion, piloté par le flux temps réel, dit déjà le reste.
            if (e.code == 404) updateFor(server) { it.copy(outdated = true) }
            e.code == 404
        }
    }

    fun setEquityDays(days: Int) {
        _state.update { it.copy(equityDays = days) }
        val server = _state.value.server ?: return
        viewModelScope.launch {
            try {
                val equity = Api(server).equity(days)
                updateFor(server) { if (it.equityDays == days) it.copy(equity = equity) else it }
            } catch (e: ApiException) {
                updateFor(server) { it.copy(message = e.message) }
            }
        }
    }

    fun loadMore(fills: Boolean) {
        val s = _state.value
        val server = s.server ?: return
        if (s.loadingMore) return
        val before = (if (fills) s.fills.lastOrNull()?.id else s.events.lastOrNull()?.id) ?: return
        _state.update { it.copy(loadingMore = true) }
        viewModelScope.launch {
            try {
                if (fills) {
                    val page = Api(server).fills(before)
                    updateFor(server) {
                        it.copy(fills = (it.fills + page).distinctBy(Fill::id), fillsEnd = page.size < Api.PAGE)
                    }
                } else {
                    val page = Api(server).events(beforeId = before)
                    updateFor(server) {
                        it.copy(events = (it.events + page).distinctBy(Event::id), eventsEnd = page.size < Api.PAGE)
                    }
                }
            } catch (e: ApiException) {
                updateFor(server) { it.copy(message = e.message) }
            }
            _state.update { it.copy(loadingMore = false) }
        }
    }

    fun openSymbol(symbol: String?) {
        _state.update { it.copy(symbol = symbol, symbolFills = null) }
        val server = _state.value.server ?: return
        if (symbol == null) return
        viewModelScope.launch {
            val fills = try {
                Api(server).fills(symbol = symbol, limit = 20)
            } catch (e: ApiException) {
                updateFor(server) { it.copy(message = e.message) }
                emptyList()
            }
            updateFor(server) { if (it.symbol == symbol) it.copy(symbolFills = fills) else it }
        }
    }

    /** Écrit tout l'historique d'ordres dans le fichier choisi par l'utilisateur. */
    fun exportFills(target: Uri) {
        val server = _state.value.server ?: return
        if (_state.value.exporting) return
        _state.update { it.copy(exporting = true) }
        viewModelScope.launch {
            val message = try {
                val all = mutableListOf<Fill>()
                do {
                    val page = Api(server).fills(all.lastOrNull()?.id, limit = 500)
                    all += page
                } while (page.size == 500)
                withContext(Dispatchers.IO) {
                    val out = getApplication<Application>().contentResolver.openOutputStream(target, "wt")
                        ?: throw IOException("Fichier inaccessible")
                    out.use { it.write(fillsToCsv(all).toByteArray()) }
                }
                "${all.size} ordre(s) exporté(s)"
            } catch (e: IOException) {
                "Export échoué : ${e.message}"
            }
            _state.update { it.copy(exporting = false, message = message) }
        }
    }

    fun control(action: String, done: String) {
        val server = _state.value.server ?: return
        if (_state.value.pendingAction != null) return
        _state.update { it.copy(pendingAction = action) }
        viewModelScope.launch {
            val message = try {
                val status = Api(server).control(action)
                updateFor(server) { it.copy(live = it.live?.copy(status = status)) }
                done
            } catch (e: ApiException) {
                // Une réponse perdue ne dit pas si l'ordre a été exécuté.
                if (e.message == Api.UNREACHABLE) "Pas de réponse — vérifiez les positions avant de recommencer"
                else e.message
            }
            _state.update { it.copy(pendingAction = null, message = message) }
            refreshHistory(server)
        }
    }

    fun connect(address: String, token: String) {
        val url = ServerUrl.parse(address).getOrElse { e ->
            _state.update { it.copy(message = e.message) }
            return
        }
        // Un caractère interdit dans un en-tête HTTP ferait planter la requête.
        val clean = token.trim()
        if (clean.any { it !in '!'..'~' }) {
            _state.update { it.copy(message = "Le jeton contient un caractère invalide") }
            return
        }
        _state.update { it.copy(connecting = true) }
        viewModelScope.launch {
            val server = Server(url, clean)
            try {
                Api(server).status()
                val latest = Api(server).events().maxOfOrNull { it.id } ?: 0
                settings.server = server
                // L'historique n'est pas une nouvelle, mais tout ce qui suit en est une.
                settings.lastEventId = latest
                _state.value = fresh(server)
            } catch (e: ApiException) {
                _state.update { it.copy(connecting = false, message = e.message) }
            }
        }
    }

    fun disconnect() {
        // Lue avant l'oubli : une app mise à jour n'a pas encore « last_url ».
        val url = settings.lastUrl
        settings.server = null
        savedAt = 0
        _state.value = fresh(null).copy(suggestedUrl = url)
        StatusWidget.refresh(getApplication())
    }

    fun setAlerts(prefs: AlertPrefs) {
        settings.alerts = prefs
        _state.update { it.copy(alerts = prefs) }
    }

    fun setLock(on: Boolean) {
        settings.lock = on
        _state.update { it.copy(lock = on) }
        StatusWidget.refresh(getApplication())
    }

    fun unlocked() = _state.update { it.copy(locked = false) }

    fun hidden() {
        hiddenAt = SystemClock.elapsedRealtime()
    }

    /** Reverrouille après une vraie absence, pas pour un aller-retour vers une autre app. */
    fun shown() {
        val away = SystemClock.elapsedRealtime() - (hiddenAt ?: return)
        if (away > 60_000) _state.update { it.copy(locked = it.lock) }
    }

    fun say(message: String) = _state.update { it.copy(message = message) }
    fun messageShown() = _state.update { it.copy(message = null) }
}
