package com.icarus.app

import android.Manifest
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

class IcarusApp : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "Alertes du bot", NotificationManager.IMPORTANCE_HIGH),
        )
        // 15 min est le plancher d'Android.  Pour une alerte à la seconde, le serveur
        // sait aussi écrire sur Telegram.
        WorkManager.getInstance(this).enqueueUniquePeriodicWork(
            "alertes", ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<AlertWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints(requiredNetworkType = NetworkType.CONNECTED)).build(),
        )
    }

    companion object {
        const val CHANNEL = "alertes"
    }
}

/** Relève les événements graves, et signale un serveur qui ne répond plus. */
class AlertWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val settings = Settings(applicationContext)
        val api = Api(settings.server ?: return Result.success())
        val seen = settings.lastEventId
        val events = try {
            api.events(maxOf(seen, 0))
        } catch (e: ApiException) {
            // Deux échecs de suite : une coupure passagère ne mérite pas d'alerte.
            settings.failures += 1
            if (settings.failures == 2) notify(1, "Bot injoignable", e.message.orEmpty())
            return Result.success()
        }
        settings.failures = 0
        events.maxOfOrNull { it.id }?.let { settings.lastEventId = it }
        // Premier passage : l'historique n'est pas une nouvelle.
        if (seen < 0) return Result.success()
        val serious = events.filter { it.level != "info" }
        serious.firstOrNull()?.let {
            val more = if (serious.size > 1) " (+${serious.size - 1})" else ""
            notify(2, if (it.level == "critical") "Alerte critique$more" else "Icarus$more", it.message)
        }
        return Result.success()
    }

    private fun notify(id: Int, title: String, text: String) {
        val allowed = Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(
            applicationContext, Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!allowed) return
        val open = PendingIntent.getActivity(
            applicationContext, 0, Intent(applicationContext, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE,
        )
        NotificationManagerCompat.from(applicationContext).notify(
            id,
            NotificationCompat.Builder(applicationContext, IcarusApp.CHANNEL)
                .setSmallIcon(R.drawable.ic_notif).setContentTitle(title).setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setContentIntent(open).setAutoCancel(true).build(),
        )
    }
}
