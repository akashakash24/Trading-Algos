"""
Nifty Options Auto-Trader
ENTRY:
  - Wait until 9:30 AM (after opening 15m candle closes)
  - Fetch opening 15m candle (9:15-9:30) high and low (ORB levels) from NIFTY spot
  - BUY ATM CE  - LTP breaks ORB HIGH AND 5m close > VWAP AND 5m ST(10,3) direction < 0 (green)
  - BUY ATM PE  - LTP breaks ORB LOW  AND 5m close < VWAP AND 5m ST(10,3) direction > 0 (red)
  - 1 position at a time; first trade needs ORB breach, subsequent trades VWAP+ST only

EXIT:
  CE position - 3m ST(7,3) turns RED (direction > 0)
  PE position - 3m ST(7,3) turns GREEN (direction < 0)

All candles: NIFTY spot (SEGMENT_CASH)
Supertrend: Pine Script exact formula  ta.supertrend(factor=3, atrPeriod=10)
Expiry: weekly 13 APR 2026
Lot   : 65 (Nifty)
Product: MIS (intraday)
"""

import time
import sys
from datetime import datetime, timedelta
import pytz
from growwapi import GrowwAPI
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ── credentials ───────────────────────────────────────────────────────────────
API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjUwNTI2MDgsImlhdCI6MTc3NjY1MjYwOCwibmJmIjoxNzc2NjUyNjA4LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCIwODY2MmQyNS0yNjE5LTQ0MWEtYTRkZC03MThlZThmYjQyZjNcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjVmNjdiZjIzLTVhMzMtNGZhMC1hMGM5LTVmZDE1MDU1NTFlMlwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMjIuMTcxLjIwLjU4LDE3Mi43MC4yMTguNzAsMzUuMjQxLjIzLjEyM1wiLFwidHdvRmFFeHBpcnlUc1wiOjI1NjUwNTI2MDgwMDYsXCJ2ZW5kb3JOYW1lXCI6XCJncm93d0FwaVwifSIsImlzcyI6ImFwZXgtYXV0aC1wcm9kLWFwcCJ9.BE782tt7GPv7bBDVGg6Cx1X7gmKgNtw5-3ji8S0F4bIUkPdzKNLn1k_RGDQOnWelkp8a0HRgnBHAp31vXELeIg"
API_SECRET = "omW5YywxI9zj^$S0%HN3-%e8nta$KjQQ"


# ── config ────────────────────────────────────────────────────────────────────
IDX_SYMBOL    = "NIFTY"
EXCHANGE      = "NSE"
EXPIRY_DATE   = "2026-04-21"
LOT_SIZE      = 65
CAPITAL       = 10_000          # fixed capital per trade for position sizing (₹)

# No new entries after this time (configurable)
NO_NEW_TRADE_H = 14             # hour   (24h, IST)
NO_NEW_TRADE_M = 30              # minute

# Trailing Stop-Loss on option LTP
#   TRAIL_ACTIVATE  : option must gain this many points from entry before TSL activates
#   TRAIL_STEP      : TSL moves up every this many points of further gain
#   TRAIL_BUFFER    : TSL is set (trigger - TRAIL_BUFFER) points below the trigger
#   Example: entry=175, activate at 175+12=187 → TSL=185; next trigger 197 → TSL=195
TRAIL_ACTIVATE  = 12    # points gain to activate trailing SL
TRAIL_STEP      = 10    # points of further gain to move TSL up
TRAIL_BUFFER    = 2     # TSL = trigger_price - TRAIL_BUFFER

ATM_STEP      = 50
POLL_SEC      = 5
INTERVAL_5M   = 5
INTERVAL_3M   = 2

# Supertrend parameters (Pine Script: ta.supertrend(factor, atrPeriod))
ST5_FACTOR    = 3
ST5_PERIOD    = 7
ST3_FACTOR    = 2
ST3_PERIOD    = 7

# Entry mode:
#   WAIT = 0  →  enter immediately when ORB+VWAP+ST5 conditions are met (default)
#   WAIT = 1  →  wait for the next ST5 flip to the correct direction before entering
WAIT          = 0

# VWAP filter:
#   USE_VWAP = True  →  entry requires last_close > VWAP (CE) / < VWAP (PE)
#   USE_VWAP = False →  VWAP check is skipped entirely
USE_VWAP      = True

# ORB filter:
#   USE_ORB = True  →  first trade requires LTP to have breached ORB high or low (default)
#   USE_ORB = False →  ORB breach check skipped; entries allowed immediately from 9:30
USE_ORB                = True

# ScalpLine (SuperLine) filter mode:
#   "ENTRY_ONLY" →  ScalpLine used only for entry filtering
#                   CE entry requires ScalpLine < 0; PE entry requires ScalpLine > 0
#   "EXIT_ONLY"  →  ScalpLine used only for exit filtering (default)
#                   CE exit triggered when ScalpLine > 0; PE exit when ScalpLine < 0
#   "BOTH"       →  ScalpLine used for both entry and exit
#   "OFF"        →  ScalpLine check skipped entirely
SUPERLINE_MODE         = "BOTH"   # "ENTRY_ONLY" | "EXIT_ONLY" | "BOTH" | "OFF"
SUPERLINE_PERIOD       = 50   # mainperiod  (double-SMA base)
SUPERLINE_SIGNAL       = 2     # signalperiod (fast SMA)
SUPERLINE_PCT          = 1.0   # percent band width (%)
SUPERLINE_INTERVAL     = 5     # candle timeframe for ScalpLine: 5 (5m) or 1 (1m)
SUPERLINE_LOOKBACK_DAYS = 3    # days of history to fetch for ScalpLine warmup
                                # 3 days × 75 bars/day (5m) ≈ 225 bars  |  × 375 bars/day (1m) ≈ 1125 bars
