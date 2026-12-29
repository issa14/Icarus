package com.icarus.app

import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

@Serializable
data class Limits(
    @SerialName("daily_loss_pct") val dailyLossPct: Double = 0.0,
    @SerialName("drawdown_pct") val drawdownPct: Double = 0.0,
)

@Serializable
data class Status(
    val state: String,
    val reason: String? = null,
    val mode: String = "",
    val strategy: String = "",
    val equity: Double? = null,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("daily_pnl") val dailyPnl: Double = 0.0,
    @SerialName("daily_pnl_pct") val dailyPnlPct: Double = 0.0,
    @SerialName("drawdown_pct") val drawdownPct: Double = 0.0,
    @SerialName("gross_exposure") val grossExposure: Double = 0.0,
    @SerialName("open_positions") val openPositions: Int = 0,
    val limits: Limits = Limits(),
    @SerialName("last_decision_at") val lastDecisionAt: Double? = null,
)

@Serializable
data class Position(
    val symbol: String,
    val side: String,
    val qty: Double,
    val entry: Double,
    val mark: Double,
    val notional: Double,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double,
    @SerialName("unrealized_pct") val unrealizedPct: Double,
    val weight: Double,
    @SerialName("target_weight") val targetWeight: Double,
)

@Serializable
data class Fill(
    val id: Long, val ts: Double, val symbol: String, val side: String, val qty: Double,
    val price: Double, val fee: Double, @SerialName("realized_pnl") val realizedPnl: Double,
    val reason: String,
)

@Serializable
data class Event(val id: Long, val ts: Double, val level: String, val message: String)

@Serializable
data class EquityPoint(val ts: Double, val equity: Double)

@Serializable
data class Live(val status: Status, val positions: List<Position>)

/** Message destiné à l'utilisateur. */
class ApiException(message: String, val unauthorized: Boolean = false) : IOException(message)

class Api(private val server: Server, private val client: OkHttpClient = shared) {

    suspend fun status(): Status = get("status")
    suspend fun fills(): List<Fill> = get("fills?limit=100")
    suspend fun events(afterId: Long = 0): List<Event> = get("events?limit=100&after_id=$afterId")
    suspend fun equity(days: Int): List<EquityPoint> = get("equity?days=$days")

    suspend fun control(action: String): Status = call(
        request("control/$action").post(ByteArray(0).toRequestBody()).build(),
        // Tout fermer envoie un ordre par position : bien plus long qu'une lecture.
        client.newBuilder().readTimeout(180, TimeUnit.SECONDS).build(),
    )

    fun live(onData: (Live) -> Unit, onClosed: (String) -> Unit): WebSocket =
        client.newWebSocket(request("ws").build(), object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                runCatching { json.decodeFromString<Live>(text) }
                    .onSuccess(onData)
                    .onFailure {
                        webSocket.cancel()
                        onClosed("Réponse illisible — l'app et le serveur ne sont pas à la même version")
                    }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
                onClosed("Connexion fermée par le serveur")
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) =
                onClosed(if (response?.code == 403) BAD_TOKEN else UNREACHABLE)
        })

    private fun request(path: String) = Request.Builder()
        .url("${server.url}/api/v1/$path")
        .header("Authorization", "Bearer ${server.token}")

    private suspend inline fun <reified T> get(path: String): T = call(request(path).build(), client)

    private suspend inline fun <reified T> call(request: Request, http: OkHttpClient): T =
        withContext(Dispatchers.IO) {
            val response = try {
                http.newCall(request).execute()
            } catch (e: IOException) {
                throw ApiException(UNREACHABLE)
            }
            response.use {
                val body = it.body?.string().orEmpty()
                when {
                    it.code == 401 -> throw ApiException(BAD_TOKEN, unauthorized = true)
                    !it.isSuccessful -> throw ApiException(detail(body) ?: "Erreur du serveur (${it.code})")
                    else -> try {
                        json.decodeFromString<T>(body)
                    } catch (e: IllegalArgumentException) {
                        throw ApiException("Cette adresse ne répond pas comme un serveur Icarus")
                    }
                }
            }
        }

    private fun detail(body: String): String? =
        runCatching { json.decodeFromString<Detail>(body).detail }.getOrNull()

    @Serializable
    private data class Detail(val detail: String)

    companion object {
        const val UNREACHABLE = "Serveur injoignable"
        const val BAD_TOKEN = "Jeton refusé par le serveur"
        private val json = Json { ignoreUnknownKeys = true }
        private val shared = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .pingInterval(15, TimeUnit.SECONDS)
            // Une redirection enverrait le jeton à un hôte que personne n'a choisi.
            .followRedirects(false)
            .build()
    }
}
