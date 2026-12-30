package com.icarus.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.icarus.app.Availability
import com.icarus.app.DayPnl
import com.icarus.app.Stats
import com.icarus.app.SymbolPnl
import com.icarus.app.UiState
import kotlin.math.abs

@Composable
fun PerformanceScreen(state: UiState) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 20.dp),
        Arrangement.spacedBy(16.dp),
    ) {
        ScreenTitle("Performance")
        val s = state.stats
        when {
            s != null -> {
                Summary(s)
                if (s.daily.isNotEmpty()) DailyBars(s.daily.takeLast(30))
                Breakdown(s)
                if (s.symbols.isNotEmpty()) BySymbol(s.symbols)
                Uptime(s.availability)
            }
            state.outdated -> EmptyCard(
                "Serveur à mettre à jour",
                "Le bilan demande un serveur en version 4.1. Le reste de l'app fonctionne normalement.",
            )
            else -> EmptyCard(
                if (state.connectionError != null) "Bilan indisponible" else "Chargement…",
                state.connectionError ?: "Le serveur calcule le bilan.",
            )
        }
    }
}

@Composable
private fun Summary(s: Stats) = Column(
    Modifier.fillMaxWidth().padding(horizontal = 4.dp),
    Arrangement.spacedBy(6.dp),
) {
    Text(Fmt.signedPct(s.returnPct), color = signColor(s.returnPct), style = MaterialTheme.typography.displayMedium)
    Text(
        "${Fmt.signedUsd(s.pnl)} depuis le ${s.since?.let(Fmt::time) ?: "début"}, " +
            "pour ${Fmt.usd(s.startEquity ?: 0.0)} au départ",
        color = Muted,
        style = MaterialTheme.typography.bodyMedium,
    )
}

/** Une barre par jour UTC, de part et d'autre de zéro.  Toucher pour lire une valeur. */
@Composable
private fun DailyBars(days: List<DayPnl>) {
    var touched by remember(days.size) { mutableStateOf<Int?>(null) }
    val index = (touched ?: days.lastIndex).coerceIn(days.indices)
    val shown = days[index]
    val good = days.count { it.pnl > 0 }
    Column(Modifier.fillMaxWidth().icarusCard().padding(16.dp), Arrangement.spacedBy(12.dp)) {
        CardTitle("Résultat par jour")
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(
                Fmt.utcDay(shown.ts) + if (index == days.lastIndex) " (en cours)" else "",
                color = Muted,
                style = MaterialTheme.typography.bodyMedium,
            )
            Text(
                "${Fmt.signedUsd(shown.pnl)}  ${Fmt.signedPct(shown.pct)}",
                color = signColor(shown.pnl),
                style = MaterialTheme.typography.titleMedium,
            )
        }
        fun at(x: Float, width: Int) = (x / width * days.size).toInt().coerceIn(days.indices)
        Canvas(
            Modifier.fillMaxWidth().height(120.dp)
                .semantics { contentDescription = "Résultat des ${days.size} derniers jours, dont $good positifs" }
                .pointerInput(days.size) { detectTapGestures { touched = at(it.x, size.width) } }
                .pointerInput(days.size) {
                    detectHorizontalDragGestures { change, _ -> touched = at(change.position.x, size.width) }
                },
        ) {
            val top = maxOf(days.maxOf { it.pnl }, 0.0)
            val range = (top - minOf(days.minOf { it.pnl }, 0.0)).coerceAtLeast(1e-9)
            val zero = (top / range * size.height).toFloat()
            val slot = size.width / days.size
            val width = minOf(slot - 2.dp.toPx(), 24.dp.toPx())
            days.forEachIndexed { i, d ->
                val h = (abs(d.pnl) / range * size.height).toFloat()
                if (h < 0.5f) return@forEachIndexed
                val up = d.pnl > 0
                val r = CornerRadius(minOf(4.dp.toPx(), h, width / 2))
                val left = i * slot + (slot - width) / 2
                val box = Rect(Offset(left, if (up) zero - h else zero), Size(width, h))
                // Arrondi du côté de la valeur seulement : la base reste posée sur zéro.
                val none = CornerRadius.Zero
                val bar = if (up) RoundRect(box, r, r, none, none) else RoundRect(box, none, none, r, r)
                val color = if (up) Up else Down
                drawPath(Path().apply { addRoundRect(bar) }, if (touched == null || i == index) color else color.copy(alpha = 0.45f))
            }
            drawLine(Muted, Offset(0f, zero), Offset(size.width, zero), 1.dp.toPx())
        }
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(Fmt.utcDay(days.first().ts), color = Muted, style = MaterialTheme.typography.bodySmall)
            Text("$good jour(s) positif(s) sur ${days.size}", color = Muted, style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun Breakdown(s: Stats) {
    InfoCard(
        "D'où vient le résultat",
        listOf(
            "Réalisé, frais déduits" to Fmt.signedUsd(s.realizedPnl),
            "Latent, positions ouvertes" to Fmt.signedUsd(s.unrealizedPnl),
            "Funding, stops et virements" to Fmt.signedUsd(s.otherPnl),
            "Total" to Fmt.signedUsd(s.pnl),
        ),
    )
    InfoCard(
        "Risque et activité",
        listOf(
            "Pire recul depuis un pic" to Fmt.signedPct(s.maxDrawdownPct),
            "Ratio de Sharpe" to (s.sharpe?.let(Fmt::ratio) ?: "après ${s.sharpeMinDays} jours pleins"),
            "Ordres exécutés" to "${s.fills}",
            "Volume échangé" to Fmt.usd(s.volume),
            "Frais payés" to Fmt.usd(s.fees),
        ),
    )
}

@Composable
private fun BySymbol(rows: List<SymbolPnl>) {
    val scale = rows.maxOf { abs(it.totalPnl) }.coerceAtLeast(1e-9)
    Column(Modifier.fillMaxWidth().icarusCard().padding(16.dp), Arrangement.spacedBy(14.dp)) {
        CardTitle("Par paire, latent compris")
        rows.forEach { r ->
            Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                    Text(r.symbol.removeSuffix("USDT"), color = Fg, style = MaterialTheme.typography.bodyMedium)
                    Text(Fmt.signedUsd(r.totalPnl), color = signColor(r.totalPnl), style = MaterialTheme.typography.bodyMedium)
                }
                Canvas(Modifier.fillMaxWidth().height(4.dp)) {
                    val mid = size.width / 2
                    val length = (abs(r.totalPnl) / scale * mid).toFloat()
                    drawLine(Line, Offset(0f, center.y), Offset(size.width, center.y), 1.dp.toPx())
                    drawRect(
                        if (r.totalPnl > 0) Up else Down,
                        Offset(if (r.totalPnl > 0) mid else mid - length, 0f),
                        Size(length, size.height),
                    )
                }
            }
        }
    }
}

@Composable
private fun Uptime(a: Availability) {
    val pct = a.pct ?: return
    InfoCard(
        "Disponibilité du bot",
        listOf("Sur ${Fmt.duration(a.hours * 3600)}" to Fmt.pct(pct)) +
            if (a.gaps.isEmpty()) listOf("Coupures de plus de 15 min" to "aucune")
            else a.gaps.asReversed().take(5).map { "Coupure le ${Fmt.time(it.ts)}" to Fmt.duration(it.minutes * 60) },
    )
}