ST_WARMUP_LOOKBACK_DAYS = 3    # days of 5m/3m history to pre-fetch so ST is ready at 9:30

# VWAP volume fallback: futures candles used when spot has no volume
FUT_SYMBOL  = "NIFTY26APR21FUT"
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
    """Return True if at least one candle has volume > 0."""
    for c in candles:
        try:
            if len(c) > 5 and c[5] is not None and float(c[5]) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def calculate_vwap(candles):
    """
    VWAP = sum(TP * Vol) / sum(Vol).
    Falls back to equal-weighted TP average when volume is absent (index candles).
    """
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


def pine_supertrend(candles, factor, atr_period):
    """
    Exact Python port of Pine Script ta.supertrend(factor, atrPeriod).

    Requires atr_period + 1 candles for a valid signal (returns None until warmed up).
    Pine Script direction convention:
      direction < 0  →  UP  (green / BUY)
      direction > 0  →  DOWN (red  / SELL)

    Returns: (supertrend_value, direction_int, label_str)
      label_str: 'BUY' when direction < 0, 'SELL' when direction > 0
    """
    n = len(candles)
    if n < atr_period + 1:
        return None, None, None

    highs  = [float(c[2]) for c in candles]
    lows   = [float(c[3]) for c in candles]
    closes = [float(c[4]) for c in candles]

    # True Range
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i],
                    abs(highs[i] - closes[i-1]),
                    abs(lows[i]  - closes[i-1]))

    # Wilder's RMA (same as Pine ta.atr)
    atr = [0.0] * n
    # seed with simple average of first atr_period TRs
    atr[atr_period] = sum(tr[1:atr_period+1]) / atr_period
    for i in range(atr_period + 1, n):
        atr[i] = (atr[i-1] * (atr_period - 1) + tr[i]) / atr_period

    # Band arrays
    upper_band = [0.0] * n
    lower_band = [0.0] * n
    supertrend = [0.0] * n
    direction  = [0]   * n   # 1 = DOWN/SELL, -1 = UP/BUY

    for i in range(atr_period, n):
        hl2 = (highs[i] + lows[i]) / 2.0
        raw_upper = hl2 + factor * atr[i]
        raw_lower = hl2 - factor * atr[i]

        if i == atr_period:
            # first valid bar — Pine: na(atr[1]) → direction = 1
            upper_band[i] = raw_upper
            lower_band[i] = raw_lower
            direction[i]  = 1
            supertrend[i] = upper_band[i]
        else:
            prev_lb = lower_band[i-1]
            prev_ub = upper_band[i-1]
            prev_close = closes[i-1]

            # Pine band adjustment
            lower_band[i] = (raw_lower if (raw_lower > prev_lb or prev_close < prev_lb)
                             else prev_lb)
            upper_band[i] = (raw_upper if (raw_upper < prev_ub or prev_close > prev_ub)
                             else prev_ub)

            prev_st = supertrend[i-1]
            if prev_st == prev_ub:
                # was in DOWN mode
                direction[i] = -1 if closes[i] > upper_band[i] else 1
            else:
                # was in UP mode
                direction[i] = 1 if closes[i] < lower_band[i] else -1

            supertrend[i] = lower_band[i] if direction[i] == -1 else upper_band[i]

    val = supertrend[-1]
    d   = direction[-1]
    label = "BUY" if d < 0 else "SELL"
    return val, d, label


import pandas as pd

