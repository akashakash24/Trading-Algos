"""
Nifty Options Auto-Trader  —  Dual-Timeframe Scalping
ENTRY  (3m candle):
  - Wait until 9:30 AM (after opening 15m candle closes)
  - Fetch opening 15m candle (9:15-9:30) high and low (ORB levels) from NIFTY spot
  - BUY ATM CE  - ORB HIGH breached AND 3m close > VWAP AND 3m ST(7,3) flips BUY AND ScalpLine < 0
  - BUY ATM PE  - ORB LOW  breached AND 3m close < VWAP AND 3m ST(7,3) flips SELL AND ScalpLine > 0
  - 1 position at a time; first trade needs ORB breach, subsequent trades VWAP+ST only

EXIT  (1m candle — faster reaction):
  CE position - 1m ST(7,2) turns SELL  OR  Trailing SL hit  OR  ScalpLine > 0
  PE position - 1m ST(7,2) turns BUY   OR  Trailing SL hit  OR  ScalpLine < 0

All candles: NIFTY spot (SEGMENT_CASH)
Supertrend: Pine Script exact formula  ta.supertrend(factor, atrPeriod)
Lot   : 65 (Nifty)
Product: MIS (intraday)
"""

import time
import sys
from datetime import datetime, timedelta
import pytz
from growwapi import GrowwAPI
import warnings
import pandas as pd

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ── credentials ───────────────────────────────────────────────────────────────
API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjUwNTI2MDgsImlhdCI6MTc3NjY1MjYwOCwibmJmIjoxNzc2NjUyNjA4LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCIwODY2MmQyNS0yNjE5LTQ0MWEtYTRkZC03MThlZThmYjQyZjNcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjVmNjdiZjIzLTVhMzMtNGZhMC1hMGM5LTVmZDE1MDU1NTFlMlwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMjIuMTcxLjIwLjU4LDE3Mi43MC4yMTguNzAsMzUuMjQxLjIzLjEyM1wiLFwidHdvRmFFeHBpcnlUc1wiOjI1NjUwNTI2MDgwMDYsXCJ2ZW5kb3JOYW1lXCI6XCJncm93d0FwaVwifSIsImlzcyI6ImFwZXgtYXV0aC1wcm9kLWFwcCJ9.BE782tt7GPv7bBDVGg6Cx1X7gmKgNtw5-3ji8S0F4bIUkPdzKNLn1k_RGDQOnWelkp8a0HRgnBHAp31vXELeIg"
API_SECRET = "omW5YywxI9zj^$S0%HN3-%e8nta$KjQQ"


# ── config ────────────────────────────────────────────────────────────────────
IDX_SYMBOL    = "NIFTY"
EXCHANGE      = "NSE"
EXPIRY_DATE   = "2026-04-21"
LOT_SIZE      = 65
CAPITAL       = 7_500          # fixed capital per trade for position sizing (Rs)

# No new entries after this time (configurable)
NO_NEW_TRADE_H = 14             # hour   (24h, IST)
NO_NEW_TRADE_M = 30             # minute

# Trailing Stop-Loss on option LTP
#   TRAIL_ACTIVATE : option must gain this many points from entry before TSL activates
#   TRAIL_STEP     : TSL moves up every this many points of further gain
#   TRAIL_BUFFER   : TSL is set (trigger - TRAIL_BUFFER) points below the trigger
#   Example: entry=175, activate at 175+12=187 -> TSL=185; next trigger 197 -> TSL=195
TRAIL_ACTIVATE  = 12    # points gain to activate trailing SL
TRAIL_STEP      = 10    # points of further gain to move TSL up
TRAIL_BUFFER    = 2     # TSL = trigger_price - TRAIL_BUFFER

ATM_STEP        = 50
POLL_SEC        = 3             # poll every 3s for faster 1m exit detection

# ── Candle intervals ──────────────────────────────────────────────────────────
INTERVAL_5M   = 5               # VWAP + ORB source
INTERVAL_3M   = 3               # ENTRY Supertrend timeframe
INTERVAL_1M   = 1               # EXIT  Supertrend timeframe

# ── Entry Supertrend (3m candles) ─────────────────────────────────────────────
#   Used for: entry direction, re-entry unblock
ST_ENTRY_FACTOR = 3
ST_ENTRY_PERIOD = 7

# ── Exit Supertrend (1m candles) ──────────────────────────────────────────────
#   Used for: exit trigger (faster than 3m)
ST_EXIT_FACTOR  = 2
ST_EXIT_PERIOD  = 7

# Entry mode:
#   WAIT = 0  ->  enter immediately when ORB+VWAP+ST_ENTRY conditions are met
#   WAIT = 1  ->  wait for the next ST_ENTRY flip to the correct direction (recommended)
WAIT          = 1

