package com.icarus.app

/** Ce que l'utilisateur accepte de recevoir. */
data class AlertPrefs(
    val serious: Boolean = true,
    val unreachable: Boolean = true,
    val limits: Boolean = true,
    val rebalance: Boolean = false,
)

/** @param urgent sonne ; sinon la notification arrive en silence. */
data class Alert(val id: Int, val title: String, val text: String, val urgent: Boolean = true)

/** Décide quoi notifier.  Sans Android, donc testable. */
object Alerts {
    const val UNREACHABLE = 1
    const val EVENT = 2
    const val LIMIT = 3
    const val REBALANCE = 4
    const val TEST = 5

    private const val WARN_AT = 0.7
    private const val REARM_AT = 0.5

    /** [events] : ceux que l'utilisateur n'a pas encore vus. */
    fun forEvents(events: List<Event>, prefs: AlertPrefs): List<Alert> = buildList {
        val serious = events.filter { it.level != "info" }.sortedByDescending { it.id }
        if (prefs.serious && serious.isNotEmpty()) {
            // Une alerte critique ne doit pas se cacher derrière une plus récente et plus bénigne.
            val shown = serious.firstOrNull { it.level == "critical" } ?: serious.first()
            val more = if (serious.size > 1) " (+${serious.size - 1})" else ""
            add(Alert(EVENT, (if (shown.level == "critical") "Alerte critique" else "Icarus") + more, shown.message))
        }
        val rebalance = events.filter { it.level == "info" && it.message.startsWith("Rebalancement") }.maxByOrNull { it.id }
        if (prefs.rebalance && rebalance != null) {
            add(Alert(REBALANCE, "Portefeuille rééquilibré", rebalance.message, urgent = false))
        }
    }

    /** Rend l'alerte éventuelle et le nouvel état du verrou « déjà prévenu ». */
    fun forLimits(status: Status, warned: Boolean, prefs: AlertPrefs): Pair<Alert?, Boolean> {
        // Arrêté, le bot a déjà tout fermé : l'événement critique l'a dit.
        if (status.state == "halted" || status.riskUsed < REARM_AT) return null to false
        if (warned || status.riskUsed < WARN_AT) return null to warned
        val text = "${(status.riskUsed * 100).toInt()} % de la limite de perte atteints. À 100 %, le bot ferme tout."
        return (if (prefs.limits) Alert(LIMIT, "Limite de perte proche", text) else null) to true
    }
}