def supertrend1(candles, atr_period=10, multiplier=3.0):
    """
    Exact Python port of Pine Script ta.supertrend(factor, atrPeriod).

    Pine Script source (v5):
      lowerBand := lowerBand > prevLowerBand or close[1] < prevLowerBand ? lowerBand : prevLowerBand
      upperBand := upperBand < prevUpperBand or close[1] > prevUpperBand ? upperBand : prevUpperBand
      if prevSuperTrend == prevUpperBand
          direction := close > upperBand ? -1 : 1
      else
          direction := close < lowerBand ?  1 : -1

    ATR: Wilder's RMA seeded with SMA of first atr_period TRs (identical to Pine ta.atr).

    Code convention:
      trend =  1  →  UP / BUY  (supertrend = lower_band, below price)
      trend = -1  →  DOWN / SELL (supertrend = upper_band, above price)
    """
    if len(candles) < atr_period + 1:
        return None

    # Parse candles defensively (handle 5 or 6 element candles)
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

    # True Range (first bar: no prev close → TR = high - low)
    tr = [0.0] * n
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i],
                    abs(highs[i] - closes[i - 1]),
                    abs(lows[i]  - closes[i - 1]))

    # Wilder's RMA with SMA seed — exact match to Pine ta.atr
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
            trend[i]      = -1      # Pine initialises direction=1 (DOWN); code: -1=SELL
            continue

        prev_c = closes[i - 1]
        pl, pu = lower_band[i - 1], upper_band[i - 1]

        # Pine Script exact band adjustment:
        # lowerBand := lowerBand > prevLowerBand or close[1] < prevLowerBand ? lowerBand : prevLowerBand
        lower_band[i] = nl if (nl > pl or prev_c < pl) else pl
        # upperBand := upperBand < prevUpperBand or close[1] > prevUpperBand ? upperBand : prevUpperBand
        upper_band[i] = nu if (nu < pu or prev_c > pu) else pu

        # Trend flip
        if trend[i - 1] == -1:
            # was DOWN/SELL → flip to UP/BUY when close breaks above upper_band
            trend[i] = 1 if closes[i] > upper_band[i] else -1
        else:
            # was UP/BUY → flip to DOWN/SELL when close breaks below lower_band
            trend[i] = -1 if closes[i] < lower_band[i] else 1

    supertrend_vals = [lower_band[i] if trend[i] == 1 else upper_band[i] for i in range(n)]
    buy_signal      = [(trend[i] == 1  and trend[i - 1] == -1) if i > 0 else False for i in range(n)]
    sell_signal     = [(trend[i] == -1 and trend[i - 1] == 1)  if i > 0 else False for i in range(n)]

    result = pd.DataFrame({
        "supertrend": supertrend_vals,
        "trend":      trend,
        "Buy":        buy_signal,
        "Sell":       sell_signal,
    })
    return result[["supertrend", "trend", "Buy", "Sell"]]

