package com.icarus.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews
import androidx.compose.ui.graphics.toArgb
import com.icarus.app.ui.Down
import com.icarus.app.ui.Fmt
import com.icarus.app.ui.Muted
import com.icarus.app.ui.signColor
import com.icarus.app.ui.stateLook

/** Équité et état du bot sur l'écran d'accueil, au rythme du relevé des alertes. */
class StatusWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val views = render(context)
        ids.forEach { manager.updateAppWidget(it, views) }
    }

    companion object {
        fun refresh(context: Context) {
            val manager = AppWidgetManager.getInstance(context) ?: return
            val ids = manager.getAppWidgetIds(ComponentName(context, StatusWidget::class.java))
            if (ids.isNotEmpty()) manager.updateAppWidget(ids, render(context))
        }

        private fun render(context: Context) = RemoteViews(context.packageName, R.layout.widget).apply {
            val settings = Settings(context)
            val snapshot = settings.snapshot
            val status = snapshot?.live?.status
            val look = status?.let { stateLook(it.state) }
            val lost = settings.failures > 0
            setTextViewText(R.id.state, if (lost) "Injoignable" else look?.label ?: "Non connecté")
            setTextColor(R.id.state, (if (lost) Down else look?.color ?: Muted).toArgb())
            // Verrouillée, l'app ne montre rien : l'écran d'accueil non plus.
            val hidden = settings.lock
            setTextViewText(R.id.equity, if (hidden) "••••" else status?.equity?.let(Fmt::usd) ?: "—")
            setTextViewText(R.id.daily, if (hidden || status == null) "" else "${Fmt.signedPct(status.dailyPnlPct)} aujourd'hui")
            setTextColor(R.id.daily, signColor(status?.dailyPnl ?: 0.0).toArgb())
            setTextViewText(R.id.updated, snapshot?.let { "relevé ${Fmt.time(it.at.toDouble())}" }.orEmpty())
            setOnClickPendingIntent(
                R.id.root,
                PendingIntent.getActivity(
                    context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
                ),
            )
        }
    }
}
