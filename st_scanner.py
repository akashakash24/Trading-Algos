"""
Supertrend Breach Scanner
=========================
Scans NSE F&O stocks for Supertrend(7, 3) 5-minute direction flips.

  🟢 BULLISH BREACH  — trend just flipped SELL → BUY
  🔴 BEARISH BREACH  — trend just flipped BUY  → SELL

Refreshes every 10 seconds; re-scans full universe at each 5m candle boundary.
"""

import time
import sys
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import pytz
from growwapi import GrowwAPI
import pandas as pd
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ── credentials ───────────────────────────────────────────────────────────────
API_KEY    = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjQ3OTM5NTgsImlhdCI6MTc3NjM5Mzk1OCwibmJmIjoxNzc2MzkzOTU4LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCIwOTA3ZmU0Mi1iNDlkLTQ4ODMtYjY1NC1hMTA5MTUzYTMxMzBcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjQ2YTkxNDY4LWQ1ZmYtNGU5Ni05ZGY4LTA0NjdlNTdhYjRlYlwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIyNDAxOjQ5MDA6MWNiODoxOTVjOmM5YzU6YjM0Yjo0Y2UyOjU4YzcsMTcyLjY4Ljc5LjE0MCwzNS4yNDEuMjMuMTIzXCIsXCJ0d29GYUV4cGlyeVRzXCI6MjU2NDc5Mzk1ODYxMixcInZlbmRvck5hbWVcIjpcImdyb3d3QXBpXCJ9IiwiaXNzIjoiYXBleC1hdXRoLXByb2QtYXBwIn0.cMJb-lyitjjbCqF0Ya4tp6-KsOWx5mICIZ8QhuJROlSdQYMUhn-RDIFPCXbiNwl90SR06aEgB49xJKMYeLY78Q"
API_SECRET = "V43IW_wFqj5c1GEr_q5U_6T6CgHYKwgU"

# ── config ────────────────────────────────────────────────────────────────────
EXCHANGE        = "NSE"
SEGMENT         = GrowwAPI.SEGMENT_CASH
ST_PERIOD       = 7
ST_FACTOR       = 3.0
INTERVAL_MIN    = 5
LOOKBACK_DAYS   = 3        # days of history for ST warmup
BREACH_BARS     = 2        # flag breach if flip occurred within last N bars
MAX_WORKERS     = 20       # parallel API threads
REFRESH_SEC     = 10       # poll interval (seconds)

IST             = pytz.timezone("Asia/Calcutta")
MARKET_OPEN_H   = 9
MARKET_OPEN_M   = 15
MARKET_CLOSE_H  = 15
MARKET_CLOSE_M  = 30

# ── NSE F&O universe ──────────────────────────────────────────────────────────
FNO_STOCKS = [
    # Index
    "NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY",
    # Banking & Finance
    "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK",
    "INDUSINDBK", "FEDERALBNK", "BANDHANBNK", "PNB", "BANKBARODA",
    "BAJFINANCE", "BAJAJFINSV", "CHOLAFIN", "MUTHOOTFIN",
    "SBILIFE", "HDFCLIFE", "ICICIGI",
    # IT
    "TCS", "INFY", "WIPRO", "HCLTECH", "TECHM",
    "LTIM", "MPHASIS", "PERSISTENT", "COFORGE", "OFSS",
    # Auto
    "MARUTI", "TATAMOTORS", "M&M", "BAJAJ-AUTO", "HEROMOTOCO",
    "EICHERMOT", "TVSMOTOR", "ASHOKLEY", "MOTHERSON",
    # Metals & Mining
    "TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "SAIL",
    "NMDC", "NATIONALUM", "HINDZINC", "COALINDIA",
    # Energy & Oil
    "RELIANCE", "ONGC", "BPCL", "IOC", "HINDPETRO",
    "GAIL", "PETRONET", "TATAPOWER", "NTPC",
    "POWERGRID", "ADANIPORTS", "ADANIENT", "ADANIGREEN",
    # Pharma
    "SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "APOLLOHOSP",
    "AUROPHARMA", "BIOCON", "LUPIN", "ALKEM",
    # FMCG & Consumer
    "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR",
    "MARICO", "COLPAL", "GODREJCP", "TRENT", "DMART",
    # Cement & Construction
    "ULTRACEMCO", "GRASIM", "AMBUJACEM", "ACC", "SHREECEM",
    "LT", "SIEMENS", "ABB",
    # Telecom
    "BHARTIARTL",
    # Real Estate
    "DLF", "GODREJPROP", "OBEROIRLTY", "PRESTIGE",
    # Misc
    "TITAN", "ASIANPAINT", "PIDILITIND", "HAVELLS",
    "ZOMATO", "PAYTM", "NYKAA", "IRCTC", "INDIGO",
]