def calculate_scalp_line(candles, main_period=100, signal_period=7, percent=1.0):
    """
    ScalpLine indicator — Python port of Pine Script logic:

      MA         = ta.sma(ta.sma(close, ceil(main_period/2)), floor(main_period/2)+1)
      ssMA       = MA  if MA > close + MA*percent/100
                   MA  if MA < close - MA*percent/100
                   else close
      signalline = ta.sma(close, signal_period)
      ScalpLine  = signalline - ssMA

    ScalpLine < 0  →  bearish bias  (favour CE entry / PE exit)
    ScalpLine > 0  →  bullish bias  (favour PE entry / CE exit)

    Returns float for the last bar, or None if insufficient data.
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
    # First SMA series — need the last p2 values
    sma1_series = []
    for i in range(p1 - 1, n):
        sma1_series.append(sum(closes[i - p1 + 1 : i + 1]) / p1)
    if len(sma1_series) < p2:
        return None
    # MA = SMA of last p2 values of sma1_series
    ma = sum(sma1_series[-p2:]) / p2
    # ssMA: sticky MA — only moves when price deviates by > percent%
    last_close = closes[-1]
    band = ma * percent / 100.0
    ss_ma = ma if (ma > last_close + band or ma < last_close - band) else last_close
    # signalline = SMA(close, signal_period)
    signal_line = sum(closes[-signal_period:]) / signal_period
    return signal_line - ss_ma


def atm_strike(price):
    return int(round(price / ATM_STEP) * ATM_STEP)


# ── data fetchers ─────────────────────────────────────────────────────────────
def get_index_ltp(groww):
    """NIFTY spot LTP."""
    try:
        q = groww.get_quote(exchange=GrowwAPI.EXCHANGE_NSE,
                            segment=GrowwAPI.SEGMENT_CASH,
                            trading_symbol=IDX_SYMBOL)
        return float(q["last_price"])
    except Exception:
        return None


def get_spot_candles(groww, interval_min, now):
    """NIFTY spot OHLC candles (SEGMENT_CASH)."""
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
    """Futures OHLC candles for VWAP volume fallback."""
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
        log(f"Futures candle error (VWAP fallback, {interval_min}m): {e}")
        return []


def get_scalp_candles(groww, interval_min, now, lookback_days=3):
    """
    Fetch NIFTY spot candles going back `lookback_days` calendar days.
    Used to warm up ScalpLine which needs SUPERLINE_PERIOD bars of history.
    3 trading days × ~75 bars/day ≈ 225 bars, enough for period=100.
    """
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
        log(f"ScalpLine candle error ({interval_min}m, {lookback_days}d): {e}")
        return []


def get_orb_candle(groww, now):
    """
    Opening range candle 9:15-9:30 from NIFTY spot.
    Returns (high, low) or (None, None).
    """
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
_MONTH_ABB = {1:'JAN',2:'FEB',3:'MAR',4:'APR',5:'MAY',6:'JUN',
              7:'JUL',8:'AUG',9:'SEP',10:'OCT',11:'NOV',12:'DEC'}

def _compact_symbol(strike, option_type):
    """
    Groww/NSE weekly option symbol format:
    NIFTY{YY}{M}{DD}{STRIKE}{TYPE}
    e.g. NIFTY2641323850PE  (year=26, month=4, day=13, strike=23850, type=PE)
    Month is a single digit (1-12), NOT a 3-letter abbreviation.
    """
    dt = datetime.strptime(EXPIRY_DATE, "%Y-%m-%d")
    yy = dt.strftime("%y")   # "26"
    m  = str(dt.month)       # "4" for April (single digit, no padding)
    dd = dt.strftime("%d")   # "13"
    return f"NIFTY{yy}{m}{dd}{strike}{option_type}"


def get_option_symbol(groww, strike, option_type):
    """
    Get option trading symbol from the chain (preferred) or construct it.
    Chain response format: {"strikes": {"23850": {"CE": {"trading_symbol": ...}, "PE": {...}}}}
    """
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

    # fallback: construct symbol directly
    sym = _compact_symbol(strike, option_type)
    log(f"Using constructed symbol: {sym}")
    return sym


def get_option_ltp(groww, trading_symbol):
    """Fetch current LTP of an FNO option symbol. Returns None on failure."""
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
    """
    Position sizing: lots = floor(capital / (option_ltp * LOT_SIZE)), minimum 1.
    Falls back to 1 lot on any error or invalid LTP.
    Uses current_capital if provided, else falls back to global CAPITAL.
    """
    if capital is None:
        capital = CAPITAL
    try:
        if option_ltp is None or option_ltp <= 0:
            log(f"Position sizing: invalid LTP {option_ltp} → fallback 1 lot")
            return 1
        lots = int(capital // (option_ltp * LOT_SIZE))
        lots = max(1, lots)
        log(f"Position sizing: ₹{capital:.0f} ÷ ({option_ltp:.2f} × {LOT_SIZE}) "
            f"= {lots} lot(s)  [{lots * LOT_SIZE} qty]")
        return lots
    except Exception as e:
        log(f"Position sizing error: {e} → fallback 1 lot")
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
        log(f"Order placed: {transaction_type} {trading_symbol} qty={quantity} | Response: {resp}")
        return resp
    except Exception as e:
        log(f"Order error: {e}")
        return None


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    log("Connecting to Groww API...")
    token = GrowwAPI.get_access_token(api_key=API_KEY, secret=API_SECRET)
    groww = GrowwAPI(token)
    log("Connected. Nifty Options Trader running. Press Ctrl+C to stop.")
    log(f"Expiry: {EXPIRY_DATE}  |  Lot: {LOT_SIZE}  |  ATM step: {ATM_STEP}")
    log(f"ST5: Pine ta.supertrend(factor={ST5_FACTOR}, atrPeriod={ST5_PERIOD})  "
        f"ST3: Pine ta.supertrend(factor={ST3_FACTOR}, atrPeriod={ST3_PERIOD})")
    log("All candles: NIFTY spot (NSE CASH)")
    log("Entries start after 9:30 AM (ORB candle: 9:15-9:30)")
    print("-" * 90)

    log(f"Entry mode: {'WAIT=1 (next ST5 flip)' if WAIT else 'WAIT=0 (immediate)'}")

    # state
    position              = None
    pos_symbol            = None
    pos_entry_ltp         = None
    pos_option_entry_ltp  = None       # option LTP at entry (for P&L calc)
    pos_qty               = None
    trail_sl              = None       # current trailing SL price (None = not yet activated)
    trail_next_trigger    = None       # next option LTP level that moves TSL up
    last_exit_direction   = None       # "CE" or "PE" — direction of last exit
    last_exit_st5_dir     = None       # ST5 direction at the time of last exit
    reentry_blocked_ce    = False      # True until a fresh ST5 BUY flip occurs after CE exit
    reentry_blocked_pe    = False      # True until a fresh ST5 SELL flip occurs after PE exit
    last_5m_cb            = None
    last_3m_cb            = None
    candles_5m            = []
    candles_3m            = []
    candles_scalp         = []         # multi-day 5m candles for ST5 warmup
    candles_scalp_3m      = []         # multi-day 3m candles for ST3 warmup
    candles_scalp_sl      = []         # multi-day candles for ScalpLine (SUPERLINE_INTERVAL)
    vwap_candles_5m       = []         # spot or futures, whichever has volume
    prev_3m_dir           = None
    prev_st5_dir          = None
    hist_fetched          = False      # True once pre-9:30 warmup fetch is done
    orb_high              = None
    orb_low               = None
    orb_breached          = False      # sticky: True once LTP breaks ORB high or low, stays True all day
    first_trade_done      = False
    current_trade_date    = None       # tracks which calendar day we're on
    current_capital       = CAPITAL    # dynamic capital, adjusted by P&L

    try:
        while True:
            now = datetime.now(IST)
            mo  = market_open_today(now)
            ts  = trade_start_today(now)

            # ── daily reset at start of each new trading day ──────────────────
            today = now.date()
            if current_trade_date != today:
                if current_trade_date is not None:
                    log(f"New trading day detected ({today}). Resetting all daily state.")
                current_trade_date = today
                candles_5m         = []
                candles_3m         = []
                vwap_candles_5m    = []
                last_5m_cb         = None
                last_3m_cb         = None
                candles_scalp      = []
                candles_scalp_3m   = []
                candles_scalp_sl   = []
                hist_fetched       = False
                orb_high           = None
                orb_low            = None
                orb_breached       = False
                first_trade_done   = False
                prev_3m_dir        = None
                prev_st5_dir       = None
                pos_qty            = None
                current_capital    = CAPITAL   # reset capital at start of each day
                log(f"Capital reset to ₹{CAPITAL:,.0f} for new trading day.")

            # ── wait until market opens ───────────────────────────────────────
            if now < mo:
                wait = (mo - now).total_seconds()
                log(f"Market opens in {wait/60:.1f} min...")
                time.sleep(min(wait, 30))
                continue

            # ── wait until 9:30 (ORB candle closes) ──────────────────────────
            if now < ts:
                wait = (ts - now).total_seconds()
                # Pre-fetch multi-day candles once so Supertrend is warmed up by 9:30
                if not hist_fetched and now >= mo:
                    log("Pre-fetching historical candles for Supertrend warmup (before 9:30)...")
                    candles_scalp    = get_scalp_candles(groww, INTERVAL_5M, now,
                                                         SUPERLINE_LOOKBACK_DAYS)
                    candles_scalp_3m = get_scalp_candles(groww, INTERVAL_3M, now,
                                                         SUPERLINE_LOOKBACK_DAYS)
                    hist_fetched = True
                    log(f"ST warmup ready: {len(candles_scalp)} x 5m bars, "
                        f"{len(candles_scalp_3m)} x 3m bars loaded.")
                log(f"Waiting for ORB candle to close at 9:30... ({wait:.0f}s)")
                time.sleep(min(wait, 10))
                continue

            # ── fetch ORB levels once per day ─────────────────────────────────
            if orb_high is None:
                orb_high, orb_low = get_orb_candle(groww, now)
                if orb_high is None:
                    log("ORB candle not available yet, retrying...")
                    time.sleep(5)
                    continue
                log(f"ORB candle (9:15-9:30) [SPOT]: HIGH={orb_high:.2f}  LOW={orb_low:.2f}")

            # ── refresh 5m candles ────────────────────────────────────────────
            cb5 = candle_boundary(now, INTERVAL_5M)
            if last_5m_cb is None or cb5 != last_5m_cb:
                candles_5m    = get_spot_candles(groww, INTERVAL_5M, now)
                candles_scalp = get_scalp_candles(groww, INTERVAL_5M, now,
                                                  SUPERLINE_LOOKBACK_DAYS)
                last_5m_cb = cb5
                if has_volume(candles_5m):
                    vwap_candles_5m = candles_5m
                else:
                    fut = get_futures_candles(groww, INTERVAL_5M, now)
                    if has_volume(fut):
                        log("VWAP: spot has no volume, using futures candles.")
                        vwap_candles_5m = fut
                    else:
                        vwap_candles_5m = candles_5m  # fallback: spot (TP avg)

            # ── refresh 3m candles ────────────────────────────────────────────
            cb3 = candle_boundary(now, INTERVAL_3M)
            if last_3m_cb is None or cb3 != last_3m_cb:
                candles_3m       = get_spot_candles(groww, INTERVAL_3M, now)
                candles_scalp_3m = get_scalp_candles(groww, INTERVAL_3M, now,
                                                     SUPERLINE_LOOKBACK_DAYS)
                last_3m_cb = cb3

            # ── live index LTP ────────────────────────────────────────────────
            ltp = get_index_ltp(groww)
            if ltp is None:
                time.sleep(POLL_SEC)
                continue

            atm  = atm_strike(ltp)
            vwap = calculate_vwap(vwap_candles_5m)

            # Pine Script Supertrend
            #st5_val, st5_d, st5_dir = pine_supertrend(candles_5m, ST5_FACTOR, ST5_PERIOD)
            #st3_val, st3_d, st3_dir = pine_supertrend(candles_3m, ST3_FACTOR, ST3_PERIOD)
            # Use multi-day candles so Supertrend is warmed up from the first bar at 9:30
            st5_df = supertrend1(candles_scalp, atr_period=ST5_PERIOD, multiplier=ST5_FACTOR)
            if st5_df is not None:
                st5_val = st5_df["supertrend"].iloc[-1]
                st5_d   = st5_df["trend"].iloc[-1]
                st5_dir = "BUY" if st5_d == 1 else "SELL"
            else:
                st5_val, st5_d, st5_dir = None, None, None

            st3_df = supertrend1(candles_scalp_3m, atr_period=ST3_PERIOD, multiplier=ST3_FACTOR)
            if st3_df is not None:
                st3_val = st3_df["supertrend"].iloc[-1]
                st3_d   = st3_df["trend"].iloc[-1]
                st3_dir = "BUY" if st3_d == 1 else "SELL"
            else:
                st3_val, st3_d, st3_dir = None, None, None

            # ORB breach flag — sticky: once either level is broken, stays True all day
            if ltp > orb_high or ltp < orb_low:
                orb_breached = True

            # ScalpLine — uses multi-day candles so it's warmed up from the start
            scalp_line = (calculate_scalp_line(candles_scalp, SUPERLINE_PERIOD,
                                               SUPERLINE_SIGNAL, SUPERLINE_PCT)
                          if SUPERLINE_MODE != "OFF" else None)

            # display strings
            src_tag  = "[SPOT]"
            vwap_str = f"{vwap:.2f}{src_tag}" if vwap > 0 else f"N/A{src_tag}"
            st5_str  = (f"{st5_val:.2f}({st5_dir}){src_tag}" if st5_val is not None
                        else f"warming{src_tag}")
            st3_str  = (f"{st3_val:.2f}({st3_dir}){src_tag}" if st3_val is not None
                        else f"warming{src_tag}")
            sl_str   = (f"SL:{scalp_line:+.4f}({SUPERLINE_MODE})" if scalp_line is not None
                        else (f"SL:warming(pass)({SUPERLINE_MODE})" if SUPERLINE_MODE != "OFF" else "SL:OFF"))
            if SUPERLINE_MODE != "OFF" and scalp_line is None:
                import math as _math
                _p1 = _math.ceil(SUPERLINE_PERIOD / 2)
                _p2 = _math.floor(SUPERLINE_PERIOD / 2) + 1
                _need = _p1 + _p2 - 1          # = SUPERLINE_PERIOD bars
                _have = len(candles_scalp)
                _eta  = max(0, _need - _have)   # bars still needed
                log(f"ScalpLine warming — {_have}/{_need} bars "
                    f"({_eta} more x 5m ≈ {_eta * 5} min) — SL filter bypassed (pass-through)")
            pos_str  = f"{position}@{pos_symbol}" if position else "FLAT"
            if not USE_ORB:
                orb_str = "ORB:OFF"
            elif orb_high is not None:
                orb_str = (f"ORB H:{orb_high:.0f}/L:{orb_low:.0f} "
                           f"[{'BREACHED' if orb_breached else '-'}]")
            else:
                orb_str = "ORB:-"

            print(f"[{now.strftime('%H:%M:%S')}] LTP:{ltp:.2f} ATM:{atm} "
                  f"VWAP:{vwap_str} ST5:{st5_str} ST3:{st3_str} {sl_str} {orb_str} POS:{pos_str}")

            # ── EXIT logic ────────────────────────────────────────────────────
            if position is not None:
                exit_reason = None

                # ── Trailing SL: update on every tick ────────────────────────
                cur_opt_ltp = get_option_ltp(groww, pos_symbol)
                if cur_opt_ltp is not None and pos_option_entry_ltp is not None:
                    if trail_sl is None:
                        # TSL not yet active — check if activation threshold reached
                        if cur_opt_ltp >= pos_option_entry_ltp + TRAIL_ACTIVATE:
                            trail_sl           = pos_option_entry_ltp + TRAIL_ACTIVATE - TRAIL_BUFFER
                            trail_next_trigger = pos_option_entry_ltp + TRAIL_ACTIVATE + TRAIL_STEP
                            log(f"TSL ACTIVATED | opt_ltp:{cur_opt_ltp:.2f} "
                                f"entry:{pos_option_entry_ltp:.2f} "
                                f"TSL set to {trail_sl:.2f} | next trigger {trail_next_trigger:.2f}")
                    else:
                        # TSL active — ratchet up if next trigger hit
                        while cur_opt_ltp >= trail_next_trigger:
                            trail_sl           += TRAIL_STEP
                            trail_next_trigger += TRAIL_STEP
                            log(f"TSL RAISED | opt_ltp:{cur_opt_ltp:.2f} "
                                f"TSL → {trail_sl:.2f} | next trigger {trail_next_trigger:.2f}")
                        # Check if TSL hit
                        if cur_opt_ltp <= trail_sl:
                            exit_reason = f"Trailing SL hit ({cur_opt_ltp:.2f} ≤ TSL {trail_sl:.2f})"

                if exit_reason is None:
                    if position == "CE":
                        if st3_dir == "SELL" and prev_3m_dir == "BUY":
                            exit_reason = "3m ST turned RED (SELL)"
                        elif SUPERLINE_MODE in ("EXIT_ONLY", "BOTH") and scalp_line is not None and scalp_line > 0:
                            exit_reason = f"ScalpLine > 0 ({scalp_line:+.4f}) — CE exit"

                    elif position == "PE":
                        if st3_dir == "BUY" and prev_3m_dir == "SELL":
                            exit_reason = "3m ST turned GREEN (BUY)"
                        elif SUPERLINE_MODE in ("EXIT_ONLY", "BOTH") and scalp_line is not None and scalp_line < 0:
                            exit_reason = f"ScalpLine < 0 ({scalp_line:+.4f}) — PE exit"

                if exit_reason:
                    # ── P&L calculation ───────────────────────────────────────
                    exit_opt_ltp = get_option_ltp(groww, pos_symbol)
                    if exit_opt_ltp is not None and pos_option_entry_ltp is not None:
                        pnl = (exit_opt_ltp - pos_option_entry_ltp) * pos_qty
                        if pnl >= 0:
                            current_capital = CAPITAL   # profit → reset to default
                            log(f"EXIT {position} | Reason: {exit_reason} | "
                                f"Entry: {pos_option_entry_ltp:.2f} Exit: {exit_opt_ltp:.2f} | "
                                f"P&L: ₹{pnl:+,.2f} ✅ PROFIT → Capital reset to ₹{current_capital:,.0f}")
                        else:
                            current_capital = max(0, current_capital + pnl)
                            log(f"EXIT {position} | Reason: {exit_reason} | "
                                f"Entry: {pos_option_entry_ltp:.2f} Exit: {exit_opt_ltp:.2f} | "
                                f"P&L: ₹{pnl:+,.2f} ❌ LOSS → Capital reduced to ₹{current_capital:,.0f}")
                            print(f"  ⚠️  CAPITAL AFTER LOSS: ₹{current_capital:,.0f}  "
                                  f"(reduced by ₹{abs(pnl):,.2f})")
                    else:
                        log(f"EXIT {position} | Reason: {exit_reason} | Symbol: {pos_symbol} | "
                            f"Qty: {pos_qty} | P&L: N/A (LTP unavailable)")
                    place_market_order(groww, pos_symbol, GrowwAPI.TRANSACTION_TYPE_SELL,
                                       quantity=pos_qty)
                    # ── block re-entry in same direction until fresh momentum ─
                    if position == "CE":
                        reentry_blocked_ce = True
                        log("Re-entry CE BLOCKED — waiting for fresh ST5 BUY flip")
                    elif position == "PE":
                        reentry_blocked_pe = True
                        log("Re-entry PE BLOCKED — waiting for fresh ST5 SELL flip")
                    position             = None
                    pos_symbol           = None
                    pos_entry_ltp        = None
                    pos_option_entry_ltp = None
                    pos_qty              = None
                    trail_sl             = None
                    trail_next_trigger   = None

                else:
                    # No exit — show TSL status in log
                    if trail_sl is not None and cur_opt_ltp is not None:
                        print(f"         → TSL active: opt_ltp={cur_opt_ltp:.2f}  "
                              f"TSL={trail_sl:.2f}  next_trigger={trail_next_trigger:.2f}")

            # ── ENTRY logic ───────────────────────────────────────────────────
            market_close    = now.replace(hour=MARKET_CLOSE_H, minute=MARKET_CLOSE_M,
                                          second=0, microsecond=0)
            no_new_trade_at = now.replace(hour=NO_NEW_TRADE_H, minute=NO_NEW_TRADE_M,
                                          second=0, microsecond=0)

            # ── entry decision log ────────────────────────────────────────────
            if position is None:
                _lc = float(candles_5m[-1][4]) if len(candles_5m) >= 2 else None
                _mc = now < market_close
                _nt = now < no_new_trade_at
                _lc_str = f"{_lc:.2f}" if _lc is not None else "N/A"
                _vwap_ce = (not USE_VWAP or (_lc and _lc > vwap))
                _vwap_pe = (not USE_VWAP or (_lc and _lc < vwap))
                _side = ("CE✓" if (_lc and _vwap_ce and st5_dir == "BUY")
                         else "PE✓" if (_lc and _vwap_pe and st5_dir == "SELL")
                         else "none")
                _vwap_tag = f"VWAP={vwap:.2f}({'ON' if USE_VWAP else 'OFF'})"
                _nt_tag   = f"no-new-trade={'OK' if _nt else f'BLOCKED(>{NO_NEW_TRADE_H:02d}:{NO_NEW_TRADE_M:02d})'}"
                print(f"         → entry_check: mkt={'OPEN' if _mc else 'CLOSED'} "
                      f"last_close={_lc_str} {_vwap_tag} {_nt_tag} "
                      f"ORB={'OFF' if not USE_ORB else ('BREACHED' if orb_breached else '-')} "
                      f"1st={'done' if first_trade_done else 'pending'} signal={_side} "
                      f"capital=₹{current_capital:,.0f}")

            if position is None and now < market_close and now < no_new_trade_at and len(candles_5m) >= 2:
                last_close = float(candles_5m[-1][4])

                # ST5 flip detection (used when WAIT=1 and re-entry unblock)
                st5_flipped_buy  = (st5_dir == "BUY"  and prev_st5_dir == "SELL")
                st5_flipped_sell = (st5_dir == "SELL" and prev_st5_dir == "BUY")

                # ── Lift re-entry block on fresh ST5 flip ─────────────────────
                if reentry_blocked_ce and st5_flipped_buy:
                    reentry_blocked_ce = False
                    log("Re-entry CE UNBLOCKED — fresh ST5 BUY flip detected")
                if reentry_blocked_pe and st5_flipped_sell:
                    reentry_blocked_pe = False
                    log("Re-entry PE UNBLOCKED — fresh ST5 SELL flip detected")

                if vwap > 0 or not USE_VWAP:
                    if not first_trade_done:
                        # ── FIRST trade: ORB breach + VWAP required ───────────
                        # WAIT=0: enter immediately (ST5 must not oppose direction)
                        # WAIT=1: enter only on ST5 flip to correct direction
                        ce_st5_ok = (st5_flipped_buy if WAIT else st5_dir != "SELL")
                        pe_st5_ok = (st5_flipped_sell if WAIT else st5_dir != "BUY")
                        mode_tag  = "WAIT=1(flip)" if WAIT else "WAIT=0(immed)"

                        vwap_ce_ok = (last_close > vwap) if USE_VWAP else True
                        vwap_pe_ok = (last_close < vwap) if USE_VWAP else True

                        # Don't enter if exit condition is already active
                        ce_exit_now = st3_dir == "SELL"
                        pe_exit_now = st3_dir == "BUY"

                        # ScalpLine entry filter — if still warming, bypass (pass-through)
                        _sl_entry = SUPERLINE_MODE in ("ENTRY_ONLY", "BOTH")
                        sl_ce_ok = (not _sl_entry or scalp_line is None or scalp_line < 0)
                        sl_pe_ok = (not _sl_entry or scalp_line is None or scalp_line > 0)

                        if (not USE_ORB or orb_breached) and vwap_ce_ok and ce_st5_ok and sl_ce_ok and not ce_exit_now and not reentry_blocked_ce:
                            sym     = get_option_symbol(groww, atm, "CE")
                            opt_ltp = get_option_ltp(groww, sym)
                            lots    = calc_lots(opt_ltp, current_capital)
                            qty     = lots * LOT_SIZE
                            log(f"ENTRY CE (1st) [{mode_tag}] | LTP:{ltp:.2f} > ORB_H:{orb_high:.2f} | "
                                f"Close:{last_close:.2f} > VWAP:{vwap:.2f} | "
                                f"ST5:{st5_dir or 'warming'} | Lots:{lots} Qty:{qty} | {sym} | "
                                f"Capital:₹{current_capital:,.0f}")
                            resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                      quantity=qty)
                            if resp:
                                position, pos_symbol, pos_entry_ltp, pos_qty = "CE", sym, ltp, qty
                                pos_option_entry_ltp = opt_ltp
                                first_trade_done = True

                        elif (not USE_ORB or orb_breached) and vwap_pe_ok and pe_st5_ok and sl_pe_ok and not pe_exit_now and not reentry_blocked_pe:
                            sym     = get_option_symbol(groww, atm, "PE")
                            opt_ltp = get_option_ltp(groww, sym)
                            lots    = calc_lots(opt_ltp, current_capital)
                            qty     = lots * LOT_SIZE
                            log(f"ENTRY PE (1st) [{mode_tag}] | LTP:{ltp:.2f} < ORB_L:{orb_low:.2f} | "
                                f"Close:{last_close:.2f} < VWAP:{vwap:.2f} | "
                                f"ST5:{st5_dir or 'warming'} | Lots:{lots} Qty:{qty} | {sym} | "
                                f"Capital:₹{current_capital:,.0f}")
                            resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                      quantity=qty)
                            if resp:
                                position, pos_symbol, pos_entry_ltp, pos_qty = "PE", sym, ltp, qty
                                pos_option_entry_ltp = opt_ltp
                                first_trade_done = True
                    else:
                        # ── Subsequent trades: VWAP + ST5 only ───────────────
                        if st5_dir is not None:
                            vwap_ce = (last_close > vwap) if USE_VWAP else True
                            vwap_pe = (last_close < vwap) if USE_VWAP else True
                            ce_ok = (st5_flipped_buy  and vwap_ce) if WAIT else (vwap_ce and st5_dir == "BUY")
                            pe_ok = (st5_flipped_sell and vwap_pe) if WAIT else (vwap_pe and st5_dir == "SELL")
                            mode_tag = "WAIT=1(flip)" if WAIT else "WAIT=0(immed)"

                            # Don't enter if exit condition is already active
                            ce_exit_now = st3_dir == "SELL"
                            pe_exit_now = st3_dir == "BUY"

                            # ScalpLine entry filter — if still warming, bypass (pass-through)
                            _sl_entry = SUPERLINE_MODE in ("ENTRY_ONLY", "BOTH")
                            sl_ce_ok = (not _sl_entry or scalp_line is None or scalp_line < 0)
                            sl_pe_ok = (not _sl_entry or scalp_line is None or scalp_line > 0)

                            if ce_ok and sl_ce_ok and not ce_exit_now and not reentry_blocked_ce:
                                sym     = get_option_symbol(groww, atm, "CE")
                                opt_ltp = get_option_ltp(groww, sym)
                                lots    = calc_lots(opt_ltp, current_capital)
                                qty     = lots * LOT_SIZE
                                log(f"ENTRY CE [{mode_tag}] | Close:{last_close:.2f} > VWAP:{vwap:.2f} | "
                                    f"ST5:BUY | Lots:{lots} Qty:{qty} | {sym} | "
                                    f"Capital:₹{current_capital:,.0f}")
                                resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                          quantity=qty)
                                if resp:
                                    position, pos_symbol, pos_entry_ltp, pos_qty = "CE", sym, ltp, qty
                                    pos_option_entry_ltp = opt_ltp

                            elif pe_ok and sl_pe_ok and not pe_exit_now and not reentry_blocked_pe:
                                sym     = get_option_symbol(groww, atm, "PE")
                                opt_ltp = get_option_ltp(groww, sym)
                                lots    = calc_lots(opt_ltp, current_capital)
                                qty     = lots * LOT_SIZE
                                log(f"ENTRY PE [{mode_tag}] | Close:{last_close:.2f} < VWAP:{vwap:.2f} | "
                                    f"ST5:SELL | Lots:{lots} Qty:{qty} | {sym} | "
                                    f"Capital:₹{current_capital:,.0f}")
                                resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY,
                                                          quantity=qty)
                                if resp:
                                    position, pos_symbol, pos_entry_ltp, pos_qty = "PE", sym, ltp, qty
                                    pos_option_entry_ltp = opt_ltp

            if st5_dir is not None:
                prev_st5_dir = st5_dir
            if st3_dir is not None:
                prev_3m_dir = st3_dir

            time.sleep(POLL_SEC)

    except KeyboardInterrupt:
        log("Stopped by user.")
        if position:
            log(f"WARNING: Open position {position} @ {pos_symbol} - please exit manually!")
        sys.exit(0)


if __name__ == "__main__":
    main()
