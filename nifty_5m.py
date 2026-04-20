"""
Nifty live monitor
──────────────────
• Live LTP  : Nifty 50 index (SEGMENT_CASH) – polled every LIVE_POLL_SEC seconds
• ATM strike: derived from live Nifty index price (nearest multiple of 50)
• VWAP      : cumulative day VWAP from Nifty futures 5-min candles
• Supertrend: ST(10, 3) on Nifty futures 5-min candles
  (5-min candle cache is refreshed once per candle boundary)
"""

import time
import sys
from datetime import datetime, timedelta
import pytz
from growwapi import GrowwAPI
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ── credentials ──────────────────────────────────────────────────────────────
API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjM4NTIyNjQsImlhdCI6MTc3NTQ1MjI2NCwibmJmIjoxNzc1NDUyMjY0LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCJjYjQxNzQxMS05NWZjLTQwYzMtOTJjZi02Mzk0MTQzYTg3YTZcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjYxOGYyZWMxLTNlNTItNGE3My1hYTEwLTEzOGVkMzdkYjc0OFwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMDMuMjI5LjE5LjIzLDE3Mi42OC4yMzkuMjE3LDM1LjI0MS4yMy4xMjNcIixcInR3b0ZhRXhwaXJ5VHNcIjoyNTYzODUyMjY0NzQyLFwidmVuZG9yTmFtZVwiOlwiZ3Jvd3dBcGlcIn0iLCJpc3MiOiJhcGV4LWF1dGgtcHJvZC1hcHAifQ.jOW_ab-koz1p9mSXOikz4Z_PEDN_eqfE94q9ipfvdduj9tBPYqFN_1_NxZHrueM_Y0707DLIEQqNOL8uzpV4fg"
SECRET = "71Pf3^HM$)s7VVv$Vrz2DOwf7gPmFLT-"

# ── config ────────────────────────────────────────────────────────────────────
FUT_SYMBOL   = "NIFTY26APRFUT"   # futures → VWAP + Supertrend (has volume)
IDX_SYMBOL   = "NIFTY"           # index   → live LTP + ATM
EXCHANGE     = "NSE"
INTERVAL_MIN = 5
LIVE_POLL_SEC = 5                 # how often to refresh live LTP

IST = pytz.timezone("Asia/Calcutta")
MARKET_OPEN_H, MARKET_OPEN_M = 9, 15


# ── time helpers ──────────────────────────────────────────────────────────────
def market_open_today(now: datetime) -> datetime:
    return now.replace(hour=MARKET_OPEN_H, minute=MARKET_OPEN_M,
                       second=0, microsecond=0)


