package com.example.cryptosignal

import android.Manifest
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

class MainActivity : ComponentActivity() {

    private lateinit var listBox: LinearLayout
    private lateinit var statusText: TextView

    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildScreen()
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        scheduleBackgroundChecks()
        refresh()
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 48, 32, 32)
            setBackgroundColor(Color.parseColor("#0F1216"))
        }

        val title = TextView(this).apply {
            text = "Crypto Signal"
            textSize = 22f
            setTextColor(Color.WHITE)
        }
        statusText = TextView(this).apply {
            textSize = 13f
            setTextColor(Color.parseColor("#8B96A5"))
            setPadding(0, 8, 0, 24)
        }
        val refreshBtn = Button(this).apply {
            text = "Refresh"
            setOnClickListener { refresh() }
        }
        listBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val footer = TextView(this).apply {
            text = "Analysis output for information only. Not a trading instruction. " +
                "Probabilities are historical frequencies, not predictions."
            textSize = 12f
            setTextColor(Color.parseColor("#8B96A5"))
            gravity = Gravity.START
            setPadding(0, 24, 0, 0)
        }

        root.addView(title)
        root.addView(statusText)
        root.addView(refreshBtn)
        root.addView(listBox)
        root.addView(footer)

        setContentView(ScrollView(this).apply {
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            addView(root)
        })
    }

    private fun refresh() {
        statusText.text = "Loading…"
        Thread {
            try {
                val doc = SignalClient.fetch(SIGNALS_URL)
                runOnUiThread { render(doc) }
            } catch (e: Exception) {
                runOnUiThread { statusText.text = "Could not load signals: ${e.message}. Check your connection." }
            }
        }.start()
    }

    private fun render(doc: SignalDoc) {
        statusText.text = "Last analysis (UTC): ${doc.generatedAt}   •   horizon ${doc.horizon}"
        listBox.removeAllViews()
        if (doc.trackHeadline.isNotEmpty()) {
            listBox.addView(TextView(this).apply {
                text = "Track record\n" + doc.trackHeadline
                textSize = 13f
                setTextColor(Color.parseColor("#F0B429"))
                setPadding(0, 24, 0, 8)
            })
        }
        for (p in doc.pairs) {
            val colour = when (p.decision) {
                "LONG BIAS" -> "#2ECC71"
                "SHORT BIAS" -> "#E74C3C"
                else -> "#8B96A5"
            }
            val header = TextView(this).apply {
                text = "${p.pair}   ${p.decision}"
                textSize = 18f
                setTextColor(Color.parseColor(colour))
                setPadding(0, 32, 0, 4)
            }
            val detail = TextView(this).apply {
                val probs = if (p.bullish != null && p.bearish != null) {
                    "Up ${pct(p.bullish)}  •  Down ${pct(p.bearish)}  •  Sideways ${pct(p.sideways)}\n"
                } else ""
                text = probs + p.reason + "\nData: ${p.dataStatus}"
                textSize = 13f
                setTextColor(Color.parseColor("#D7DDE5"))
            }
            listBox.addView(header)
            listBox.addView(detail)
        }
        if (doc.trackRecent.isNotEmpty()) {
            listBox.addView(TextView(this).apply {
                text = "Recent signals\n" + doc.trackRecent.joinToString("\n")
                textSize = 12f
                setTextColor(Color.parseColor("#8B96A5"))
                setPadding(0, 24, 0, 0)
            })
        }
    }

    private fun pct(x: Double?): String = if (x == null) "n/a" else String.format("%.0f%%", x * 100)

    private fun scheduleBackgroundChecks() {
        val request = PeriodicWorkRequestBuilder<SignalWorker>(CHECK_HOURS, TimeUnit.HOURS).build()
        WorkManager.getInstance(this).enqueueUniquePeriodicWork(
            "signal-check", ExistingPeriodicWorkPolicy.KEEP, request
        )
    }
}
