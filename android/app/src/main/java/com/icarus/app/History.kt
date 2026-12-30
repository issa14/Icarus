package com.icarus.app

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * Fusionne la page la plus récente avec celles déjà chargées, triées par id décroissant.
 *
 * Si un trou sépare les deux, l'ancien est jeté : mieux vaut recharger que laisser
 * croire à un journal continu.  Les ids se suivent, sauf filtrage.
 */
fun <T> mergeHistory(fresh: List<T>, known: List<T>, id: (T) -> Long): List<T> {
    val oldest = fresh.minOfOrNull(id) ?: return emptyList()
    val newestKnown = known.maxOfOrNull(id) ?: return fresh
    if (oldest > newestKnown + 1) return fresh
    return fresh + known.filter { id(it) < oldest }
}

/** Tableur français : point-virgule, virgule décimale, et BOM pour les accents. */
fun fillsToCsv(fills: List<Fill>, zone: ZoneId = ZoneId.systemDefault()): String {
    val date = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(zone)
    fun number(v: Double) = v.toBigDecimal().stripTrailingZeros().toPlainString().replace('.', ',')
    fun text(v: String) = if (v.any { it in ";\"\n\r" }) "\"" + v.replace("\"", "\"\"") + "\"" else v
    return buildString {
        append("\uFEFFid;date;paire;sens;quantité;prix;frais;pnl_réalisé;motif\r\n")
        for (f in fills) {
            append(
                listOf(
                    f.id.toString(), date.format(Instant.ofEpochMilli((f.ts * 1000).toLong())), text(f.symbol),
                    if (f.side == "buy") "achat" else "vente",
                    number(f.qty), number(f.price), number(f.fee), number(f.realizedPnl), text(f.reason),
                ).joinToString(";"),
            )
            append("\r\n")
        }
    }
}
