package com.icarus.app.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.icarus.app.Alert
import com.icarus.app.AlertPrefs
import com.icarus.app.AlertWorker
import com.icarus.app.Alerts
import com.icarus.app.BuildConfig
import com.icarus.app.Server
import com.icarus.app.UiState

@Composable
fun SettingsScreen(
    server: Server,
    state: UiState,
    setAlerts: (AlertPrefs) -> Unit,
    setLock: (Boolean) -> Unit,
    disconnect: () -> Unit,
) {
    var confirmDisconnect by remember { mutableStateOf(false) }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 20.dp),
        Arrangement.spacedBy(16.dp),
    ) {
        ScreenTitle("Réglages")
        ServerCard(server, state)
        AlertsCard(state.alerts, setAlerts)
        Column(Modifier.fillMaxWidth().icarusCard()) {
            CardTitle("Sécurité", Modifier.padding(start = 16.dp, top = 14.dp))
            SwitchRow(
                "Verrouiller l'app",
                "Code ou empreinte à l'ouverture. Masque aussi l'aperçu et les montants du widget.",
                state.lock,
                setLock,
            )
        }
        StrategyCard(state)
        Help()
        OutlinedButton(
            onClick = { confirmDisconnect = true },
            modifier = Modifier.fillMaxWidth().height(48.dp),
            shape = ButtonShape,
            border = BorderStroke(1.dp, Down.copy(alpha = 0.5f)),
            colors = ButtonDefaults.outlinedButtonColors(containerColor = DownSoft, contentColor = Down),
        ) { Text("Oublier ce serveur") }
        Text(
            "Icarus ${BuildConfig.VERSION_NAME}",
            Modifier.padding(horizontal = 4.dp),
            color = Muted,
            style = MaterialTheme.typography.bodySmall,
        )
    }
    if (confirmDisconnect) {
        ConfirmDialog(
            title = "Oublier ce serveur ?",
            text = "Le bot continuera de tourner. Pour revenir, il faudra ressaisir l'adresse et le jeton.",
            action = "Oublier",
            onDismiss = { confirmDisconnect = false },
            onConfirm = disconnect,
        )
    }
}

@Composable
private fun ServerCard(server: Server, state: UiState) {
    val (label, color) = when {
        state.connectionError != null -> state.connectionError to Down
        !state.online -> "Connexion…" to Muted
        else -> "Temps réel" to Up
    }
    val status = state.live?.status
    Column(Modifier.fillMaxWidth().icarusCard()) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text(
                server.url, color = Fg, style = MaterialTheme.typography.titleMedium,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            PillBadge(label, color, PanelRaised, dotColor = color)
        }
        RowDivider()
        InfoRow("Compte", status?.let { modeLabel(it.mode) } ?: "—")
        RowDivider()
        InfoRow("En marche depuis", status?.let { Fmt.duration(it.uptimeSeconds) } ?: "—")
        RowDivider()
        InfoRow("Dernière décision", status?.lastDecisionAt?.let(Fmt::time) ?: "Pas encore")
        RowDivider()
        InfoRow("Version du serveur", state.botSettings?.version ?: if (state.outdated) "4.0, à mettre à jour" else "—")
    }
}

@Composable
private fun AlertsCard(prefs: AlertPrefs, set: (AlertPrefs) -> Unit) {
    val context = LocalContext.current
    var allowed by remember { mutableStateOf(true) }
    var unrestricted by remember { mutableStateOf(true) }
    // Relu au retour des réglages d'Android.
    LifecycleResumeEffect(Unit) {
        allowed = AlertWorker.canNotify(context)
        unrestricted = context.getSystemService(PowerManager::class.java)
            .isIgnoringBatteryOptimizations(context.packageName)
        onPauseOrDispose { }
    }
    Column(Modifier.fillMaxWidth().icarusCard()) {
        CardTitle("Notifications", Modifier.padding(start = 16.dp, top = 14.dp))
        if (!allowed) {
            ActionRow("Notifications bloquées par Android", "Aucune alerte ne peut s'afficher.", "Autoriser", Down) {
                context.open(
                    Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName),
                )
            }
            RowDivider()
        }
        if (!unrestricted) {
            ActionRow(
                "Batterie optimisée",
                "Android peut retarder les alertes de plusieurs heures. Choisissez « Ne pas optimiser » pour Icarus.",
                "Régler", Sun,
            ) { context.open(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) }
            RowDivider()
        }
        SwitchRow("Alertes et erreurs", "Arrêt de sécurité, ordre refusé, stop déclenché.", prefs.serious) {
            set(prefs.copy(serious = it))
        }
        RowDivider()
        SwitchRow("Bot injoignable", "Après deux relevés manqués.", prefs.unreachable) { set(prefs.copy(unreachable = it)) }
        RowDivider()
        SwitchRow("Limite de perte proche", "À 70 % de la perte qui ferme tout.", prefs.limits) { set(prefs.copy(limits = it)) }
        RowDivider()
        SwitchRow("Rebalancement effectué", "Une fois par jour, sans son.", prefs.rebalance) { set(prefs.copy(rebalance = it)) }
        RowDivider()
        ActionRow("Relevé toutes les 15 minutes", "Pour une alerte immédiate, activez Telegram sur le serveur.", "Tester", Sun) {
            AlertWorker.notify(context, Alert(Alerts.TEST, "Icarus", "Les notifications fonctionnent."))
        }
    }
}

