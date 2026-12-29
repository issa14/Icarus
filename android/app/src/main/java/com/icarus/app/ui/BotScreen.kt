package com.icarus.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.icarus.app.EquityPoint
import com.icarus.app.Position
import com.icarus.app.Status
import com.icarus.app.UiState
import kotlin.math.abs
import kotlin.math.max

@Composable
fun BotScreen(state: UiState, control: (String, String) -> Unit, setDays: (Int) -> Unit) {
    val live = state.live
    if (live == null) {
        Column(
            Modifier.fillMaxSize().padding(32.dp),
            Arrangement.spacedBy(16.dp, Alignment.CenterVertically), Alignment.CenterHorizontally,
        ) {
            CircularProgressIndicator()
            Text(state.connectionError?.let { "$it. Nouvel essai…" } ?: "Connexion au serveur…", color = Muted)
        }
        return
    }
    val s = live.status
    LazyColumn(
        Modifier.fillMaxSize(), contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(20.dp),
    ) {
        item { Header(s, state.connectionError) }
        item { EquityChart(state.equity, state.equityDays, setDays) }
        item { LimitsPanel(s) }
        item { Controls(s, state, control) }
        item {
            HorizontalDivider(color = Line)
            Row(Modifier.fillMaxWidth().padding(top = 16.dp), Arrangement.SpaceBetween) {
                Text("Positions", style = MaterialTheme.typography.titleMedium)
                Text("exposition ${Fmt.pct(s.grossExposure * 100)}", color = Muted)
            }
        }
        if (live.positions.isEmpty()) {
            item { Text("Aucune position ouverte. Le bot décide une fois par jour.", color = Muted) }
        }
        val scale = max(live.positions.maxOfOrNull { max(abs(it.weight), abs(it.targetWeight)) } ?: 0.0, 1e-6)
        items(live.positions, key = { it.symbol }) { PositionRow(it, scale) }
    }
}

@Composable
private fun Header(s: Status, error: String?) {
    val (label, color) = when (s.state) {
        "running" -> "En marche" to Up
        "paused" -> "En pause" to Sun
        "halted" -> "Arrêt de sécurité" to Down
        "starting" -> "Démarrage" to Muted
        else -> "En erreur" to Down
    }
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Spacer(Modifier.size(9.dp).background(if (error == null) color else Muted, CircleShape))
            Text("  $label", color = if (error == null) color else Muted)
            Text("  ·  compte ${s.mode}", color = Muted)
        }
        if (error != null) {
            Text("$error — chiffres figés, nouvel essai en cours", color = Down)
        } else {
            s.reason?.let { Text(it, color = Down) }
        }
        Text(s.equity?.let(Fmt::usd) ?: "—", style = MaterialTheme.typography.displayMedium)
        Text(
            "${Fmt.signedUsd(s.dailyPnl)}  (${Fmt.signedPct(s.dailyPnlPct)}) aujourd'hui",
            color = signColor(s.dailyPnl),
        )
    }
}

@Composable
private fun EquityChart(points: List<EquityPoint>, days: Int, setDays: (Int) -> Unit) {
    var touched by remember(points) { mutableStateOf<Int?>(null) }
    Column {
        if (points.size < 2) {
            Text(
                "La courbe apparaîtra après quelques minutes de fonctionnement.",
                Modifier.height(140.dp).padding(top = 48.dp), color = Muted,
            )
        } else {
            val t0 = points.first().ts
            val span = max(points.last().ts - t0, 1.0)
            val low = points.minOf { it.equity }
            val range = max(points.maxOf { it.equity } - low, low * 1e-4)
            val shown = points[touched ?: points.lastIndex]
            Text(
                if (touched == null) "${Fmt.signedUsd(shown.equity - points.first().equity)} sur la période"
                else "${Fmt.time(shown.ts)}   ${Fmt.usd(shown.equity)}",
                color = Muted, style = MaterialTheme.typography.bodySmall,
            )
            fun nearest(x: Float, width: Int): Int {
                val ts = t0 + span * (x / width).coerceIn(0f, 1f)
                return points.indices.minBy { abs(points[it].ts - ts) }
            }
            Canvas(
                Modifier.fillMaxWidth().height(140.dp)
                    .semantics { contentDescription = "Courbe d'équité sur $days jours" }
                    .pointerInput(points) {
                        detectTapGestures(onPress = {
                            touched = nearest(it.x, size.width)
                            tryAwaitRelease()
                            touched = null
                        })
                    }
                    .pointerInput(points) {
                        detectDragGestures(
                            onDragEnd = { touched = null }, onDragCancel = { touched = null },
                        ) { change, _ -> touched = nearest(change.position.x, size.width) }
                    },
            ) {
                fun at(p: EquityPoint) = Offset(
                    ((p.ts - t0) / span * size.width).toFloat(),
                    (size.height - 8f - (p.equity - low) / range * (size.height - 16f)).toFloat(),
                )
                val start = at(points.first()).y
                drawLine(Line, Offset(0f, start), Offset(size.width, start), 1.dp.toPx())
                val path = Path()
                points.forEachIndexed { i, p ->
                    at(p).let { if (i == 0) path.moveTo(it.x, it.y) else path.lineTo(it.x, it.y) }
                }
                drawPath(path, Sun, style = Stroke(2.dp.toPx()))
                touched?.let {
                    val o = at(points[it])
                    drawLine(Muted, Offset(o.x, 0f), Offset(o.x, size.height), 1.dp.toPx())
                    drawCircle(Sun, 5.dp.toPx(), o)
                }
            }
        }
        Row {
            listOf(1 to "1 j", 7 to "7 j", 30 to "30 j", 365 to "1 an").forEach { (d, label) ->
                TextButton(onClick = { setDays(d) }) { Text(label, color = if (d == days) Sun else Muted) }
            }
        }
    }
}

