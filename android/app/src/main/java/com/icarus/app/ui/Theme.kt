package com.icarus.app.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

val Ink = Color(0xFF0D1117)
val Panel = Color(0xFF151B23)
val PanelRaised = Color(0xFF1C2430)
val Line = Color(0xFF26303D)
val Fg = Color(0xFFE9ECF1)
val Muted = Color(0xFF8B98A9)
val Sun = Color(0xFFF2B54A)
val SunSoft = Color(0x26F2B54A)

// Bleu / corail plutôt que vert / rouge : lisible par les daltoniens.
val Up = Color(0xFF5FB8E8)
val UpSoft = Color(0x225FB8E8)
val Down = Color(0xFFF07F6B)
val DownSoft = Color(0x22F07F6B)

@Composable
fun IcarusTheme(content: @Composable () -> Unit) = MaterialTheme(
    colorScheme = darkColorScheme(
        primary = Sun, onPrimary = Ink,
        background = Ink, surface = Ink,
        onBackground = Fg, onSurface = Fg,
        onSurfaceVariant = Muted,
        outline = Line, outlineVariant = Line,
        error = Down,
        secondaryContainer = SunSoft, onSecondaryContainer = Sun,
        inverseSurface = PanelRaised, inverseOnSurface = Fg,
        surfaceContainerLowest = Ink,
        surfaceContainerLow = Panel,
        surfaceContainer = Panel,
        surfaceContainerHigh = PanelRaised,
        surfaceContainerHighest = PanelRaised,
    ),
    typography = Typography().run {
        val figures = "tnum" // chiffres de même largeur : rien ne danse en temps réel
        copy(
            displayMedium = displayMedium.merge(
                TextStyle(
                    fontSize = 42.sp,
                    lineHeight = 48.sp,
                    fontWeight = FontWeight.Medium,
                    letterSpacing = (-1.0).sp,
                    fontFeatureSettings = figures,
                ),
            ),
            headlineMedium = headlineMedium.merge(
                TextStyle(
                    fontSize = 26.sp,
                    lineHeight = 32.sp,
                    fontWeight = FontWeight.SemiBold,
                    letterSpacing = (-0.5).sp,
                ),
            ),
            titleLarge = titleLarge.merge(
                TextStyle(fontSize = 20.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp),
            ),
            titleMedium = titleMedium.merge(
                TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold, fontFeatureSettings = figures),
            ),
            bodyLarge = bodyLarge.copy(fontSize = 15.sp, fontFeatureSettings = figures),
            bodyMedium = bodyMedium.copy(fontSize = 13.5.sp, fontFeatureSettings = figures),
            bodySmall = bodySmall.copy(fontSize = 12.sp, fontFeatureSettings = figures),
            labelLarge = labelLarge.copy(fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold),
            labelMedium = labelMedium.copy(
                fontSize = 11.5.sp,
                fontWeight = FontWeight.Medium,
                letterSpacing = 0.2.sp,
                fontFeatureSettings = figures,
            ),
            labelSmall = labelSmall.copy(
                fontSize = 10.5.sp,
                fontWeight = FontWeight.Medium,
                letterSpacing = 0.4.sp,
                fontFeatureSettings = figures,
            ),
        )
    },
    content = content,
)

object Fmt {
    private val symbols = DecimalFormatSymbols(Locale.FRANCE).apply {
        groupingSeparator = '\u202F'
        minusSign = '−'
    }
    private fun f(pattern: String, v: Double) = DecimalFormat(pattern, symbols).format(v)

    fun usd(v: Double) = f("#,##0.00", v) + " $"
    fun signedUsd(v: Double) = f(if (clean(v) == 0.0) "0.00" else "+#,##0.00;−#,##0.00", clean(v)) + " $"
    fun signedPct(v: Double) = f(if (clean(v) == 0.0) "0.00" else "+0.00;−0.00", clean(v)) + " %"
    fun pct(v: Double) = f("0.0", v) + " %"

    /** Précision utile quel que soit l'ordre de grandeur : 95 000 comme 0,09231. */
    fun price(v: Double) = when {
        v >= 1000 -> f("#,##0.0", v)
        v >= 1 -> f("0.000", v)
        else -> f("0.00000", v)
    }

    fun qty(v: Double) = f("#,##0.######", v)

    fun time(ts: Double): String = DateTimeFormatter.ofPattern("d MMM HH:mm", Locale.FRANCE)
        .withZone(ZoneId.systemDefault()).format(Instant.ofEpochSecond(ts.toLong()))

    fun ratio(v: Double) = f("0.##", v)

    fun hour(ts: Double): String = DateTimeFormatter.ofPattern("HH:mm", Locale.FRANCE)
        .withZone(ZoneId.systemDefault()).format(Instant.ofEpochSecond(ts.toLong()))

    fun day(ts: Double): String = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.FRANCE)
        .withZone(ZoneId.systemDefault()).format(Instant.ofEpochSecond(ts.toLong()))
        .replaceFirstChar { it.uppercase(Locale.FRANCE) }

    /** Journée comptable du bot : elle change à minuit UTC. */
    fun utcDay(ts: Double): String = DateTimeFormatter.ofPattern("d MMM", Locale.FRANCE)
        .withZone(ZoneOffset.UTC).format(Instant.ofEpochSecond(ts.toLong()))

    fun duration(seconds: Double): String {
        val minutes = (seconds / 60).toLong().coerceAtLeast(0)
        val (d, h, m) = Triple(minutes / 1440, minutes / 60 % 24, minutes % 60)
        return when {
            d > 0 -> "$d j $h h"
            h > 0 -> "$h h ${m.toString().padStart(2, '0')}"
            else -> "$m min"
        }
    }

    /** Évite « −0,00 » et « +0,00 ». */
    private fun clean(v: Double) = if (v > -0.005 && v < 0.005) 0.0 else v
}

fun signColor(v: Double) = if (v > 0.005) Up else if (v < -0.005) Down else Muted
fun signBg(v: Double) = if (v > 0.005) UpSoft else if (v < -0.005) DownSoft else PanelRaised

/** Le serveur nomme ses comptes en français, accents compris. */
fun modeLabel(mode: String) = when (mode) {
    "papier" -> "Papier"
    "démo" -> "Démo"
    "réel" -> "Réel"
    else -> mode.ifBlank { "—" }
}

fun modeColors(mode: String): Pair<Color, Color> = when (mode) {
    "réel" -> Down to DownSoft
    "démo" -> Sun to SunSoft
    else -> Muted to PanelRaised
}

data class StateLook(val label: String, val color: Color, val background: Color)

fun stateLook(state: String) = when (state) {
    "running" -> StateLook("En marche", Up, UpSoft)
    "paused" -> StateLook("En pause", Sun, SunSoft)
    "halted" -> StateLook("Arrêt de sécurité", Down, DownSoft)
    "starting" -> StateLook("Démarrage", Muted, PanelRaised)
    else -> StateLook("En erreur", Down, DownSoft)
}