private fun Context.open(intent: Intent) = try {
    startActivity(intent)
} catch (e: ActivityNotFoundException) {
    // Certains constructeurs retirent cet écran : à défaut, les réglages généraux.
    startActivity(Intent(Settings.ACTION_SETTINGS))
}

@Composable
private fun StrategyCard(state: UiState) {
    val b = state.botSettings ?: return
    InfoCard(
        "Stratégie",
        listOf(
            "Nom" to state.live?.status?.strategy.orEmpty().replace('_', ' '),
            "Capital alloué" to (b.capital?.let(Fmt::usd) ?: "tout le compte"),
            "Paires suivies" to "${b.symbols.size}",
            "Rebalancement" to "toutes les ${b.rebalanceHours} h",
            "Bougies" to b.bar,
            "Volatilité visée" to "${Fmt.pct(b.targetVolPct)} par an",
            "Exposition maximale" to "${Fmt.ratio(b.maxGross)} × le capital",
            "Arrêt sur perte du jour" to Fmt.pct(b.maxDailyLossPct),
            "Arrêt sur recul" to Fmt.pct(b.maxDrawdownPct),
            "Stop de secours" to "à ${Fmt.pct(b.disasterStopPct)} de l'entrée",
        ),
    )
    Text(
        "Ces réglages sont ceux validés par la recherche. Ils se changent dans config.yaml, sur le serveur.",
        Modifier.padding(horizontal = 4.dp),
        color = Muted,
        style = MaterialTheme.typography.bodySmall,
    )
}

private val HELP = listOf(
    "Que fait le bot ?" to
        "Il achète les paires les mieux classées par la stratégie et vend à découvert les moins bien classées. " +
        "Une fois par jour, il ramène chaque position vers sa part visée. Le reste du temps, il surveille les pertes.",
    "Pause ou Tout fermer ?" to
        "La pause garde les positions et suspend les rebalancements ; les limites de perte restent actives. " +
        "Tout fermer solde chaque position au prix du marché, puis met en pause.",
    "Que faire après un arrêt de sécurité ?" to
        "Tout a été fermé et rien ne sera rouvert sans vous. Lisez la cause dans le journal avant de reprendre : " +
        "les limites repartiront alors de l'équité du moment.",
    "Et si je retire de l'argent ?" to
        "Sans capital alloué, le bot prend un retrait pour une perte : au-delà de 5 %, il se coupe. " +
        "Faites Tout fermer, retirez, puis Reprendre.",
    "Le bot est injoignable, que se passe-t-il ?" to
        "Sur un compte démo ou réel, chaque position garde un stop chez Binance. Les arrêts sur perte du jour et " +
        "sur recul, eux, ne fonctionnent que si le bot tourne.",
)

@Composable
private fun Help() {
    var open by rememberSaveable { mutableStateOf<Int?>(null) }
    Column(Modifier.fillMaxWidth().icarusCard()) {
        CardTitle("Aide", Modifier.padding(start = 16.dp, top = 14.dp, bottom = 4.dp))
        HELP.forEachIndexed { i, (question, answer) ->
            if (i > 0) RowDivider()
            Column(
                Modifier.fillMaxWidth().clickable { open = if (open == i) null else i }
                    .padding(horizontal = 16.dp, vertical = 14.dp),
                Arrangement.spacedBy(6.dp),
            ) {
                Text(question, color = Fg, style = MaterialTheme.typography.bodyMedium)
                if (open == i) Text(answer, color = Muted, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun SwitchRow(title: String, detail: String, checked: Boolean, onChange: (Boolean) -> Unit) = Row(
    Modifier.fillMaxWidth().toggleable(checked, role = Role.Switch, onValueChange = onChange)
        .padding(horizontal = 16.dp, vertical = 10.dp),
    Arrangement.spacedBy(12.dp),
    Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(title, color = Fg, style = MaterialTheme.typography.bodyMedium)
        Text(detail, color = Muted, style = MaterialTheme.typography.bodySmall)
    }
    Switch(
        checked, onCheckedChange = null,
        colors = SwitchDefaults.colors(
            checkedTrackColor = Sun, checkedThumbColor = Ink,
            uncheckedTrackColor = PanelRaised, uncheckedThumbColor = Muted, uncheckedBorderColor = Line,
        ),
    )
}

@Composable
private fun ActionRow(
    title: String, detail: String, action: String,
    color: androidx.compose.ui.graphics.Color, onClick: () -> Unit,
) = Row(
    Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp),
    Arrangement.spacedBy(12.dp),
    Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(title, color = Fg, style = MaterialTheme.typography.bodyMedium)
        Text(detail, color = Muted, style = MaterialTheme.typography.bodySmall)
    }
    Text(action, color = color, style = MaterialTheme.typography.labelLarge)
}