# ── Supertrend (Pine Script exact port) ──────────────────────────────────────
def supertrend1(candles, atr_period=7, multiplier=3.0):
    if len(candles) < atr_period + 1:
        return None

    highs, lows, closes = [], [], []
    for c in candles:
        try:
            highs.append(float(c[2]))
            lows.append(float(c[3]))
            closes.append(float(c[4]))
        except (IndexError, TypeError, ValueError):
            continue

    n = len(closes)
    if n < atr_period + 1:
        return None

    tr = [0.0] * n
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i],
                    abs(highs[i] - closes[i - 1]),
                    abs(lows[i]  - closes[i - 1]))

    atr = [0.0] * n
    atr[atr_period - 1] = sum(tr[:atr_period]) / atr_period
    for i in range(atr_period, n):
        atr[i] = (atr[i - 1] * (atr_period - 1) + tr[i]) / atr_period

    lower_band = [0.0] * n
    upper_band = [0.0] * n
    trend      = [0]   * n

    for i in range(n):
        hl2 = (highs[i] + lows[i]) / 2.0
        nl  = hl2 - multiplier * atr[i]
        nu  = hl2 + multiplier * atr[i]

        if i == 0:
            lower_band[i] = nl
            upper_band[i] = nu
            trend[i]      = -1
            continue

        prev_c = closes[i - 1]
        pl, pu = lower_band[i - 1], upper_band[i - 1]

        lower_band[i] = nl if (nl > pl or prev_c < pl) else pl
        upper_band[i] = nu if (nu < pu or prev_c > pu) else pu

        if trend[i - 1] == -1:
            trend[i] = 1 if closes[i] > upper_band[i] else -1
        else:
            trend[i] = -1 if closes[i] < lower_band[i] else 1

    st_vals     = [lower_band[i] if trend[i] == 1 else upper_band[i] for i in range(n)]
    buy_signal  = [(trend[i] == 1  and trend[i - 1] == -1) if i > 0 else False for i in range(n)]
    sell_signal = [(trend[i] == -1 and trend[i - 1] == 1)  if i > 0 else False for i in range(n)]

    return pd.DataFrame({
        "supertrend": st_vals,
        "trend":      trend,
        "Buy":        buy_signal,
        "Sell":       sell_signal,
    })


# ── candle fetcher ────────────────────────────────────────────────────────────
def get_candles(groww, symbol, now):
    """Fetch 5m candles from today's market open to now (same pattern as other scripts)."""
    mo = now.replace(hour=MARKET_OPEN_H, minute=MARKET_OPEN_M, second=0, microsecond=0)
    try:
        r = groww.get_historical_candle_data(
            trading_symbol=symbol,
            exchange=EXCHANGE,
            segment=SEGMENT,
            start_time=mo.strftime("%Y-%m-%dT%H:%M:%S"),
            end_time=now.strftime("%Y-%m-%dT%H:%M:%S"),
            interval_in_minutes=INTERVAL_MIN,
        )
        return r.get("candles", []) if isinstance(r, dict) else (r or [])
    except Exception:
        return []


