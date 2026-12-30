package com.icarus.app.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.icarus.app.Event
import com.icarus.app.Fill
import com.icarus.app.UiState
import java.time.LocalDate

@Composable
fun JournalScreen(state: UiState, loadMore: (fills: Boolean) -> Unit, export: (Uri) -> Unit) {
    var showFills by rememberSaveable { mutableStateOf(false) }
    var onlyAlerts by rememberSaveable { mutableStateOf(false) }
    val pickFile = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/csv")) {
        if (it != null) export(it)
    }
    Column(Modifier.fillMaxSize()) {
        Column(
            Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 20.dp, bottom = 4.dp),
            Arrangement.spacedBy(12.dp),
        ) {
            ScreenTitle("Journal")
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(Panel).padding(4.dp),
                Arrangement.spacedBy(4.dp),
            ) {
                SegmentedTab("Événements", !showFills, Modifier.weight(1f)) { showFills = false }
                SegmentedTab("Ordres", showFills, Modifier.weight(1f)) { showFills = true }
            }
            if (showFills) {
                TextButton(
                    onClick = { pickFile.launch("icarus-ordres-${LocalDate.now()}.csv") },
                    enabled = !state.exporting && state.online && state.fills.isNotEmpty(),
                ) { Text(if (state.exporting) "Export en cours…" else "Exporter en CSV") }
            } else {
                FilterChip(
                    selected = onlyAlerts,
                    onClick = { onlyAlerts = !onlyAlerts },
                    label = { Text("Alertes seulement") },
                    colors = FilterChipDefaults.filterChipColors(
                        labelColor = Muted, selectedContainerColor = SunSoft, selectedLabelColor = Sun,
                    ),
                )
            }
        }
        val events = if (onlyAlerts) state.events.filter { it.level != "info" } else state.events
        LazyColumn(
            Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 20.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (showFills) {
                if (state.fills.isEmpty()) {
                    item { EmptyCard("Aucun ordre exécuté", "Les exécutions du bot apparaîtront ici.") }
                }
                byDay(state.fills, Fill::ts, Fill::id) { FillCard(it) }
            } else {
                if (events.isEmpty()) {
                    item {
                        if (onlyAlerts) EmptyCard("Aucune alerte", "Rien à signaler dans les événements chargés.")
                        else EmptyCard("Aucun événement", "L'activité et les alertes du bot s'afficheront ici.")
                    }
                }
                byDay(events, Event::ts, Event::id) { EventCard(it) }
            }
            val loaded = if (showFills) state.fills else state.events
            val end = if (showFills) state.fillsEnd else state.eventsEnd
            if (loaded.isNotEmpty() && !end) {
                item {
                    TextButton(
                        onClick = { loadMore(showFills) },
                        modifier = Modifier.fillMaxWidth(),
                        enabled = !state.loadingMore && state.online,
                    ) { Text(if (state.loadingMore) "Chargement…" else "Charger plus ancien") }
                }
            }
        }
    }
}

/** Liste du plus récent au plus ancien, avec un intertitre par jour. */
private fun <T> LazyListScope.byDay(
    list: List<T>, ts: (T) -> Double, id: (T) -> Long, card: @Composable (T) -> Unit,
) = list.groupBy { Fmt.day(ts(it)) }.forEach { (day, entries) ->
    item(key = "jour $day ${id(entries.last())}") {
        CardTitle(day, Modifier.padding(start = 4.dp, top = 8.dp))
    }
    items(entries, key = { id(it) }) { card(it) }
}

@Composable
private fun FillCard(f: Fill) {
    val buy = f.side == "buy"
    Column(
        Modifier.fillMaxWidth().icarusCard().padding(horizontal = 16.dp, vertical = 14.dp),
        Arrangement.spacedBy(8.dp),
    ) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(f.symbol.removeSuffix("USDT"), style = MaterialTheme.typography.titleMedium, color = Fg)
                PillBadge(
                    text = if (buy) "ACHAT" else "VENTE",
                    color = if (buy) Up else Down,
                    background = if (buy) UpSoft else DownSoft,
                    horizontalPadding = 7.dp,
                    verticalPadding = 2.dp,
                )
            }
            Text(Fmt.usd(f.qty * f.price), color = Fg, style = MaterialTheme.typography.titleMedium)
        }
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(
                "${Fmt.qty(f.qty)} à ${Fmt.price(f.price)} · frais ${Fmt.usd(f.fee)}",
                color = Muted,
                style = MaterialTheme.typography.bodySmall,
            )
            Text(Fmt.hour(f.ts), color = Muted, style = MaterialTheme.typography.bodySmall)
        }
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(f.reason, color = Muted, style = MaterialTheme.typography.bodySmall)
            Text(
                "réalisé ${Fmt.signedUsd(f.realizedPnl)}",
                color = signColor(f.realizedPnl),
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun EventCard(e: Event) {
    val (label, color) = when (e.level) {
        "info" -> "Info" to Muted
        "warning" -> "Alerte" to Sun
        "critical" -> "Critique" to Down
        else -> "Erreur" to Down
    }
    Column(
        Modifier.fillMaxWidth().icarusCard().padding(horizontal = 16.dp, vertical = 14.dp),
        Arrangement.spacedBy(6.dp),
    ) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Box(Modifier.size(6.dp).clip(CircleShape).background(color))
                Text(label, color = color, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
            }
            Text(Fmt.hour(e.ts), color = Muted, style = MaterialTheme.typography.bodySmall)
        }
        Text(e.message, color = Fg, style = MaterialTheme.typography.bodyMedium)
    }
}
