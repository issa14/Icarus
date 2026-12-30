package com.icarus.app.ui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.icarus.app.EquityPoint
import com.icarus.app.Position
import com.icarus.app.R
import com.icarus.app.Status
import com.icarus.app.Target
import com.icarus.app.UiState
import kotlin.math.abs
import kotlin.math.max

@Composable
fun BotScreen(
    state: UiState,
    control: (String, String) -> Unit,
    setDays: (Int) -> Unit,
    openSymbol: (String?) -> Unit,
) {
    val live = state.live
    if (live == null) {
        Column(
            Modifier.fillMaxSize().padding(32.dp),
            Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
            Alignment.CenterHorizontally,
        ) {
            Image(
                painter = painterResource(R.drawable.ic_mark),
                contentDescription = "Icarus",
                modifier = Modifier.size(64.dp),
            )
            CircularProgressIndicator(
                color = Sun,
                trackColor = Line,
                strokeWidth = 2.5.dp,
                modifier = Modifier.size(28.dp),
            )
            Text(
                state.connectionError?.let { "$it. Nouvel essai…" } ?: "Connexion au serveur…",
                color = Muted,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
        return
    }
    val s = live.status
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item { Header(s, state) }
        item { EquityChart(state.equity, state.equityDays, state.online, setDays) }
        if (s.nextDecisionAt != null) item { NextDecision(s, s.nextDecisionAt, state.online) } // absent d'un serveur 4.0
        item { LimitsPanel(s) }
        item { Controls(s, state, control) }
        item {
            Row(
                Modifier.fillMaxWidth().padding(top = 4.dp, start = 4.dp, end = 4.dp),
                Arrangement.SpaceBetween,
                Alignment.CenterVertically,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text("Positions", style = MaterialTheme.typography.titleMedium, color = Fg)
                    PillBadge(
                        text = "${live.positions.size}",
                        color = Muted,
                        background = PanelRaised,
                        horizontalPadding = 8.dp,
                        verticalPadding = 2.dp,
                    )
                }
                PillBadge(
                    text = "Expo ${Fmt.pct(s.grossExposure * 100)}",
                    color = Muted,
                    background = Panel,
                    borderColor = Line,
                    horizontalPadding = 10.dp,
                    verticalPadding = 3.dp,
                )
            }
        }
        if (live.positions.isEmpty()) {
            item {
                Column(
                    Modifier.fillMaxWidth().icarusCard().padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        "Aucune position ouverte",
                        style = MaterialTheme.typography.titleMedium,
                        color = Fg,
                    )
                    Text(
                        "Le bot rééquilibre le portefeuille une fois par jour.",
                        color = Muted,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }
        val scale = max(live.positions.maxOfOrNull { max(abs(it.weight), abs(it.targetWeight)) } ?: 0.0, 1e-6)
        items(live.positions, key = { it.symbol }) { p ->
            PositionRow(p, scale) { openSymbol(p.symbol) }
        }
        val missing = state.targets.filter { it.belowMinimum }
        if (missing.isNotEmpty()) item { MissingTargets(missing) }
        item { Spacer(Modifier.height(4.dp)) }
    }
    state.symbol?.let { symbol ->
        PositionSheet(symbol, live.positions.find { it.symbol == symbol }, s.mode, state.symbolFills) {
            openSymbol(null)
        }
    }
}

@Composable
private fun Header(s: Status, state: UiState) {
    val (label, color, bg) = stateLook(s.state)
    val error = state.connectionError
    val live = state.online
    val liveRunning = live && s.state == "running"
    val pulseAlpha = if (liveRunning) {
        val transition = rememberInfiniteTransition(label = "statusPulse")
        val a by transition.animateFloat(
            initialValue = 1f,
            targetValue = 0.35f,
            animationSpec = infiniteRepeatable(tween(1100), RepeatMode.Reverse),
            label = "dotAlpha",
        )
        a
    } else {
        1f
    }

    Column(
        Modifier.fillMaxWidth().padding(horizontal = 4.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(
            Modifier.fillMaxWidth(),
            Arrangement.SpaceBetween,
            Alignment.CenterVertically,
        ) {
            Row(
                Modifier
                    .clip(PillShape)
                    .background(if (live) bg else PanelRaised, PillShape)
                    .padding(horizontal = 10.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                Box(
                    Modifier
                        .size(7.dp)
                        .alpha(pulseAlpha)
                        .clip(CircleShape)
                        .background(if (live) color else Muted),
                )
                Text(
                    text = label,
                    color = if (live) color else Muted,
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.SemiBold,
                )
            }
            val (mColor, mBg) = modeColors(s.mode)
            PillBadge(
                text = "Compte ${modeLabel(s.mode)}",
                color = mColor,
                background = mBg,
                borderColor = if (s.mode == "réel") Down.copy(alpha = 0.45f) else Line,
            )
        }

        val since = state.liveAt?.let { " du ${Fmt.time(it.toDouble())}" }.orEmpty()
        val banner = if (error != null) "$error — chiffres$since, nouvel essai en cours" else s.reason
        if (banner != null) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .icarusCard(background = DownSoft, border = Down.copy(alpha = 0.4f), shape = ButtonShape)
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(Modifier.size(6.dp).clip(CircleShape).background(Down))
                Text(banner, color = Down, style = MaterialTheme.typography.bodySmall)
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                text = s.equity?.let(Fmt::usd) ?: "—",
                style = MaterialTheme.typography.displayMedium,
                color = Fg,
            )
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = Fmt.signedUsd(s.dailyPnl),
                    color = signColor(s.dailyPnl),
                    style = MaterialTheme.typography.titleMedium,
                )
                PillBadge(
                    text = Fmt.signedPct(s.dailyPnlPct),
                    color = signColor(s.dailyPnl),
                    background = signBg(s.dailyPnl),
                    horizontalPadding = 8.dp,
                    verticalPadding = 2.dp,
                )
                Text(
                    text = if (live) "aujourd'hui" else "ce jour-là",
                    color = Muted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}

@Composable
private fun EquityChart(points: List<EquityPoint>, days: Int, online: Boolean, setDays: (Int) -> Unit) {
    var touched by remember(points) { mutableStateOf<Int?>(null) }
    Column(
        Modifier.fillMaxWidth().icarusCard().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (points.size < 2) {
            Box(
                Modifier.fillMaxWidth().height(152.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    if (online) "La courbe apparaîtra après quelques minutes de fonctionnement."
                    else "Courbe indisponible hors connexion.",
                    color = Muted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        } else {
            val t0 = points.first().ts
            val span = max(points.last().ts - t0, 1.0)
            val low = points.minOf { it.equity }
            val high = points.maxOf { it.equity }
            val range = max(high - low, low * 1e-4)
            val shown = points[touched ?: points.lastIndex]
            val delta = shown.equity - points.first().equity
            val deltaPct = if (points.first().equity > 0) delta / points.first().equity * 100.0 else 0.0

            Row(
                Modifier.fillMaxWidth(),
                Arrangement.SpaceBetween,
                Alignment.CenterVertically,
            ) {
                if (touched == null) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            Fmt.signedUsd(delta),
                            color = signColor(delta),
                            style = MaterialTheme.typography.titleMedium,
                        )
                        PillBadge(
                            text = Fmt.signedPct(deltaPct),
                            color = signColor(delta),
                            background = signBg(delta),
                            horizontalPadding = 7.dp,
                            verticalPadding = 2.dp,
                        )
                    }
                    Text("sur la période", color = Muted, style = MaterialTheme.typography.bodySmall)
                } else {
                    Text(
                        Fmt.usd(shown.equity),
                        color = Fg,
                        style = MaterialTheme.typography.titleMedium,
                    )
                    Text(
                        Fmt.time(shown.ts),
                        color = Sun,
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
            }

            fun nearest(x: Float, width: Int): Int {
                val ts = t0 + span * (x / width).coerceIn(0f, 1f)
                return points.indices.minBy { abs(points[it].ts - ts) }
            }

            Canvas(
                Modifier
                    .fillMaxWidth()
                    .height(148.dp)
                    .semantics { contentDescription = "Courbe d'équité sur $days jours" }
                    .pointerInput(points) {
                        detectTapGestures(onPress = {
                            touched = nearest(it.x, size.width)
                            tryAwaitRelease()
                            touched = null
                        })
                    }
                    .pointerInput(points) {
                        detectHorizontalDragGestures(
                            onDragEnd = { touched = null },
                            onDragCancel = { touched = null },
                        ) { change, _ -> touched = nearest(change.position.x, size.width) }
                    },
            ) {
                val padTop = 10.dp.toPx()
                val padBottom = 10.dp.toPx()
                val usableH = size.height - padTop - padBottom

                fun at(p: EquityPoint) = Offset(
                    ((p.ts - t0) / span * size.width).toFloat(),
                    (padTop + usableH - (p.equity - low) / range * usableH).toFloat(),
                )

                val startY = at(points.first()).y
                drawLine(
                    color = Line,
                    start = Offset(0f, startY),
                    end = Offset(size.width, startY),
                    strokeWidth = 1.dp.toPx(),
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 8f)),
                )

                val linePath = Path()
                val areaPath = Path()
                points.forEachIndexed { i, p ->
                    val pt = at(p)
                    if (i == 0) {
                        linePath.moveTo(pt.x, pt.y)
                        areaPath.moveTo(pt.x, size.height)
                        areaPath.lineTo(pt.x, pt.y)
                    } else {
                        linePath.lineTo(pt.x, pt.y)
                        areaPath.lineTo(pt.x, pt.y)
                    }
                }
                val lastPt = at(points.last())
                areaPath.lineTo(lastPt.x, size.height)
                areaPath.close()

                drawPath(
                    path = areaPath,
                    brush = Brush.verticalGradient(
                        colors = listOf(Sun.copy(alpha = 0.24f), Sun.copy(alpha = 0.0f)),
                        startY = 0f,
                        endY = size.height,
                    ),
                )
                drawPath(
                    path = linePath,
                    color = Sun,
                    style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round),
                )

                val activeIdx = touched
                if (activeIdx != null) {
                    val o = at(points[activeIdx])
                    drawLine(
                        color = Muted.copy(alpha = 0.6f),
                        start = Offset(o.x, 0f),
                        end = Offset(o.x, size.height),
                        strokeWidth = 1.dp.toPx(),
                    )
                    drawCircle(color = Sun.copy(alpha = 0.28f), radius = 10.dp.toPx(), center = o)
                    drawCircle(color = Sun, radius = 4.5.dp.toPx(), center = o)
                } else {
                    drawCircle(color = Sun.copy(alpha = 0.25f), radius = 7.dp.toPx(), center = lastPt)
                    drawCircle(color = Sun, radius = 3.5.dp.toPx(), center = lastPt)
                }
            }
        }

        // Sélecteur de période segmenté
        Row(
            Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(10.dp))
                .background(Ink)
                .padding(4.dp),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            listOf(1 to "1 j", 7 to "7 j", 30 to "30 j", 365 to "1 an").forEach { (d, label) ->
                SegmentedTab(label, d == days, Modifier.weight(1f)) { setDays(d) }
            }
        }
    }
}

@Composable
private fun NextDecision(s: Status, next: Double, online: Boolean) {
    val now = System.currentTimeMillis() / 1000.0
    val text = when {
        s.state == "halted" -> "Aucun, tant que le bot est arrêté"
        s.state == "paused" -> "Suspendu pendant la pause"
        next <= now + 1 -> if (online) "En cours…" else "Inconnu hors connexion"
        else -> "${Fmt.time(next)} · dans ${Fmt.duration(next - now)}"
    }
    Column(Modifier.fillMaxWidth().icarusCard().padding(16.dp), Arrangement.spacedBy(6.dp)) {
        CardTitle("Prochain rebalancement")
        Text(text, color = Fg, style = MaterialTheme.typography.titleMedium)
    }
}

/** Paires voulues par la stratégie, mais que la taille du compte ne permet pas d'ouvrir. */
@Composable
private fun MissingTargets(missing: List<Target>) {
    var open by rememberSaveable { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().icarusCard().clickable { open = !open }.padding(16.dp), Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Text("${missing.size} paire(s) sous le minimum d'ordre", color = Fg, style = MaterialTheme.typography.titleMedium)
            Text(if (open) "Masquer" else "Voir", color = Sun, style = MaterialTheme.typography.labelMedium)
        }
        Text(
            "La stratégie les veut, mais le montant visé est inférieur à ce que Binance accepte. " +
                "Plus le compte est petit, moins il suit la stratégie.",
            color = Muted,
            style = MaterialTheme.typography.bodySmall,
        )
        if (open) missing.forEach {
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                Text(it.symbol.removeSuffix("USDT"), color = Fg, style = MaterialTheme.typography.bodyMedium)
                Text(
                    "${Fmt.usd(it.targetNotional)} visés, ${Fmt.usd(it.minNotional ?: 0.0)} minimum",
                    color = Muted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}

/** À quelle distance le bot est de se couper lui-même. */
@Composable
private fun LimitsPanel(s: Status) {
    Column(
        Modifier.fillMaxWidth().icarusCard().padding(16.dp),
        Arrangement.spacedBy(14.dp),
    ) {
        Text(
            "LIMITES DE SÉCURITÉ",
            color = Muted,
            style = MaterialTheme.typography.labelSmall,
        )
        Gauge("Perte du jour", -s.dailyPnlPct, s.limits.dailyLossPct)
        Gauge("Recul depuis le pic", -s.drawdownPct, s.limits.drawdownPct)
    }
}

@Composable
private fun Gauge(label: String, value: Double, limit: Double) {
    val target = if (limit > 0) (value / limit).coerceIn(0.0, 1.0).toFloat() else 0f
    val used by animateFloatAsState(targetValue = target, animationSpec = tween(350), label = "gauge")
    val barColor = if (target > 0.7f) Down else Sun
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Text(label, style = MaterialTheme.typography.bodyMedium, color = Fg)
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    Fmt.pct(max(value, 0.0)),
                    color = if (target > 0.7f) Down else Fg,
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    "/ coupe à ${Fmt.pct(limit)}",
                    color = Muted,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
        Canvas(Modifier.fillMaxWidth().height(6.dp)) {
            val radius = CornerRadius(size.height / 2f, size.height / 2f)
            drawRoundRect(color = Line, cornerRadius = radius)
            if (used > 0.001f) {
                drawRoundRect(
                    color = barColor,
                    size = Size(max(size.width * used, size.height), size.height),
                    cornerRadius = radius,
                )
            }
        }
    }
}

@Composable
private fun Controls(s: Status, state: UiState, control: (String, String) -> Unit) {
    var confirm by remember { mutableStateOf<String?>(null) }
    val free = state.pendingAction == null && state.online
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
        when (s.state) {
            "halted" -> Button(
                onClick = { confirm = "resume" },
                modifier = Modifier.weight(1f).height(48.dp),
                enabled = free,
                shape = ButtonShape,
                colors = ButtonDefaults.buttonColors(containerColor = Sun, contentColor = Ink),
            ) { Text("Reprendre") }

            "paused" -> Button(
                onClick = { control("resume", "Bot relancé") },
                modifier = Modifier.weight(1f).height(48.dp),
                enabled = free,
                shape = ButtonShape,
                colors = ButtonDefaults.buttonColors(containerColor = Sun, contentColor = Ink),
            ) { Text("Reprendre") }

            else -> OutlinedButton(
                onClick = { control("pause", "Bot en pause") },
                modifier = Modifier.weight(1f).height(48.dp),
                enabled = free,
                shape = ButtonShape,
                border = BorderStroke(1.dp, if (free) Line else Line.copy(alpha = 0.4f)),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = Fg),
            ) { Text("Mettre en pause") }
        }

        val canFlatten = free && s.openPositions > 0
        OutlinedButton(
            onClick = { confirm = "flatten" },
            modifier = Modifier.weight(1f).height(48.dp),
            enabled = canFlatten,
            shape = ButtonShape,
            border = BorderStroke(
                1.dp,
                if (canFlatten) Down.copy(alpha = 0.55f) else Line.copy(alpha = 0.4f),
            ),
            colors = ButtonDefaults.outlinedButtonColors(
                containerColor = if (canFlatten) DownSoft else Color.Transparent,
                contentColor = Down,
            ),
        ) {
            if (state.pendingAction == "flatten") {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    CircularProgressIndicator(
                        color = Down,
                        strokeWidth = 2.dp,
                        modifier = Modifier.size(14.dp),
                    )
                    Text("Fermeture…")
                }
            } else {
                Text("Tout fermer")
            }
        }
    }
    when (confirm) {
        "flatten" -> ConfirmDialog(
            title = "Fermer ${s.openPositions} position(s) ?",
            text = "Chaque position est soldée au prix du marché, puis le bot passe en pause.",
            action = "Tout fermer",
            onDismiss = { confirm = null },
        ) { control("flatten", "Positions fermées, bot en pause") }

        "resume" -> ConfirmDialog(
            title = "Reprendre après l'arrêt de sécurité ?",
            text = "Cause : ${s.reason ?: "inconnue"}. Les limites de perte repartiront de l'équité actuelle.",
            action = "Reprendre",
            destructive = false,
            onDismiss = { confirm = null },
        ) { control("resume", "Bot relancé") }
    }
}