/** À quelle distance le bot est de se couper lui-même. */
@Composable
private fun LimitsPanel(s: Status) {
    Column(
        Modifier.fillMaxWidth().background(Panel, RoundedCornerShape(12.dp)).padding(16.dp),
        Arrangement.spacedBy(14.dp),
    ) {
        Gauge("Perte du jour", -s.dailyPnlPct, s.limits.dailyLossPct)
        Gauge("Recul depuis le pic", -s.drawdownPct, s.limits.drawdownPct)
    }
}

@Composable
private fun Gauge(label: String, value: Double, limit: Double) {
    val used = if (limit > 0) (value / limit).coerceIn(0.0, 1.0).toFloat() else 0f
    Column {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(label, style = MaterialTheme.typography.bodyMedium)
            Text(
                "${Fmt.pct(max(value, 0.0))}  /  coupe à ${Fmt.pct(limit)}",
                color = Muted, style = MaterialTheme.typography.bodyMedium,
            )
        }
        Canvas(Modifier.fillMaxWidth().padding(top = 6.dp).height(4.dp)) {
            drawRect(Line)
            drawRect(if (used > 0.7f) Down else Sun, size = Size(size.width * used, size.height))
        }
    }
}

@Composable
private fun Controls(s: Status, state: UiState, control: (String, String) -> Unit) {
    var confirm by remember { mutableStateOf<String?>(null) }
    val free = state.pendingAction == null && state.connectionError == null
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
        when (s.state) {
            "halted" -> Button({ confirm = "resume" }, Modifier.weight(1f), free) { Text("Reprendre") }
            "paused" -> Button({ control("resume", "Bot relancé") }, Modifier.weight(1f), free) { Text("Reprendre") }
            else -> OutlinedButton({ control("pause", "Bot en pause") }, Modifier.weight(1f), free) {
                Text("Mettre en pause")
            }
        }
        OutlinedButton({ confirm = "flatten" }, Modifier.weight(1f), free && s.openPositions > 0) {
            Text(
                if (state.pendingAction == "flatten") "Fermeture…" else "Tout fermer",
                color = if (free && s.openPositions > 0) Down else Color.Unspecified,
            )
        }
    }
    when (confirm) {
        "flatten" -> Confirm(
            "Fermer ${s.openPositions} position(s) ?",
            "Tout est vendu au prix du marché et le bot passe en pause.",
            "Tout fermer", { confirm = null },
        ) { control("flatten", "Positions fermées, bot en pause") }
        "resume" -> Confirm(
            "Reprendre après l'arrêt de sécurité ?",
            "Cause : ${s.reason ?: "inconnue"}. Les limites de perte repartiront de l'équité actuelle.",
            "Reprendre", { confirm = null },
        ) { control("resume", "Bot relancé") }
    }
}

@Composable
private fun Confirm(title: String, text: String, action: String, close: () -> Unit, run: () -> Unit) =
    AlertDialog(
        onDismissRequest = close,
        title = { Text(title) }, text = { Text(text) },
        confirmButton = { TextButton({ close(); run() }) { Text(action, color = Down) } },
        dismissButton = { TextButton(close) { Text("Annuler") } },
    )

/** Short à gauche, long à droite ; le trait clair marque la cible de la stratégie. */
@Composable
private fun PositionRow(p: Position, scale: Double) {
    val long = p.side == "long"
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Row {
                Text(p.symbol.removeSuffix("USDT"), style = MaterialTheme.typography.titleMedium)
                Text(if (long) "  long" else "  short", color = if (long) Up else Down)
            }
            Text(
                "${Fmt.signedUsd(p.unrealizedPnl)}  ${Fmt.signedPct(p.unrealizedPct)}",
                color = signColor(p.unrealizedPnl),
            )
        }
        Canvas(Modifier.fillMaxWidth().height(8.dp)) {
            val mid = size.width / 2
            fun x(w: Double) = (mid + w / scale * mid).toFloat()
            drawRect(Line, Offset(0f, size.height / 2 - 1), Size(size.width, 2f))
            val end = x(p.weight)
            drawRect(
                if (long) Up else Down, Offset(minOf(mid, end), 0f), Size(abs(end - mid), size.height),
            )
            val t = x(p.targetWeight).coerceIn(1f, size.width - 1f)
            drawLine(Color.White, Offset(t, -4f), Offset(t, size.height + 4f), 2.dp.toPx())
        }
        Text(
            "${Fmt.usd(p.notional)} · entrée ${Fmt.price(p.entry)} · actuel ${Fmt.price(p.mark)}",
            color = Muted, style = MaterialTheme.typography.bodySmall,
        )
    }
}