# VWAP filter
USE_VWAP      = True

# ORB filter
USE_ORB       = True

# ScalpLine (SuperLine) filter mode:
#   "ENTRY_ONLY" ->  ScalpLine used only for entry filtering
#   "EXIT_ONLY"  ->  ScalpLine used only for exit filtering
#   "BOTH"       ->  ScalpLine used for both entry and exit
#   "OFF"        ->  ScalpLine check skipped entirely
SUPERLINE_MODE         = "BOTH"
SUPERLINE_PERIOD       = 50     # mainperiod  (double-SMA base)
SUPERLINE_SIGNAL       = 2      # signalperiod (fast SMA)
SUPERLINE_PCT          = 1.0    # percent band width (%)
SUPERLINE_INTERVAL     = 3      # ScalpLine uses 3m candles (same as entry)
SUPERLINE_LOOKBACK_DAYS = 3     # days of history for ScalpLine + ST warmup

# VWAP volume fallback: futures candles used when spot has no volume
FUT_SYMBOL  = "NIFTY26APR24FUT"
FUT_SEGMENT = GrowwAPI.SEGMENT_FNO

IST = pytz.timezone("Asia/Calcutta")
MARKET_OPEN_H,  MARKET_OPEN_M  = 9, 15
TRADE_START_H,  TRADE_START_M  = 9, 30
MARKET_CLOSE_H, MARKET_CLOSE_M = 15, 25


# ── time helpers ──────────────────────────────────────────────────────────────
def market_open_today(now):
    return now.replace(hour=MARKET_OPEN_H, minute=MARKET_OPEN_M, second=0, microsecond=0)

def trade_start_today(now):
    return now.replace(hour=TRADE_START_H, minute=TRADE_START_M, second=0, microsecond=0)

