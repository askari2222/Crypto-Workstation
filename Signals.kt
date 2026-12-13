package com.example.cryptosignal

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class PairSignal(
    val pair: String,
    val decision: String,
    val reason: String,
    val price: Double?,
    val bullish: Double?,
    val bearish: Double?,
    val sideways: Double?,
    val dataStatus: String,
    val priceTs: String
)

data class SignalDoc(
    val generatedAt: String,
    val horizon: String,
    val pairs: List<PairSignal>,
    val trackHeadline: String,
    val trackRecent: List<String>
)

object SignalClient {
    fun fetch(url: String): SignalDoc {
        val conn = URL(url).openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 15_000
            conn.readTimeout = 15_000
            conn.useCaches = false
            conn.setRequestProperty("Cache-Control", "no-cache")
            if (conn.responseCode != 200) throw IllegalStateException("Server returned HTTP ${conn.responseCode}")
            val text = conn.inputStream.bufferedReader().use { it.readText() }
            return parse(text)
        } finally {
            conn.disconnect()
        }
    }

    fun parse(text: String): SignalDoc {
        val root = JSONObject(text)
        val arr = root.getJSONArray("pairs")
        val pairs = (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            PairSignal(
                pair = o.getString("pair"),
                decision = o.optString("decision", "WAIT"),
                reason = o.optString("reason", ""),
                price = o.optDouble("price", Double.NaN).takeUnless { it.isNaN() },
                bullish = o.optDouble("bullish", Double.NaN).takeUnless { it.isNaN() },
                bearish = o.optDouble("bearish", Double.NaN).takeUnless { it.isNaN() },
                sideways = o.optDouble("sideways", Double.NaN).takeUnless { it.isNaN() },
                dataStatus = o.optString("data_status", ""),
                priceTs = o.optString("price_ts", "")
            )
        }
        val track = root.optJSONObject("track_record")
        val recentArr = track?.optJSONArray("recent")
        val recent = if (recentArr == null) emptyList() else (0 until recentArr.length()).map { recentArr.getString(it) }
        return SignalDoc(
            root.optString("generated_at_utc", ""),
            root.optString("horizon", ""),
            pairs,
            track?.optString("headline", "No track record yet.") ?: "No track record yet.",
            recent
        )
    }
}