/** Short à gauche, long à droite ; le trait clair marque la cible de la stratégie. */
@Composable
private fun PositionRow(p: Position, scale: Double, onClick: () -> Unit) {
    val long = p.side == "long"
    val sideColor = if (long) Up else Down
    val sideBg = if (long) UpSoft else DownSoft

    Column(
        Modifier.fillMaxWidth().icarusCard().clickable(onClickLabel = "Détail", onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(
            Modifier.fillMaxWidth(),
            Arrangement.SpaceBetween,
            Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    p.symbol.removeSuffix("USDT"),
                    style = MaterialTheme.typography.titleMedium,
                    color = Fg,
                )
                PillBadge(
                    text = if (long) "LONG" else "SHORT",
                    color = sideColor,
                    background = sideBg,
                    horizontalPadding = 7.dp,
                    verticalPadding = 2.dp,
                )
            }
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    Fmt.signedUsd(p.unrealizedPnl),
                    color = signColor(p.unrealizedPnl),
                    style = MaterialTheme.typography.titleMedium,
                )
                Text(
                    Fmt.signedPct(p.unrealizedPct),
                    color = signColor(p.unrealizedPnl).copy(alpha = 0.85f),
                    style = MaterialTheme.typography.labelMedium,
                )
            }
        }

        Canvas(Modifier.fillMaxWidth().height(10.dp)) {
            val mid = size.width / 2f
            fun x(w: Double) = (mid + w / scale * mid).toFloat()
            // Axe central et rail de fond
            drawRoundRect(
                color = Line,
                topLeft = Offset(0f, size.height / 2f - 1.5.dp.toPx()),
                size = Size(size.width, 3.dp.toPx()),
                cornerRadius = CornerRadius(2.dp.toPx(), 2.dp.toPx()),
            )
            // Barre de poids actuel
            val end = x(p.weight).coerceIn(0f, size.width)
            val barLeft = minOf(mid, end)
            val barWidth = abs(end - mid)
            if (barWidth > 1f) {
                drawRoundRect(
                    color = sideColor,
                    topLeft = Offset(barLeft, 1.dp.toPx()),
                    size = Size(barWidth, size.height - 2.dp.toPx()),
                    cornerRadius = CornerRadius(3.dp.toPx(), 3.dp.toPx()),
                )
            }
            // Trait central subtil
            drawLine(
                color = Muted.copy(alpha = 0.4f),
                start = Offset(mid, 0f),
                end = Offset(mid, size.height),
                strokeWidth = 1.dp.toPx(),
            )
            // Marqueur blanc de la cible
            val t = x(p.targetWeight).coerceIn(1.5.dp.toPx(), size.width - 1.5.dp.toPx())
            drawLine(
                color = Fg,
                start = Offset(t, -2.dp.toPx()),
                end = Offset(t, size.height + 2.dp.toPx()),
                strokeWidth = 2.dp.toPx(),
                cap = StrokeCap.Round,
            )
        }

        Row(
            Modifier.fillMaxWidth(),
            Arrangement.SpaceBetween,
        ) {
            Text(
                Fmt.usd(p.notional),
                color = Muted,
                style = MaterialTheme.typography.bodySmall,
            )
            Text(
                "Entrée ${Fmt.price(p.entry)}  →  ${Fmt.price(p.mark)}",
                color = Muted,
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
