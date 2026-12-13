package com.example.cryptosignal

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Worker
import androidx.work.WorkerParameters

/** Runs in the background every few hours. Notifies only when a pair's decision changes. */
class SignalWorker(context: Context, params: WorkerParameters) : Worker(context, params) {

    override fun doWork(): Result {
        return try {
            val doc = SignalClient.fetch(SIGNALS_URL)
            val prefs = applicationContext.getSharedPreferences("signals", Context.MODE_PRIVATE)
            val changes = mutableListOf<String>()
            val edit = prefs.edit()
            for (p in doc.pairs) {
                val key = "last_${p.pair}"
                val previous = prefs.getString(key, null)
                if (previous != null && previous != p.decision) {
                    changes.add("${p.pair}: $previous → ${p.decision}")
                }
                edit.putString(key, p.decision)
            }
            edit.apply()
            if (changes.isNotEmpty()) notify(changes.joinToString("\n"))
            Result.success()
        } catch (e: Exception) {
            Result.retry()
        }
    }

    private fun notify(text: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(applicationContext, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) return

        val channelId = "signal-changes"
        if (Build.VERSION.SDK_INT >= 26) {
            val manager = applicationContext.getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(
                NotificationChannel(channelId, "Decision changes", NotificationManager.IMPORTANCE_DEFAULT)
            )
        }
        val note = NotificationCompat.Builder(applicationContext, channelId)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Signal changed")
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(applicationContext).notify(1001, note)
    }
}