# ── candle boundary ───────────────────────────────────────────────────────────
def candle_boundary(now):
    mo = now.replace(hour=MARKET_OPEN_H, minute=MARKET_OPEN_M, second=0, microsecond=0)
    if now < mo:
        return mo
    elapsed = (now - mo).total_seconds()
    done    = int(elapsed // (INTERVAL_MIN * 60))
    return mo + timedelta(minutes=done * INTERVAL_MIN)


# ── full scan (parallel) ──────────────────────────────────────────────────────
def _scan_one(groww, symbol, now):
    """Fetch + compute ST for one symbol.
    Returns (symbol, result_type, ltp, st, trend, pct_dist)
    pct_dist = % distance of LTP from ST line (positive = above ST).
    """
    candles = get_candles(groww, symbol, now)
    if len(candles) < ST_PERIOD + BREACH_BARS + 1:
        return symbol, "skip", 0, 0, 0, 0.0

    df = supertrend1(candles, atr_period=ST_PERIOD, multiplier=ST_FACTOR)
    if df is None or len(df) < BREACH_BARS + 1:
        return symbol, "skip", 0, 0, 0, 0.0

    recent     = df.tail(BREACH_BARS)
    last_close = float(candles[-1][4])
    last_st    = float(df["supertrend"].iloc[-1])
    last_trend = int(df["trend"].iloc[-1])
    pct_dist   = ((last_close - last_st) / last_st * 100) if last_st != 0 else 0.0

    if recent["Buy"].any():
        return symbol, "bull", last_close, last_st, last_trend, pct_dist
    elif recent["Sell"].any():
        return symbol, "bear", last_close, last_st, last_trend, pct_dist
    return symbol, "none", last_close, last_st, last_trend, pct_dist


def run_scan(groww, now):
    bullish, bearish, skipped = [], [], []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {ex.submit(_scan_one, groww, sym, now): sym for sym in FNO_STOCKS}
        for fut in as_completed(futures):
            try:
                sym, result, ltp, st, trend, pct = fut.result()
                if result == "bull":
                    bullish.append((sym, ltp, st, trend, pct))
                elif result == "bear":
                    bearish.append((sym, ltp, st, trend, pct))
                elif result == "skip":
                    skipped.append(sym)
            except Exception:
                skipped.append(futures[fut])

    # ── rank: top-5 breakout by highest % above ST ──────────────────────────
    # ── rank: top-5 breakdown by highest % below ST (most negative pct) ─────
    top_bull = sorted(bullish, key=lambda x: x[4], reverse=True)[:5]
    top_bear = sorted(bearish, key=lambda x: x[4])[:5]          # most negative first

    return top_bull, top_bear, skipped


# ── display ───────────────────────────────────────────────────────────────────
def print_results(bullish, bearish, skipped, now, cb):
    sep = "=" * 72
    print(f"\n{sep}")
    print(f"  ST({ST_PERIOD},{ST_FACTOR:.0f}) Breach Scanner  |  "
          f"{now.strftime('%Y-%m-%d %H:%M:%S')}  |  Candle: {cb.strftime('%H:%M')}")
    print(f"  Scanned: {len(FNO_STOCKS)} F&O stocks  |  "
          f"🟢 Top-5 Breakout  |  🔴 Top-5 Breakdown  |  "
          f"Skipped: {len(skipped)}")
    print(sep)

    # ── Top-5 Breakout ────────────────────────────────────────────────────────
    print(f"\n  🟢  TOP-5 BREAKOUT  (ST flipped SELL → BUY, ranked by % above ST)")
    print(f"  {'#':<4} {'Symbol':<18} {'LTP':>10} {'ST Value':>12} {'% Above ST':>12}")
    print(f"  {'-'*58}")
    if bullish:
        for rank, (sym, ltp, st, _, pct) in enumerate(bullish, 1):
            print(f"  {rank:<4} {sym:<18} {ltp:>10.2f} {st:>12.2f} {pct:>+11.2f}%")
    else:
        print("  No breakout signals in this scan.")

    # ── Top-5 Breakdown ───────────────────────────────────────────────────────
    print(f"\n  🔴  TOP-5 BREAKDOWN  (ST flipped BUY → SELL, ranked by % below ST)")
    print(f"  {'#':<4} {'Symbol':<18} {'LTP':>10} {'ST Value':>12} {'% Below ST':>12}")
    print(f"  {'-'*58}")
    if bearish:
        for rank, (sym, ltp, st, _, pct) in enumerate(bearish, 1):
            print(f"  {rank:<4} {sym:<18} {ltp:>10.2f} {st:>12.2f} {abs(pct):>+11.2f}%")
    else:
        print("  No breakdown signals in this scan.")

    if skipped:
        print(f"\n  ⚠  Skipped (no data): {', '.join(skipped)}")

    print(f"\n{sep}\n")


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    print("Connecting to Groww API...")
    token = GrowwAPI.get_access_token(api_key=API_KEY, secret=API_SECRET)
    groww = GrowwAPI(token)
    print(f"Connected.  ST({ST_PERIOD},{ST_FACTOR:.0f}) 5m Scanner  |  "
          f"{len(FNO_STOCKS)} symbols  |  Refresh: {REFRESH_SEC}s  |  "
          f"Breach window: last {BREACH_BARS} bars")
    print("Press Ctrl+C to stop.\n")

    last_cb      = None
    last_bullish = []
    last_bearish = []
    last_skipped = []

    try:
        while True:
            now = datetime.now(IST)
            mo  = now.replace(hour=MARKET_OPEN_H, minute=MARKET_OPEN_M, second=0, microsecond=0)
            mc  = now.replace(hour=MARKET_CLOSE_H, minute=MARKET_CLOSE_M, second=0, microsecond=0)

            if now < mo:
                wait = (mo - now).total_seconds()
                print(f"[{now.strftime('%H:%M:%S')}] Market opens in {wait/60:.1f} min...")
                time.sleep(min(wait, 30))
                continue

            if now > mc:
                print(f"[{now.strftime('%H:%M:%S')}] Market closed.")
                time.sleep(60)
                continue

            cb = candle_boundary(now)

            if last_cb is None or cb != last_cb:
                # New candle boundary — run full scan
                last_cb = cb
                print(f"[{now.strftime('%H:%M:%S')}] New candle boundary {cb.strftime('%H:%M')} — "
                      f"scanning {len(FNO_STOCKS)} symbols...")
                last_bullish, last_bearish, last_skipped = run_scan(groww, now)
                print_results(last_bullish, last_bearish, last_skipped, now, cb)
            else:
                # Same candle — just reprint cached results with updated timestamp
                print(f"[{now.strftime('%H:%M:%S')}] "
                      f"🟢 {len(last_bullish)} bullish  |  🔴 {len(last_bearish)} bearish  "
                      f"(candle {cb.strftime('%H:%M')}, next scan at "
                      f"{(cb + timedelta(minutes=INTERVAL_MIN)).strftime('%H:%M')})")

            time.sleep(REFRESH_SEC)

    except KeyboardInterrupt:
        print("\nScanner stopped.")
        sys.exit(0)


if __name__ == "__main__":
    main()
