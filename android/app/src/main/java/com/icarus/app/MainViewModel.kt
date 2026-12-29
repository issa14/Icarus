package com.icarus.app

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class UiState(
    val server: Server? = null,
    val live: Live? = null,
    /** Non nul quand les chiffres affichés ne sont plus rafraîchis. */
    val connectionError: String? = null,
    val equity: List<EquityPoint> = emptyList(),
    val equityDays: Int = 7,
    val events: List<Event> = emptyList(),
    val fills: List<Fill> = emptyList(),
    val pendingAction: String? = null,
    val message: String? = null,
    val connecting: Boolean = false,
)

class MainViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = Settings(app)
    private val _state = MutableStateFlow(UiState(server = settings.server))
    val state = _state.asStateFlow()

    /** Flux temps réel : appelé tant que l'écran est visible, annulé sinon. */
    suspend fun stream() = coroutineScope {
        while (true) {
            val server = _state.value.server
            if (server == null) {
                delay(300)
                continue
            }
            val closed = CompletableDeferred<String>()
            val socket = Api(server).live(
                onData = { live -> _state.update { it.copy(live = live, connectionError = null) } },
                onClosed = { closed.complete(it) },
            )
            val refresh = async {
                while (true) {
                    refreshHistory(Api(server))
                    delay(60_000)
                }
            }
            try {
                val why = closed.await()
                _state.update { if (it.server == server) it.copy(connectionError = why) else it }
            } finally {
                refresh.cancel()
                socket.cancel()
            }
            delay(3_000)
        }
    }

    private suspend fun refreshHistory(api: Api) {
        try {
            val days = _state.value.equityDays
            val equity = api.equity(days)
            val events = api.events()
            val fills = api.fills()
            _state.update {
                it.copy(
                    equity = if (it.equityDays == days) equity else it.equity,
                    events = events, fills = fills,
                )
            }
        } catch (e: ApiException) {
            // Le bandeau de connexion, piloté par le flux temps réel, le dit déjà.
        }
    }

    fun setEquityDays(days: Int) {
        _state.update { it.copy(equityDays = days) }
        val server = _state.value.server ?: return
        viewModelScope.launch { refreshHistory(Api(server)) }
    }

    fun control(action: String, done: String) {
        val server = _state.value.server ?: return
        if (_state.value.pendingAction != null) return
        _state.update { it.copy(pendingAction = action) }
        viewModelScope.launch {
            val api = Api(server)
            val message = try {
                val status = api.control(action)
                _state.update { it.copy(live = it.live?.copy(status = status)) }
                done
            } catch (e: ApiException) {
                // Une réponse perdue ne dit pas si l'ordre a été exécuté.
                if (e.message == Api.UNREACHABLE) "Pas de réponse — vérifiez les positions avant de recommencer"
                else e.message
            }
            _state.update { it.copy(pendingAction = null, message = message) }
            refreshHistory(api)
        }
    }

    fun connect(address: String, token: String) {
        val url = ServerUrl.parse(address).getOrElse { e ->
            _state.update { it.copy(message = e.message) }
            return
        }
        _state.update { it.copy(connecting = true) }
        viewModelScope.launch {
            val server = Server(url, token.trim())
            try {
                Api(server).status()
                settings.server = server
                _state.value = UiState(server = server)
            } catch (e: ApiException) {
                _state.update { it.copy(connecting = false, message = e.message) }
            }
        }
    }

    fun disconnect() {
        settings.server = null
        _state.value = UiState()
    }

    fun messageShown() = _state.update { it.copy(message = null) }
}
