# Crypto Workstation

A desktop decision-support tool for crypto pairs: historical and live OHLCV, indicators,
market structure, multi-timeframe alignment, historical probability forecasts, a rule-based
LONG / SHORT / WAIT decision, hypothetical trade plans, a backtesting lab, and a scanner.

It is an analytical tool. It does not predict the market with certainty and does not place orders.

## Run

    pip install -r requirements.txt
    python main.py

Data lives in `data_store/`: a SQLite database, byte-for-byte copies of every imported file
under `data_store/uploads/` and `settings.json`. Logs go to `logs/workstation.log`.

## Test

    python -m pytest -q

## Pages

- **Scanner.** All eight pairs in one table: price, 4H/1H/15m trend, bullish / bearish / sideways
  probabilities, decision, alignment, ADX, risk/reward, data status, last candle time. Sort by any
  column or by the ranking presets. Buttons: Run analysis, Sync live data from Binance.
- **Coin Analysis.** Candlestick chart with EMA 20/50, Supertrend and support/resistance levels;
  timeframe summaries with structure events, liquidity sweeps and RSI divergence; indicator readings;
  probability forecast by horizon with out-of-sample check; hypothetical long and short plans;
  the decision with supporting and non-met checks; plain-English explanation.
- **Backtesting Lab.** Pick entry conditions and direction. Results show all history, in-sample,
  out-of-sample, and trending-regime trades, with a buy-and-hold benchmark. Fees and slippage are on.
- **Datasets.** Import queue. Each file gets its own pair, timeframe and source, pre-filled from
  the filename. Append or replace. Originals are preserved.
- **Settings.** Every threshold, persisted to `data_store/settings.json`.

## How the numbers are produced

- **Indicators** are causal. Each value uses only bars up to and including that bar. A test checks
  that adding future candles never changes earlier values.
- **Swing pivots** are confirmed only after the required number of bars have closed, so pivots are never used early.
- **Probabilities** are historical frequencies. The current indicator state (EMA cross, Supertrend,
  RSI band, MACD sign, volume band, ADX regime) is matched against past bars. The outcome of each
  past bar over 4, 8, 12 and 24 hours is labelled UP, DOWN or SIDEWAYS, using a band of ATR%.
  A chronological split checks whether this beats always guessing the most common outcome.
- **Decision** is rule-based. A side is chosen only if every check passes. Each check and its result
  is listed. Thresholds are set in Settings.
- **Expected value** is approximate. It uses the horizon's UP and DOWN probabilities as proxies
  for reaching target 2 or the stop, after round-trip fees and slippage.
- **Live data** comes from Binance's public klines endpoint, with no API key. Only closed candles are
  stored, under the source "Binance API", separate from historical files. Failures are reported and do not change stored data.

## Known limits

- **Live Binance sync** was tested with mocked responses only. The build environment could not reach
  api.binance.com. Run "Sync live data" once and check the log.

- **Machine learning** models (logistic regression, random forest, gradient boosting) are not included.
  The transparent historical-analogue engine comes first. Add ML only after it shows out-of-sample value.
- **Charts** use matplotlib rather than Plotly, to avoid a heavy embedded browser dependency.
- **Explanations** are template-based and built only from the calculated values. No LLM is called.
- **Multi-exchange** support is limited to Binance data. Other sources must be imported as separate
  sources; the app never mixes them silently.
- Only the 4H timeframe drives probabilities. 1H and 15m are used for confirmation and entry checks.
  If they are not loaded, the decision is WAIT when "require all timeframes" is on (the default).

## Phone app and automatic signals

The phone app shows the latest LONG / SHORT / WAIT per pair. It does no analysis itself.

**How it works.** A GitHub Actions job runs `scripts/export_latest.py` every four hours. The script
pulls the latest Binance data, runs the same analysis as the desktop app, and writes `docs/latest.json`.
GitHub Pages publishes that file. The Android app in `android/` reads it, and a background check
sends a notification when a pair's decision changes.

**Setup, once:**
1. Create a GitHub repository and push this project to it. Keep it public so GitHub Pages works on the free plan.
   The project contains no keys or personal data, and `.gitignore` keeps `data_store/` out.
2. In the repository, go to **Settings → Pages**, choose **Deploy from a branch**, branch `main`, folder `/docs`.
3. Go to **Actions**, open the **signals** workflow, and press **Run workflow** once. After it finishes,
   `https://YOUR-GITHUB-USERNAME.github.io/YOUR-REPO/latest.json` should open in a browser.
4. In `android/app/src/main/java/com/example/cryptosignal/Config.kt`, set `SIGNALS_URL` to that address.
5. Open the `android` folder in Android Studio, let it sync, and choose **Build → Build APK(s)**.
   The file appears at `android/app/build/outputs/apk/debug/app-debug.apk`. Copy it to your phone and install it.
   You may need to allow installs from unknown sources.

**Status:** the Python export and its tests are verified. The Android app and the GitHub workflow
have not been compiled or run, so expect a first build to surface a small fix.