def current_candle_boundary(now: datetime) -> datetime:
    """Start time of the currently-open 5-min candle."""
    mo = market_open_today(now)
    if now < mo:
        return mo
    elapsed = (now - mo).total_seconds()
    done = int(elapsed // (INTERVAL_MIN * 60))
    return mo + timedelta(minutes=done * INTERVAL_MIN)


def fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


# ── indicator helpers ─────────────────────────────────────────────────────────
def calculate_vwap(candles: list) -> float:
    """VWAP from 5-min candles [ts, open, high, low, close, volume]."""
    tp_vol = vol = 0.0
    for c in candles:
        try:
            v = c[5]
            if v is None:
                continue
            v = float(v)
            if v == 0:
                continue
            tp = (float(c[2]) + float(c[3]) + float(c[4])) / 3.0
            tp_vol += tp * v
            vol    += v
        except (TypeError, ValueError, IndexError):
            continue
    return tp_vol / vol if vol > 0 else 0.0


def calculate_supertrend(candles: list, period: int = 10, multiplier: float = 3.0):
    """
    Supertrend(period, multiplier) on 5-min candles.
    Returns (st_value, 'BUY'|'SELL') or (None, None) if not enough data.
    """
    n = len(candles)
    if n < period + 1:
        return None, None

    highs  = [float(c[2]) for c in candles]
    lows   = [float(c[3]) for c in candles]
    closes = [float(c[4]) for c in candles]

    # Wilder ATR
    tr_list = [max(highs[i] - lows[i],
                   abs(highs[i] - closes[i-1]),
                   abs(lows[i]  - closes[i-1])) for i in range(1, n)]
    atr = [0.0] * n
    atr[period] = sum(tr_list[:period]) / period
    for i in range(period + 1, n):
        atr[i] = (atr[i-1] * (period - 1) + tr_list[i-1]) / period

    final_ub = [0.0] * n
    final_lb = [0.0] * n
    st       = [0.0] * n
    direction = [1]  * n

    for i in range(period, n):
        hl2      = (highs[i] + lows[i]) / 2.0
        basic_ub = hl2 + multiplier * atr[i]
        basic_lb = hl2 - multiplier * atr[i]

        if i == period:
            final_ub[i] = basic_ub
            final_lb[i] = basic_lb
            st[i]        = final_ub[i]
            direction[i] = -1
        else:
            final_ub[i] = basic_ub if (basic_ub < final_ub[i-1] or closes[i-1] > final_ub[i-1]) else final_ub[i-1]
            final_lb[i] = basic_lb if (basic_lb > final_lb[i-1] or closes[i-1] < final_lb[i-1]) else final_lb[i-1]

            if st[i-1] == final_ub[i-1]:
                if closes[i] <= final_ub[i]:
                    st[i], direction[i] = final_ub[i], -1
                else:
                    st[i], direction[i] = final_lb[i],  1
            else:
                if closes[i] >= final_lb[i]:
                    st[i], direction[i] = final_lb[i],  1
                else:
                    st[i], direction[i] = final_ub[i], -1

    return st[-1], ("BUY" if direction[-1] == 1 else "SELL")


def atm_strike(price: float, step: int = 50) -> int:
    return int(round(price / step) * step)


# ── data fetchers ─────────────────────────────────────────────────────────────
def get_live_index_ltp(groww: GrowwAPI) -> float | None:
    """Live Nifty 50 index price via get_quote."""
    try:
        q = groww.get_quote(
            exchange=GrowwAPI.EXCHANGE_NSE,
            segment=GrowwAPI.SEGMENT_CASH,
            trading_symbol=IDX_SYMBOL,
        )
        return float(q["last_price"])
    except Exception:
        return None


def get_5m_candles(groww: GrowwAPI, now: datetime) -> list:
    """Fetch all 5-min futures candles from market open to now."""
    mo        = market_open_today(now)
    start_str = fmt_ts(mo)
    end_str   = fmt_ts(now)
    try:
        result = groww.get_historical_candle_data(
            trading_symbol=FUT_SYMBOL,
            exchange=EXCHANGE,
            segment=GrowwAPI.SEGMENT_FNO,
            start_time=start_str,
            end_time=end_str,
            interval_in_minutes=INTERVAL_MIN,
        )
        return result.get("candles", []) if isinstance(result, dict) else (result or [])
    except Exception:
        return []


# ── main loop ─────────────────────────────────────────────────────────────────
def main():
    print("Connecting to Groww API …")
    access_token = GrowwAPI.get_access_token(api_key=API_KEY, secret=SECRET)
    groww = GrowwAPI(access_token)
    print(f"Connected.  Live poll: {LIVE_POLL_SEC}s  |  ST/VWAP on {INTERVAL_MIN}m {FUT_SYMBOL}")
    print("Press Ctrl+C to stop.\n")
    print(f"{'Time':>10}  {'LTP(Nifty)':>11}  {'ATM':>6}  {'VWAP(5m)':>10}  {'ST(10,3) 5m':>20}")
    print("-" * 68)

    candles_cache: list = []
    last_candle_boundary: datetime | None = None

    try:
        while True:
            now = datetime.now(IST)
            mo  = market_open_today(now)

            if now < mo:
                wait = (mo - now).total_seconds()
                print(f"Market opens in {wait/60:.1f} min …")
                time.sleep(min(wait, 60))
                continue

            # ── refresh 5-min candle cache when a new candle boundary is crossed
            cb = current_candle_boundary(now)
            if last_candle_boundary is None or cb != last_candle_boundary:
                candles_cache       = get_5m_candles(groww, now)
                last_candle_boundary = cb

            # ── live index LTP
            ltp = get_live_index_ltp(groww)
            if ltp is None:
                time.sleep(LIVE_POLL_SEC)
                continue

            atm    = atm_strike(ltp)
            vwap   = calculate_vwap(candles_cache)
            st_val, st_dir = calculate_supertrend(candles_cache)

            vwap_str = f"{vwap:.2f}" if vwap > 0 else "N/A"
            st_str   = f"{st_val:.2f} ({st_dir})" if st_val is not None else "warming up…"

            print(
                f"[{now.strftime('%H:%M:%S')}]  "
                f"LTP: {ltp:.2f}  |  "
                f"ATM: {atm}  |  "
                f"VWAP: {vwap_str}  |  "
                f"ST(10,3): {st_str}"
            )

            time.sleep(LIVE_POLL_SEC)

    except KeyboardInterrupt:
        print("\nStopped by user.")
        sys.exit(0)


if __name__ == "__main__":
    main()
