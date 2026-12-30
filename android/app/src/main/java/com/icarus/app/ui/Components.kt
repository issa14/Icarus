package com.icarus.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import java.util.Locale

val CardShape = RoundedCornerShape(16.dp)
val ButtonShape = RoundedCornerShape(12.dp)
val PillShape = RoundedCornerShape(999.dp)

fun Modifier.icarusCard(
    background: Color = Panel,
    border: Color = Line,
    shape: RoundedCornerShape = CardShape,
): Modifier = this
    .clip(shape)
    .background(background, shape)
    .border(BorderStroke(1.dp, border), shape)

@Composable
fun PillBadge(
    text: String,
    color: Color,
    background: Color,
    modifier: Modifier = Modifier,
    dotColor: Color? = null,
    borderColor: Color? = null,
    horizontalPadding: Dp = 10.dp,
    verticalPadding: Dp = 4.dp,
) {
    Row(
        modifier = modifier
            .clip(PillShape)
            .background(background, PillShape)
            .then(
                if (borderColor != null) Modifier.border(1.dp, borderColor, PillShape)
                else Modifier,
            )
            .padding(horizontal = horizontalPadding, vertical = verticalPadding),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        if (dotColor != null) {
            Box(Modifier.size(7.dp).clip(CircleShape).background(dotColor))
        }
        Text(
            text = text,
            color = color,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
        )
    }
}

@Composable
fun ConfirmDialog(
    title: String,
    text: String,
    action: String,
    destructive: Boolean = true,
    onDismiss: () -> Unit,
    onConfirm: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = PanelRaised,
        titleContentColor = Fg,
        textContentColor = Muted,
        shape = CardShape,
        title = { Text(title, style = MaterialTheme.typography.titleLarge) },
        text = { Text(text, style = MaterialTheme.typography.bodyMedium) },
        confirmButton = {
            TextButton(onClick = {
                onDismiss()
                onConfirm()
            }) {
                Text(action, color = if (destructive) Down else Sun, fontWeight = FontWeight.SemiBold)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Annuler", color = Muted)
            }
        },
    )
}

@Composable
fun SegmentedTab(
    label: String,
    selected: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(7.dp))
            .background(if (selected) PanelRaised else Color.Transparent)
            .selectable(selected, role = Role.Tab, onClick = onClick)
            .padding(vertical = 9.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            color = if (selected) Sun else Muted,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
            maxLines = 1,
        )
    }
}

@Composable
fun EmptyCard(title: String, subtitle: String) {
    Column(
        Modifier.fillMaxWidth().icarusCard().padding(28.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(title, style = MaterialTheme.typography.titleMedium, color = Fg)
        Text(subtitle, color = Muted, style = MaterialTheme.typography.bodySmall, textAlign = TextAlign.Center)
    }
}

@Composable
fun InfoRow(label: String, value: String, color: Color = Fg) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
        Arrangement.spacedBy(16.dp),
        Alignment.CenterVertically,
    ) {
        Text(label, Modifier.weight(1f), color = Muted, style = MaterialTheme.typography.bodyMedium)
        Text(value, color = color, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
    }
}

/** Carte de lignes « libellé — valeur » séparées par un filet. */
@Composable
fun InfoCard(title: String, rows: List<Pair<String, String>>) {
    Column(Modifier.fillMaxWidth().icarusCard()) {
        CardTitle(title, Modifier.padding(start = 16.dp, top = 14.dp, bottom = 4.dp))
        rows.forEachIndexed { i, (label, value) ->
            if (i > 0) RowDivider()
            InfoRow(label, value)
        }
    }
}

@Composable
fun RowDivider() = HorizontalDivider(Modifier.padding(horizontal = 16.dp), thickness = 1.dp, color = Line)

@Composable
fun CardTitle(text: String, modifier: Modifier = Modifier) = Text(
    text.uppercase(Locale.FRANCE), modifier.semantics { heading() },
    color = Muted, style = MaterialTheme.typography.labelSmall,
)

@Composable
fun ScreenTitle(text: String) = Text(
    text,
    Modifier.padding(horizontal = 4.dp).semantics { heading() },
    color = Fg,
    style = MaterialTheme.typography.headlineMedium,
)

/** Icônes vectorielles minimalistes (aucune dépendance externe). */
object NavIcons {
    val Bot: ImageVector by lazy {
        ImageVector.Builder("NavBot", 24.dp, 24.dp, 24f, 24f).apply {
            path(
                stroke = SolidColor(Color.Black),
                strokeLineWidth = 1.9f,
                strokeLineCap = StrokeCap.Round,
                strokeLineJoin = StrokeJoin.Round,
            ) {
                moveTo(3f, 13f)
                lineTo(7f, 13f)
                lineTo(10f, 6f)
                lineTo(14f, 18f)
                lineTo(17f, 11f)
                lineTo(21f, 11f)
            }
        }.build()
    }

    val Journal: ImageVector by lazy {
        ImageVector.Builder("NavJournal", 24.dp, 24.dp, 24f, 24f).apply {
            path(
                stroke = SolidColor(Color.Black),
                strokeLineWidth = 1.9f,
                strokeLineCap = StrokeCap.Round,
                strokeLineJoin = StrokeJoin.Round,
            ) {
                moveTo(6f, 4f)
                lineTo(18f, 4f)
                arcTo(2f, 2f, 0f, false, true, 20f, 6f)
                lineTo(20f, 18f)
                arcTo(2f, 2f, 0f, false, true, 18f, 20f)
                lineTo(6f, 20f)
                arcTo(2f, 2f, 0f, false, true, 4f, 18f)
                lineTo(4f, 6f)
                arcTo(2f, 2f, 0f, false, true, 6f, 4f)
                close()
                moveTo(8f, 9f)
                lineTo(16f, 9f)
                moveTo(8f, 13f)
                lineTo(16f, 13f)
                moveTo(8f, 17f)
                lineTo(12.5f, 17f)
            }
        }.build()
    }

    val Performance: ImageVector by lazy {
        ImageVector.Builder("NavPerformance", 24.dp, 24.dp, 24f, 24f).apply {
            path(
                stroke = SolidColor(Color.Black),
                strokeLineWidth = 1.9f,
                strokeLineCap = StrokeCap.Round,
                strokeLineJoin = StrokeJoin.Round,
            ) {
                moveTo(5f, 20f)
                lineTo(5f, 13f)
                moveTo(12f, 20f)
                lineTo(12f, 4f)
                moveTo(19f, 20f)
                lineTo(19f, 9f)
            }
        }.build()
    }

    /** Curseurs de réglage. */
    val Settings: ImageVector by lazy {
        ImageVector.Builder("NavSettings", 24.dp, 24.dp, 24f, 24f).apply {
            path(
                stroke = SolidColor(Color.Black),
                strokeLineWidth = 1.9f,
                strokeLineCap = StrokeCap.Round,
                strokeLineJoin = StrokeJoin.Round,
            ) {
                moveTo(4f, 8f)
                lineTo(12f, 8f)
                moveTo(18f, 8f)
                lineTo(20f, 8f)
                moveTo(12f, 8f)
                arcTo(3f, 3f, 0f, true, true, 18f, 8f)
                arcTo(3f, 3f, 0f, true, true, 12f, 8f)
                moveTo(4f, 16f)
                lineTo(6f, 16f)
                moveTo(12f, 16f)
                lineTo(20f, 16f)
                moveTo(6f, 16f)
                arcTo(3f, 3f, 0f, true, true, 12f, 16f)
                arcTo(3f, 3f, 0f, true, true, 6f, 16f)
            }
        }.build()
    }
}
