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
import java.time.format.DateTimeFormatter
import java.util.Locale

val Ink = Color(0xFF11151C)
val Panel = Color(0xFF1A202A)
val Line = Color(0xFF2B3442)
val Muted = Color(0xFF98A3B3)
val Sun = Color(0xFFF2B54A)

// Bleu / corail plutôt que vert / rouge : lisible par les daltoniens.
val Up = Color(0xFF5FB8E8)
val Down = Color(0xFFF07F6B)

@Composable
fun IcarusTheme(content: @Composable () -> Unit) = MaterialTheme(
    colorScheme = darkColorScheme(
        primary = Sun, onPrimary = Ink, background = Ink, surface = Ink,
        onBackground = Color(0xFFE9ECF1), onSurface = Color(0xFFE9ECF1),
        onSurfaceVariant = Muted, outline = Line, outlineVariant = Line, error = Down,
        secondaryContainer = Line, onSecondaryContainer = Color(0xFFE9ECF1),
        inverseSurface = Line, inverseOnSurface = Color(0xFFE9ECF1),
        surfaceContainerHigh = Panel, surfaceContainer = Panel, surfaceContainerLow = Panel,
    ),
    typography = Typography().run {
        val figures = "tnum" // chiffres de même largeur : rien ne danse en temps réel
        copy(
            displayMedium = displayMedium.merge(
                TextStyle(fontSize = 44.sp, fontWeight = FontWeight.Light, fontFeatureSettings = figures),
            ),
            bodyLarge = bodyLarge.copy(fontFeatureSettings = figures),
            bodyMedium = bodyMedium.copy(fontFeatureSettings = figures),
            bodySmall = bodySmall.copy(fontFeatureSettings = figures),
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
    fun signedUsd(v: Double) = f("+#,##0.00;−#,##0.00", clean(v)) + " $"
    fun signedPct(v: Double) = f("+0.00;−0.00", clean(v)) + " %"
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

    /** Évite « −0,00 ». */
    private fun clean(v: Double) = if (v > -0.005 && v < 0.005) 0.0 else v
}

fun signColor(v: Double) = if (v > 0.005) Up else if (v < -0.005) Down else Muted
