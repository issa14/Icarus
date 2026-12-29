package com.icarus.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.icarus.app.Server
import com.icarus.app.UiState

@Composable
fun JournalScreen(state: UiState) {
    var showFills by rememberSaveable { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.padding(horizontal = 20.dp, vertical = 8.dp), Arrangement.spacedBy(8.dp)) {
            FilterChip(!showFills, { showFills = false }, { Text("Événements") })
            FilterChip(showFills, { showFills = true }, { Text("Ordres exécutés") })
        }
        LazyColumn(
            contentPadding = PaddingValues(start = 20.dp, end = 20.dp, bottom = 20.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            if (showFills) {
                if (state.fills.isEmpty()) item { Text("Aucun ordre exécuté pour l'instant.", color = Muted) }
                items(state.fills, key = { it.id }) { f ->
                    Column {
                        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                            Text(
                                (if (f.side == "buy") "Achat " else "Vente ") + f.symbol.removeSuffix("USDT"),
                                color = if (f.side == "buy") Up else Down,
                            )
                            Text(Fmt.signedUsd(f.realizedPnl), color = signColor(f.realizedPnl))
                        }
                        Text(
                            "${Fmt.qty(f.qty)} à ${Fmt.price(f.price)} · ${f.reason} · ${Fmt.time(f.ts)}",
                            color = Muted, style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            } else {
                if (state.events.isEmpty()) item { Text("Aucun événement pour l'instant.", color = Muted) }
                items(state.events, key = { it.id }) { e ->
                    Column {
                        Text(
                            Fmt.time(e.ts), style = MaterialTheme.typography.bodySmall,
                            color = when (e.level) { "info" -> Muted; "warning" -> Sun; else -> Down },
                        )
                        Text(e.message)
                    }
                }
            }
        }
    }
}

@Composable
fun ServerScreen(server: Server, state: UiState, disconnect: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(20.dp), Arrangement.spacedBy(16.dp)) {
        Info("Adresse", server.url)
        Info("Connexion", state.connectionError ?: if (state.live == null) "En cours…" else "Temps réel")
        state.live?.status?.let {
            Info("Compte", it.mode)
            Info("Stratégie", it.strategy)
            Info("Dernière décision", it.lastDecisionAt?.let(Fmt::time) ?: "Pas encore")
        }
        OutlinedButton(disconnect) { Text("Oublier ce serveur") }
        Text(
            "Le bot continue de tourner sur le serveur, que l'app soit ouverte ou non.",
            color = Muted, style = MaterialTheme.typography.bodySmall,
        )
    }
}

@Composable
private fun Info(label: String, value: String) = Column {
    Text(label, color = Muted, style = MaterialTheme.typography.bodySmall)
    Text(value)
}

@Composable
fun ConnectScreen(connecting: Boolean, connect: (String, String) -> Unit) {
    var url by rememberSaveable { mutableStateOf("") }
    var token by remember { mutableStateOf("") } // jamais écrit dans l'état sauvegardé
    Column(
        Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
        Arrangement.spacedBy(16.dp),
    ) {
        Text("Connecter votre bot", style = MaterialTheme.typography.headlineMedium)
        Text("L'app pilote un serveur Icarus. Vos clés Binance restent sur ce serveur.", color = Muted)
        OutlinedTextField(
            url, { url = it }, Modifier.fillMaxWidth(), singleLine = true,
            label = { Text("Adresse du serveur") }, placeholder = { Text("https://bot.exemple.com") },
            keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Uri),
        )
        OutlinedTextField(
            token, { token = it }, Modifier.fillMaxWidth(), singleLine = true,
            label = { Text("Jeton d'accès") },
            supportingText = { Text("La valeur de ICARUS_API_TOKEN sur le serveur") },
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Password),
        )
        Button(
            { connect(url, token) }, Modifier.fillMaxWidth(),
            enabled = !connecting && url.isNotBlank() && token.isNotBlank(),
        ) { Text(if (connecting) "Connexion…" else "Se connecter") }
    }
}