def candle_boundary(now, interval_min):
    mo = market_open_today(now)
    if now < mo:
        return mo
    elapsed = (now - mo).total_seconds()
    done = int(elapsed // (interval_min * 60))
    return mo + timedelta(minutes=done * interval_min)

def fmt_ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S")

def log(msg):
    now = datetime.now(IST)
    print(f"[{now.strftime('%H:%M:%S')}] {msg}")


# ── indicators ────────────────────────────────────────────────────────────────
def has_volume(candles):
    for c in candles:
        try:
            if len(c) > 5 and c[5] is not None and float(c[5]) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def calculate_vwap(candles):
    """VWAP = sum(TP*Vol)/sum(Vol). Falls back to equal-weighted TP when no volume."""
    tp_vol = vol = tp_sum = count = 0.0
    for c in candles:
        try:
            tp = (float(c[2]) + float(c[3]) + float(c[4])) / 3.0
            tp_sum += tp
            count  += 1
            v = c[5] if len(c) > 5 else None
            if v is not None:
                v = float(v)
                if v > 0:
                    tp_vol += tp * v
                    vol    += v
        except (TypeError, ValueError, IndexError):
            continue
    if vol > 0:
        return tp_vol / vol
    elif count > 0:
        return tp_sum / count
    return 0.0


def supertrend1(candles, atr_period=10, multiplier=3.0):
    """
    Pine Script ta.supertrend() exact port.
    trend =  1  ->  UP / BUY
    trend = -1  ->  DOWN / SELL
    Returns DataFrame: supertrend, trend, Buy, Sell
    """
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

    supertrend_vals = [lower_band[i] if trend[i] == 1 else upper_band[i] for i in range(n)]
    buy_signal  = [(trend[i] == 1  and trend[i-1] == -1) if i > 0 else False for i in range(n)]
    sell_signal = [(trend[i] == -1 and trend[i-1] == 1)  if i > 0 else False for i in range(n)]

    return pd.DataFrame({
        "supertrend": supertrend_vals,
        "trend":      trend,
        "Buy":        buy_signal,
        "Sell":       sell_signal,
    })[["supertrend", "trend", "Buy", "Sell"]]


def calculate_scalp_line(candles, main_period=100, signal_period=7, percent=1.0):
    """
    ScalpLine: signalline - ssMA
    < 0 -> bearish bias (favour CE entry / PE exit)
    > 0 -> bullish bias (favour PE entry / CE exit)
    """
    import math
    try:
        closes = [float(c[4]) for c in candles]
    except (IndexError, TypeError, ValueError):
        return None
    n = len(closes)
    p1 = math.ceil(main_period / 2)
    p2 = math.floor(main_period / 2) + 1
    min_bars = p1 + p2 - 1
    if n < max(min_bars, signal_period):
        return None
    sma1_series = []
    for i in range(p1 - 1, n):
        sma1_series.append(sum(closes[i - p1 + 1 : i + 1]) / p1)
    if len(sma1_series) < p2:
        return None
    ma = sum(sma1_series[-p2:]) / p2
    last_close = closes[-1]
    band = ma * percent / 100.0
    ss_ma = ma if (ma > last_close + band or ma < last_close - band) else last_close
    signal_line = sum(closes[-signal_period:]) / signal_period
    return signal_line - ss_ma


def atm_strike(price):
    return int(round(price / ATM_STEP) * ATM_STEP)


# ── data fetchers ─────────────────────────────────────────────────────────────
def get_index_ltp(groww):
    try:
        q = groww.get_quote(exchange=GrowwAPI.EXCHANGE_NSE,
                            segment=GrowwAPI.SEGMENT_CASH,
                            trading_symbol=IDX_SYMBOL)
        return float(q["last_price"])
    except Exception:
        return None


def get_spot_candles(groww, interval_min, now):
    mo = market_open_today(now)
    try:
        r = groww.get_historical_candle_data(
            trading_symbol=IDX_SYMBOL,
            exchange=EXCHANGE,
            segment=GrowwAPI.SEGMENT_CASH,
            start_time=fmt_ts(mo),
            end_time=fmt_ts(now),
            interval_in_minutes=interval_min,
        )
        return r.get("candles", []) if isinstance(r, dict) else (r or [])
    except Exception as e:
        log(f"Spot candle error ({interval_min}m): {e}")
        return []


def get_futures_candles(groww, interval_min, now):
    mo = market_open_today(now)
    try:
        r = groww.get_historical_candle_data(
            trading_symbol=FUT_SYMBOL,
            exchange=EXCHANGE,
            segment=FUT_SEGMENT,
            start_time=fmt_ts(mo),
            end_time=fmt_ts(now),
            interval_in_minutes=interval_min,
        )
        return r.get("candles", []) if isinstance(r, dict) else (r or [])
    except Exception as e:
        log(f"Futures candle error ({interval_min}m): {e}")
        return []


def get_scalp_candles(groww, interval_min, now, lookback_days=3):
    """Multi-day candles for ST/ScalpLine warmup."""
    start = now - timedelta(days=lookback_days)
    try:
        r = groww.get_historical_candle_data(
            trading_symbol=IDX_SYMBOL,
            exchange=EXCHANGE,
            segment=GrowwAPI.SEGMENT_CASH,
            start_time=fmt_ts(start),
            end_time=fmt_ts(now),
            interval_in_minutes=interval_min,
        )
        return r.get("candles", []) if isinstance(r, dict) else (r or [])
    except Exception as e:
        log(f"Scalp candle error ({interval_min}m, {lookback_days}d): {e}")
        return []


def get_orb_candle(groww, now):
    orb_end = trade_start_today(now)
    if now < orb_end:
        return None, None
    mo = market_open_today(now)
    try:
        r = groww.get_historical_candle_data(
            trading_symbol=IDX_SYMBOL,
            exchange=EXCHANGE,
            segment=GrowwAPI.SEGMENT_CASH,
            start_time=fmt_ts(mo),
            end_time=fmt_ts(orb_end),
            interval_in_minutes=15,
        )
        candles = r.get("candles", []) if isinstance(r, dict) else (r or [])
        if candles:
            c = candles[0]
            return float(c[2]), float(c[3])
    except Exception as e:
        log(f"ORB fetch error: {e}")
    return None, None


# ── option symbol helpers ─────────────────────────────────────────────────────
def _compact_symbol(strike, option_type):
    dt = datetime.strptime(EXPIRY_DATE, "%Y-%m-%d")
    yy = dt.strftime("%y")
    m  = str(dt.month)
    dd = dt.strftime("%d")
    return f"NIFTY{yy}{m}{dd}{strike}{option_type}"


def get_option_symbol(groww, strike, option_type):
    try:
        chain = groww.get_option_chain(
            exchange=EXCHANGE,
            underlying=IDX_SYMBOL,
            expiry_date=EXPIRY_DATE,
        )
        strikes_dict = chain.get("strikes", {})
        strike_key   = str(int(strike))
        if strike_key in strikes_dict:
            side = strikes_dict[strike_key].get(option_type.upper(), {})
            sym  = side.get("trading_symbol")
            if sym:
                log(f"Option chain symbol: {sym}")
                return sym
    except Exception as e:
        log(f"Option chain error: {e}")
    sym = _compact_symbol(strike, option_type)
    log(f"Using constructed symbol: {sym}")
    return sym


def get_option_ltp(groww, trading_symbol):
    try:
        q = groww.get_quote(
            exchange=EXCHANGE,
            segment=GrowwAPI.SEGMENT_FNO,
            trading_symbol=trading_symbol,
        )
        return float(q["last_price"])
    except Exception as e:
        log(f"Option LTP error ({trading_symbol}): {e}")
        return None


def calc_lots(option_ltp, capital=None):
    if capital is None:
        capital = CAPITAL
    try:
        if option_ltp is None or option_ltp <= 0:
            log(f"Position sizing: invalid LTP {option_ltp} -> fallback 1 lot")
            return 1
        lots = int(capital // (option_ltp * LOT_SIZE))
        lots = max(1, lots)
        log(f"Position sizing: Rs{capital:.0f} / ({option_ltp:.2f} x {LOT_SIZE}) "
            f"= {lots} lot(s)  [{lots * LOT_SIZE} qty]")
        return lots
    except Exception as e:
        log(f"Position sizing error: {e} -> fallback 1 lot")
        return 1


def place_market_order(groww, trading_symbol, transaction_type, quantity=None):
    if quantity is None:
        quantity = LOT_SIZE
    try:
        resp = groww.place_order(
            validity=GrowwAPI.VALIDITY_DAY,
            exchange=EXCHANGE,
            order_type=GrowwAPI.ORDER_TYPE_MARKET,
            product=GrowwAPI.PRODUCT_MIS,
            quantity=quantity,
            segment=GrowwAPI.SEGMENT_FNO,
            trading_symbol=trading_symbol,
            transaction_type=transaction_type,
        )
        log(f"Order placed: {transaction_type} {trading_symbol} qty={quantity} | {resp}")
        return resp
    except Exception as e:
        log(f"Order error: {e}")
        return None


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    log("Connecting to Groww API...")
    token = GrowwAPI.get_access_token(api_key=API_KEY, secret=API_SECRET)
    groww = GrowwAPI(token)
    log("Connected. Nifty Dual-TF Scalper running. Press Ctrl+C to stop.")
    log(f"Expiry: {EXPIRY_DATE}  |  Lot: {LOT_SIZE}  |  ATM step: {ATM_STEP}")
    log(f"ENTRY ST: {INTERVAL_3M}m ta.supertrend(factor={ST_ENTRY_FACTOR}, period={ST_ENTRY_PERIOD})")
    log(f"EXIT  ST: {INTERVAL_1M}m ta.supertrend(factor={ST_EXIT_FACTOR},  period={ST_EXIT_PERIOD})")
    log(f"ScalpLine: {SUPERLINE_INTERVAL}m  mode={SUPERLINE_MODE}")
    log(f"WAIT={WAIT}  USE_VWAP={USE_VWAP}  USE_ORB={USE_ORB}")
    log("All candles: NIFTY spot (NSE CASH)")
    print("-" * 90)

    # ── state ─────────────────────────────────────────────────────────────────
    position              = None
    pos_symbol            = None
    pos_entry_ltp         = None
    pos_option_entry_ltp  = None
    pos_qty               = None
    trail_sl              = None
    trail_next_trigger    = None
    reentry_blocked_ce    = False
    reentry_blocked_pe    = False

    # candle buffers
    candles_5m            = []         # today's 5m (VWAP)
    candles_3m            = []         # today's 3m (entry reference)
    candles_1m            = []         # today's 1m (exit reference)
    candles_scalp_3m      = []         # multi-day 3m (entry ST + ScalpLine warmup)
    candles_scalp_1m      = []         # multi-day 1m (exit ST warmup)
    vwap_candles_5m       = []

    last_5m_cb            = None
    last_3m_cb            = None
    last_1m_cb            = None

    # ST direction memory
    prev_entry_dir        = None       # previous 3m ST direction (for flip detection)
    prev_exit_dir         = None       # previous 1m ST direction (for flip detection)

    hist_fetched          = False
    orb_high              = None
    orb_low               = None
    orb_breached          = False
    first_trade_done      = False
    current_trade_date    = None
    current_capital       = CAPITAL

    try:
        while True:
            now = datetime.now(IST)
            mo  = market_open_today(now)
            ts  = trade_start_today(now)

            # ── daily reset ───────────────────────────────────────────────────
            today = now.date()
            if current_trade_date != today:
                if current_trade_date is not None:
                    log(f"New trading day ({today}). Resetting state.")
                current_trade_date = today
                candles_5m         = []
                candles_3m         = []
                candles_1m         = []
                candles_scalp_3m   = []
                candles_scalp_1m   = []
                vwap_candles_5m    = []
                last_5m_cb         = None
                last_3m_cb         = None
                last_1m_cb         = None
                hist_fetched       = False
                orb_high           = None
                orb_low            = None
                orb_breached       = False
                first_trade_done   = False
                prev_entry_dir     = None
                prev_exit_dir      = None
                pos_qty            = None
                current_capital    = CAPITAL
                log(f"Capital reset to Rs{CAPITAL:,.0f} for new trading day.")

            # ── wait for market open ──────────────────────────────────────────
            if now < mo:
                wait = (mo - now).total_seconds()
                log(f"Market opens in {wait/60:.1f} min...")
                time.sleep(min(wait, 30))
                continue

            # ── pre-9:30 warmup fetch ─────────────────────────────────────────
            if now < ts:
                wait = (ts - now).total_seconds()
                if not hist_fetched and now >= mo:
                    log("Pre-fetching candles for ST warmup (before 9:30)...")
                    candles_scalp_3m = get_scalp_candles(groww, INTERVAL_3M, now,
                                                          SUPERLINE_LOOKBACK_DAYS)
                    candles_scalp_1m = get_scalp_candles(groww, INTERVAL_1M, now,
                                                          SUPERLINE_LOOKBACK_DAYS)
                    hist_fetched = True
                    log(f"Warmup: {len(candles_scalp_3m)} x 3m bars, "
                        f"{len(candles_scalp_1m)} x 1m bars loaded.")
                log(f"Waiting for 9:30 ORB close... ({wait:.0f}s)")
                time.sleep(min(wait, 10))
                continue

            # ── fetch ORB once per day ────────────────────────────────────────
            if orb_high is None:
                orb_high, orb_low = get_orb_candle(groww, now)
                if orb_high is None:
                    log("ORB not available yet, retrying...")
                    time.sleep(5)
                    continue
                log(f"ORB [SPOT]: HIGH={orb_high:.2f}  LOW={orb_low:.2f}")

            # ── refresh 5m candles (VWAP) ─────────────────────────────────────
            cb5 = candle_boundary(now, INTERVAL_5M)
            if last_5m_cb is None or cb5 != last_5m_cb:
                candles_5m = get_spot_candles(groww, INTERVAL_5M, now)
                last_5m_cb = cb5
                if has_volume(candles_5m):
                    vwap_candles_5m = candles_5m
                else:
                    fut = get_futures_candles(groww, INTERVAL_5M, now)
                    vwap_candles_5m = fut if has_volume(fut) else candles_5m

            # ── refresh 3m candles (entry ST + ScalpLine) ─────────────────────
            cb3 = candle_boundary(now, INTERVAL_3M)
            if last_3m_cb is None or cb3 != last_3m_cb:
                candles_3m       = get_spot_candles(groww, INTERVAL_3M, now)
                candles_scalp_3m = get_scalp_candles(groww, INTERVAL_3M, now,
                                                      SUPERLINE_LOOKBACK_DAYS)
                last_3m_cb = cb3

            # ── refresh 1m candles (exit ST) ──────────────────────────────────
            cb1 = candle_boundary(now, INTERVAL_1M)
            if last_1m_cb is None or cb1 != last_1m_cb:
                candles_1m       = get_spot_candles(groww, INTERVAL_1M, now)
                candles_scalp_1m = get_scalp_candles(groww, INTERVAL_1M, now,
                                                      SUPERLINE_LOOKBACK_DAYS)
                last_1m_cb = cb1

            # ── live LTP ──────────────────────────────────────────────────────
            ltp = get_index_ltp(groww)
            if ltp is None:
                time.sleep(POLL_SEC)
                continue

            atm  = atm_strike(ltp)
            vwap = calculate_vwap(vwap_candles_5m)

            # ── Entry ST (3m) ─────────────────────────────────────────────────
            entry_df = supertrend1(candles_scalp_3m,
                                   atr_period=ST_ENTRY_PERIOD,
                                   multiplier=ST_ENTRY_FACTOR)
            if entry_df is not None:
                entry_val = entry_df["supertrend"].iloc[-1]
                entry_d   = entry_df["trend"].iloc[-1]
                entry_dir = "BUY" if entry_d == 1 else "SELL"
            else:
                entry_val, entry_d, entry_dir = None, None, None

            # ── Exit ST (1m) ──────────────────────────────────────────────────
            exit_df = supertrend1(candles_scalp_1m,
                                  atr_period=ST_EXIT_PERIOD,
                                  multiplier=ST_EXIT_FACTOR)
            if exit_df is not None:
                exit_val = exit_df["supertrend"].iloc[-1]
                exit_d   = exit_df["trend"].iloc[-1]
                exit_dir = "BUY" if exit_d == 1 else "SELL"
            else:
                exit_val, exit_d, exit_dir = None, None, None

            # ── ORB breach (sticky) ───────────────────────────────────────────
            if ltp > orb_high or ltp < orb_low:
                orb_breached = True

            # ── ScalpLine (3m candles) ────────────────────────────────────────
            scalp_line = (calculate_scalp_line(candles_scalp_3m, SUPERLINE_PERIOD,
                                               SUPERLINE_SIGNAL, SUPERLINE_PCT)
                          if SUPERLINE_MODE != "OFF" else None)

            # ── display ───────────────────────────────────────────────────────
            src      = "[SPOT]"
            vwap_str = f"{vwap:.2f}{src}" if vwap > 0 else f"N/A{src}"
            ent_str  = (f"{entry_val:.2f}({entry_dir}){src}" if entry_val is not None
                        else f"warming{src}")
            ext_str  = (f"{exit_val:.2f}({exit_dir}){src}" if exit_val is not None
                        else f"warming{src}")
            sl_str   = (f"SL:{scalp_line:+.4f}({SUPERLINE_MODE})" if scalp_line is not None
                        else (f"SL:warming({SUPERLINE_MODE})" if SUPERLINE_MODE != "OFF"
                              else "SL:OFF"))
            pos_str  = f"{position}@{pos_symbol}" if position else "FLAT"
            orb_str  = (f"ORB H:{orb_high:.0f}/L:{orb_low:.0f}"
                        f"[{'BREACHED' if orb_breached else '-'}]"
                        if orb_high is not None else "ORB:-")

            print(f"[{now.strftime('%H:%M:%S')}] LTP:{ltp:.2f} ATM:{atm} "
                  f"VWAP:{vwap_str} "
                  f"ENT3m:{ent_str} EXT1m:{ext_str} "
                  f"{sl_str} {orb_str} POS:{pos_str}")

            # ── EXIT logic ────────────────────────────────────────────────────
            if position is not None:
                exit_reason = None

                # Trailing SL (checked every poll tick)
                cur_opt_ltp = get_option_ltp(groww, pos_symbol)
                if cur_opt_ltp is not None and pos_option_entry_ltp is not None:
                    if trail_sl is None:
                        if cur_opt_ltp >= pos_option_entry_ltp + TRAIL_ACTIVATE:
                            trail_sl           = pos_option_entry_ltp + TRAIL_ACTIVATE - TRAIL_BUFFER
                            trail_next_trigger = pos_option_entry_ltp + TRAIL_ACTIVATE + TRAIL_STEP
                            log(f"TSL ACTIVATED | opt:{cur_opt_ltp:.2f} "
                                f"entry:{pos_option_entry_ltp:.2f} "
                                f"TSL={trail_sl:.2f} next={trail_next_trigger:.2f}")
                    else:
                        while cur_opt_ltp >= trail_next_trigger:
                            trail_sl           += TRAIL_STEP
                            trail_next_trigger += TRAIL_STEP
                            log(f"TSL RAISED | opt:{cur_opt_ltp:.2f} "
                                f"TSL->{trail_sl:.2f} next={trail_next_trigger:.2f}")
                        if cur_opt_ltp <= trail_sl:
                            exit_reason = f"TSL hit ({cur_opt_ltp:.2f} <= {trail_sl:.2f})"

                # 1m ST flip exit
                if exit_reason is None:
                    if position == "CE":
                        if exit_dir == "SELL" and prev_exit_dir == "BUY":
                            exit_reason = f"1m ST flipped SELL"
                        elif SUPERLINE_MODE in ("EXIT_ONLY", "BOTH") and scalp_line is not None and scalp_line > 0:
                            exit_reason = f"ScalpLine > 0 ({scalp_line:+.4f})"
                    elif position == "PE":
                        if exit_dir == "BUY" and prev_exit_dir == "SELL":
                            exit_reason = f"1m ST flipped BUY"
                        elif SUPERLINE_MODE in ("EXIT_ONLY", "BOTH") and scalp_line is not None and scalp_line < 0:
                            exit_reason = f"ScalpLine < 0 ({scalp_line:+.4f})"

                if exit_reason:
                    exit_opt_ltp = get_option_ltp(groww, pos_symbol)
                    if exit_opt_ltp is not None and pos_option_entry_ltp is not None:
                        pnl = (exit_opt_ltp - pos_option_entry_ltp) * pos_qty
                        if pnl >= 0:
                            current_capital = CAPITAL
                            log(f"EXIT {position} | {exit_reason} | "
                                f"Entry:{pos_option_entry_ltp:.2f} Exit:{exit_opt_ltp:.2f} | "
                                f"P&L: Rs{pnl:+,.2f} PROFIT -> Capital reset to Rs{current_capital:,.0f}")
                        else:
                            current_capital = max(0, current_capital + pnl)
                            log(f"EXIT {position} | {exit_reason} | "
                                f"Entry:{pos_option_entry_ltp:.2f} Exit:{exit_opt_ltp:.2f} | "
                                f"P&L: Rs{pnl:+,.2f} LOSS -> Capital Rs{current_capital:,.0f}")
                            print(f"  WARNING CAPITAL: Rs{current_capital:,.0f} "
                                  f"(reduced by Rs{abs(pnl):,.2f})")
                    else:
                        log(f"EXIT {position} | {exit_reason} | P&L: N/A")

                    place_market_order(groww, pos_symbol, GrowwAPI.TRANSACTION_TYPE_SELL,
                                       quantity=pos_qty)

                    # Block re-entry until fresh 3m ST flip
                    if position == "CE":
                        reentry_blocked_ce = True
                        log("Re-entry CE BLOCKED — waiting for fresh 3m ST BUY flip")
                    elif position == "PE":
                        reentry_blocked_pe = True
                        log("Re-entry PE BLOCKED — waiting for fresh 3m ST SELL flip")

                    position             = None
                    pos_symbol           = None
                    pos_entry_ltp        = None
                    pos_option_entry_ltp = None
                    pos_qty              = None
                    trail_sl             = None
                    trail_next_trigger   = None
                else:
                    if trail_sl is not None and cur_opt_ltp is not None:
                        print(f"         -> TSL: opt={cur_opt_ltp:.2f} "
                              f"TSL={trail_sl:.2f} next={trail_next_trigger:.2f}")

            # ── ENTRY logic ───────────────────────────────────────────────────
            market_close    = now.replace(hour=MARKET_CLOSE_H, minute=MARKET_CLOSE_M,
                                          second=0, microsecond=0)
            no_new_trade_at = now.replace(hour=NO_NEW_TRADE_H, minute=NO_NEW_TRADE_M,
                                          second=0, microsecond=0)

            # 3m ST flip detection
            entry_flipped_buy  = (entry_dir == "BUY"  and prev_entry_dir == "SELL")
            entry_flipped_sell = (entry_dir == "SELL" and prev_entry_dir == "BUY")

            # Lift re-entry block on fresh 3m ST flip
            if reentry_blocked_ce and entry_flipped_buy:
                reentry_blocked_ce = False
                log("Re-entry CE UNBLOCKED — fresh 3m ST BUY flip")
            if reentry_blocked_pe and entry_flipped_sell:
                reentry_blocked_pe = False
                log("Re-entry PE UNBLOCKED — fresh 3m ST SELL flip")

            if position is None:
                # Use 3m last close for VWAP check
                _lc3 = float(candles_3m[-1][4]) if len(candles_3m) >= 2 else None
                _lc_str = f"{_lc3:.2f}" if _lc3 is not None else "N/A"
                _vwap_ce = (not USE_VWAP or (_lc3 and _lc3 > vwap))
                _vwap_pe = (not USE_VWAP or (_lc3 and _lc3 < vwap))
                _side = ("CE" if (_lc3 and _vwap_ce and entry_dir == "BUY")
                         else "PE" if (_lc3 and _vwap_pe and entry_dir == "SELL")
                         else "none")
                _nt_ok = now < no_new_trade_at
                print(f"         -> entry: 3m_close={_lc_str} VWAP={vwap:.2f} "
                      f"ENT={entry_dir or 'warm'} EXT={exit_dir or 'warm'} "
                      f"SL={scalp_line:+.3f}" if scalp_line is not None
                      else f"         -> entry: 3m_close={_lc_str} VWAP={vwap:.2f} "
                           f"ENT={entry_dir or 'warm'} EXT={exit_dir or 'warm'} SL=warm",
                      end="")
                print(f" signal={_side} nt={'OK' if _nt_ok else 'BLOCKED'} "
                      f"cap=Rs{current_capital:,.0f}")

            if (position is None and now < market_close and now < no_new_trade_at
                    and len(candles_3m) >= 2 and entry_dir is not None):

                last_close_3m = float(candles_3m[-1][4])

                # WAIT=1: require fresh 3m ST flip; WAIT=0: just check direction
                ce_entry_ok = entry_flipped_buy  if WAIT else entry_dir == "BUY"
                pe_entry_ok = entry_flipped_sell if WAIT else entry_dir == "SELL"

                vwap_ce_ok = (last_close_3m > vwap) if USE_VWAP else True
                vwap_pe_ok = (last_close_3m < vwap) if USE_VWAP else True

                # Don't enter if exit ST already opposes direction
                ce_exit_now = (exit_dir == "SELL")
                pe_exit_now = (exit_dir == "BUY")

                # ScalpLine entry filter
                _sl_entry = SUPERLINE_MODE in ("ENTRY_ONLY", "BOTH")
                sl_ce_ok = (not _sl_entry or scalp_line is None or scalp_line < 0)
                sl_pe_ok = (not _sl_entry or scalp_line is None or scalp_line > 0)

                mode_tag = "WAIT=1(flip)" if WAIT else "WAIT=0(immed)"

                if not first_trade_done:
                    # First trade: requires ORB breach
                    if ((not USE_ORB or orb_breached) and vwap_ce_ok and ce_entry_ok
                            and sl_ce_ok and not ce_exit_now and not reentry_blocked_ce):
                        sym     = get_option_symbol(groww, atm, "CE")
                        opt_ltp = get_option_ltp(groww, sym)
                        lots    = calc_lots(opt_ltp, current_capital)
                        qty     = lots * LOT_SIZE
                        log(f"ENTRY CE (1st) [{mode_tag}] | LTP:{ltp:.2f} ORB_H:{orb_high:.2f} | "
                            f"3m_close:{last_close_3m:.2f} > VWAP:{vwap:.2f} | "
                            f"ENT3m:{entry_dir} EXT1m:{exit_dir or 'warm'} | "
                            f"Lots:{lots} Qty:{qty} | {sym} | Cap:Rs{current_capital:,.0f}")
                        resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                  quantity=qty)
                        if resp:
                            position, pos_symbol, pos_entry_ltp, pos_qty = "CE", sym, ltp, qty
                            pos_option_entry_ltp = opt_ltp
                            first_trade_done = True

                    elif ((not USE_ORB or orb_breached) and vwap_pe_ok and pe_entry_ok
                              and sl_pe_ok and not pe_exit_now and not reentry_blocked_pe):
                        sym     = get_option_symbol(groww, atm, "PE")
                        opt_ltp = get_option_ltp(groww, sym)
                        lots    = calc_lots(opt_ltp, current_capital)
                        qty     = lots * LOT_SIZE
                        log(f"ENTRY PE (1st) [{mode_tag}] | LTP:{ltp:.2f} ORB_L:{orb_low:.2f} | "
                            f"3m_close:{last_close_3m:.2f} < VWAP:{vwap:.2f} | "
                            f"ENT3m:{entry_dir} EXT1m:{exit_dir or 'warm'} | "
                            f"Lots:{lots} Qty:{qty} | {sym} | Cap:Rs{current_capital:,.0f}")
                        resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                  quantity=qty)
                        if resp:
                            position, pos_symbol, pos_entry_ltp, pos_qty = "PE", sym, ltp, qty
                            pos_option_entry_ltp = opt_ltp
                            first_trade_done = True
                else:
                    # Subsequent trades: VWAP + 3m ST only (no ORB required)
                    if (vwap_ce_ok and ce_entry_ok and sl_ce_ok
                            and not ce_exit_now and not reentry_blocked_ce):
                        sym     = get_option_symbol(groww, atm, "CE")
                        opt_ltp = get_option_ltp(groww, sym)
                        lots    = calc_lots(opt_ltp, current_capital)
                        qty     = lots * LOT_SIZE
                        log(f"ENTRY CE [{mode_tag}] | 3m_close:{last_close_3m:.2f} > VWAP:{vwap:.2f} | "
                            f"ENT3m:{entry_dir} EXT1m:{exit_dir or 'warm'} | "
                            f"Lots:{lots} Qty:{qty} | {sym} | Cap:Rs{current_capital:,.0f}")
                        resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                  quantity=qty)
                        if resp:
                            position, pos_symbol, pos_entry_ltp, pos_qty = "CE", sym, ltp, qty
                            pos_option_entry_ltp = opt_ltp

                    elif (vwap_pe_ok and pe_entry_ok and sl_pe_ok
                              and not pe_exit_now and not reentry_blocked_pe):
                        sym     = get_option_symbol(groww, atm, "PE")
                        opt_ltp = get_option_ltp(groww, sym)
                        lots    = calc_lots(opt_ltp, current_capital)
                        qty     = lots * LOT_SIZE
                        log(f"ENTRY PE [{mode_tag}] | 3m_close:{last_close_3m:.2f} < VWAP:{vwap:.2f} | "
                            f"ENT3m:{entry_dir} EXT1m:{exit_dir or 'warm'} | "
                            f"Lots:{lots} Qty:{qty} | {sym} | Cap:Rs{current_capital:,.0f}")
                        resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                  quantity=qty)
                        if resp:
                            position, pos_symbol, pos_entry_ltp, pos_qty = "PE", sym, ltp, qty
                            pos_option_entry_ltp = opt_ltp

            # Update direction memory
            if entry_dir is not None:
                prev_entry_dir = entry_dir
            if exit_dir is not None:
                prev_exit_dir = exit_dir

            time.sleep(POLL_SEC)

    except KeyboardInterrupt:
        log("Stopped by user.")
        if position:
            log(f"WARNING: Open position {position} @ {pos_symbol} — exit manually!")
        sys.exit(0)


if __name__ == "__main__":
    main()
