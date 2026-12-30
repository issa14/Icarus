package com.icarus.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.icarus.app.Fill
import com.icarus.app.Position

/** Tout ce que l'on sait d'une paire.  [p] est nul si la position vient d'être fermée. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PositionSheet(symbol: String, p: Position?, mode: String, fills: List<Fill>?, onDismiss: () -> Unit) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = Ink,
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(start = 16.dp, end = 16.dp, bottom = 24.dp),
            Arrangement.spacedBy(16.dp),
        ) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 4.dp),
                Arrangement.SpaceBetween,
                Alignment.CenterVertically,
            ) {
                Text(symbol.removeSuffix("USDT"), color = Fg, style = MaterialTheme.typography.headlineMedium)
                if (p != null) {
                    Text(
                        "${Fmt.signedUsd(p.unrealizedPnl)}  ${Fmt.signedPct(p.unrealizedPct)}",
                        color = signColor(p.unrealizedPnl),
                        style = MaterialTheme.typography.titleMedium,
                    )
                }
            }
            if (p == null) {
                EmptyCard("Position fermée", "Le bot n'a plus de position sur cette paire.")
            } else {
                InfoCard(
                    "Position",
                    listOf(
                        "Sens" to if (p.side == "long") "Long — gagne si le prix monte" else "Short — gagne si le prix baisse",
                        "Quantité" to Fmt.qty(p.qty),
                        "Valeur" to Fmt.usd(p.notional),
                        "Prix d'entrée" to Fmt.price(p.entry),
                        "Prix actuel" to Fmt.price(p.mark),
                        "Part du capital" to Fmt.signedPct(p.weight * 100),
                        "Part visée" to Fmt.signedPct(p.targetWeight * 100),
                    ),
                )
                InfoCard(
                    "Stop de secours",
                    if (p.stop == null) listOf("État" to "Non confirmé par le serveur")
                    else listOf(
                        "Déclenchement" to Fmt.price(p.stop),
                        "Distance du prix actuel" to Fmt.signedPct((p.stop / p.mark - 1) * 100),
                    ),
                )
                Text(
                    if (mode == "papier") "Compte papier : ce stop est simulé, il n'agit que si le bot tourne."
                    else "Posé chez Binance : il reste actif même si le bot est éteint.",
                    Modifier.padding(horizontal = 4.dp),
                    color = Muted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            when {
                fills == null -> Text("Chargement des ordres…", color = Muted, style = MaterialTheme.typography.bodySmall)
                fills.isNotEmpty() -> InfoCard(
                    "Derniers ordres",
                    fills.map {
                        "${Fmt.time(it.ts)} · ${it.reason}" to
                            "${if (it.side == "buy") "+" else "−"}${Fmt.qty(it.qty)} à ${Fmt.price(it.price)}"
                    },
                )
            }
        }
    }
}
