package com.icarus.app

import android.Manifest
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

class IcarusApp : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannels(
            listOf(
                NotificationChannel(CHANNEL, "Alertes du bot", NotificationManager.IMPORTANCE_HIGH),
                NotificationChannel(CHANNEL_QUIET, "Activité du bot", NotificationManager.IMPORTANCE_LOW),
            ),
        )
        // 15 min est le plancher d'Android.  Pour une alerte à la seconde, le serveur
        // sait aussi écrire sur Telegram.  Pas de contrainte réseau : quand le bot
        // tourne sur ce téléphone, il répond même hors connexion.
        WorkManager.getInstance(this).enqueueUniquePeriodicWork(
            "alertes", ExistingPeriodicWorkPolicy.UPDATE,
            PeriodicWorkRequestBuilder<AlertWorker>(15, TimeUnit.MINUTES).build(),
        )
    }

    companion object {
        const val CHANNEL = "alertes"
        const val CHANNEL_QUIET = "activite"
    }
}

/** Relève les événements graves, signale un serveur muet et rafraîchit le widget. */
class AlertWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val context = applicationContext
        val settings = Settings(context)
        val server = settings.server ?: return Result.success()
        // Téléphone hors ligne : cela ne dit rien de l'état d'un serveur distant.
        if (!ServerUrl.isLocal(server.url) && !isOnline(context)) return Result.success()

        val api = Api(server)
        val prefs = settings.alerts
        val seen = settings.lastEventId
        val events: List<Event>
        val live: Live
        try {
            events = api.events(maxOf(seen, 0))
            live = Live(api.status(), api.positions())
        } catch (e: ApiException) {
            // Deux échecs de suite : une coupure passagère ne mérite pas d'alerte.
            settings.failures += 1
            if (settings.failures == 2 && prefs.unreachable) {
                notify(context, Alert(Alerts.UNREACHABLE, "Bot injoignable", e.message.orEmpty()))
            }
            StatusWidget.refresh(context)
            return Result.success()
        }
        // L'utilisateur a changé de serveur pendant la requête : ces données sont périmées.
        if (settings.server != server) return Result.success()

        if (settings.failures >= 2) NotificationManagerCompat.from(context).cancel(Alerts.UNREACHABLE)
        settings.failures = 0
        settings.saveSnapshot(live)
        StatusWidget.refresh(context)

        val (limit, warned) = Alerts.forLimits(live.status, settings.limitWarned, prefs)
        settings.limitWarned = warned
        limit?.let { notify(context, it) }

        settings.lastEventId = maxOf(events.maxOfOrNull { it.id } ?: 0, seen, 0)
        // Premier passage : l'historique n'est pas une nouvelle.
        if (seen >= 0) Alerts.forEvents(events, prefs).forEach { notify(context, it) }
        return Result.success()
    }

    companion object {
        private fun isOnline(context: Context) =
            context.getSystemService(ConnectivityManager::class.java).activeNetwork != null

        fun canNotify(context: Context): Boolean =
            NotificationManagerCompat.from(context).areNotificationsEnabled() &&
                (Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(
                    context, Manifest.permission.POST_NOTIFICATIONS,
                ) == PackageManager.PERMISSION_GRANTED)

        @Suppress("MissingPermission") // vérifiée par canNotify
        fun notify(context: Context, alert: Alert) {
            if (!canNotify(context)) return
            val open = PendingIntent.getActivity(
                context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
            )
            val channel = if (alert.urgent) IcarusApp.CHANNEL else IcarusApp.CHANNEL_QUIET
            NotificationManagerCompat.from(context).notify(
                alert.id,
                NotificationCompat.Builder(context, channel)
                    .setSmallIcon(R.drawable.ic_notif).setContentTitle(alert.title).setContentText(alert.text)
                    .setStyle(NotificationCompat.BigTextStyle().bigText(alert.text))
                    .setPriority(if (alert.urgent) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_LOW)
                    .setContentIntent(open).setAutoCancel(true).build(),
            )
        }
    }
}
