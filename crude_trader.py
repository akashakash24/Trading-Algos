"""
crude
"""

import time
import sys
from datetime import datetime, timedelta
import pytz
from growwapi import GrowwAPI
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ── credentials ───────────────────────────────────────────────────────────────
API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjQwMTYwNDUsImlhdCI6MTc3NTYxNjA0NSwibmJmIjoxNzc1NjE2MDQ1LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCI2YWNmZmI2MC1iZWM0LTQwMjctOTJiMC00NWE2ZGY1NWY0MDJcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjczZDg0Zjg2LWZjZTktNGIxOC1hMWM1LTU0MjYzNWQ0NTQzZFwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMjIuMTcxLjE3Ljg0LDE2Mi4xNTguMjM1LjE5MywzNS4yNDEuMjMuMTIzXCIsXCJ0d29GYUV4cGlyeVRzXCI6MjU2NDAxNjA0NTA1MSxcInZlbmRvck5hbWVcIjpcImdyb3d3QXBpXCJ9IiwiaXNzIjoiYXBleC1hdXRoLXByb2QtYXBwIn0.Vh-U3wTgjIwWv7Gc_JemH-as_flqBuOJ4Y4MLBHvcpArI3IuyjHrVgNYC8ln0mBEWI1iNz9WVZu4hCKPq5xKPw"
SECRET = "t&MdtyAxz(d%yzWC6l8WN$fAm5RKqFE-"

# ── config ────────────────────────────────────────────────────────────────────
IDX_SYMBOL    = "CRUDEOILM20APR26FUT"
EXCHANGE      = "MCX"
EXPIRY_DATE   = "2026-04-16"
LOT_SIZE      = 10
ATM_STEP      = 50
POLL_SEC      = 5
INTERVAL_5M   = 3
INTERVAL_3M   = 2

# Supertrend parameters (Pine Script: ta.supertrend(factor, atrPeriod))
ST5_FACTOR    = 3
ST5_PERIOD    = 10
ST3_FACTOR    = 3
ST3_PERIOD    = 7

IST = pytz.timezone("Asia/Calcutta")
MARKET_OPEN_H,  MARKET_OPEN_M  = 9, 15
TRADE_START_H,  TRADE_START_M  = 9, 30
MARKET_CLOSE_H, MARKET_CLOSE_M = 23, 25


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


def is_bearish_engulfing(candles):
    if len(candles) < 2:
        return False
    prev = candles[-2]
    curr = candles[-1]
    po, pc = float(prev[1]), float(prev[4])
    co, cc = float(curr[1]), float(curr[4])
    return pc > po and cc < co and co >= pc and cc <= po


def is_bullish_engulfing(candles):
    if len(candles) < 2:
        return False
    prev = candles[-2]
    curr = candles[-1]
    po, pc = float(prev[1]), float(prev[4])
    co, cc = float(curr[1]), float(curr[4])
    return pc < po and cc > co and co <= pc and cc >= po


def atm_strike(price):
    return int(round(price / ATM_STEP) * ATM_STEP)


# ── data fetchers ─────────────────────────────────────────────────────────────
def get_index_ltp(groww):
    """NIFTY spot LTP."""
    try:
        q = groww.get_quote(exchange=GrowwAPI.EXCHANGE_MCX,
                            segment=GrowwAPI.SEGMENT_COMMODITY,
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
            segment=GrowwAPI.SEGMENT_COMMODITY,
            start_time=fmt_ts(mo),
            end_time=fmt_ts(now),
            interval_in_minutes=interval_min,
        )
        return r.get("candles", []) if isinstance(r, dict) else (r or [])
    except Exception as e:
        log(f"Spot candle error ({interval_min}m): {e}")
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
_MONTH_CODE = {1:'1',2:'2',3:'3',4:'4',5:'5',6:'6',
               7:'7',8:'8',9:'9',10:'O',11:'N',12:'D'}

def _compact_symbol(strike, option_type):
    dt = datetime.strptime(EXPIRY_DATE, "%Y-%m-%d")
    yy = dt.strftime("%y")
    m  = _MONTH_CODE[dt.month]
    dd = dt.strftime("%d")
    return f"NIFTY{yy}{m}{dd}{strike}{option_type}"


def get_option_symbol(groww, strike, option_type):
    try:
        chain = groww.get_option_chain(
            exchange=EXCHANGE,
            underlying=IDX_SYMBOL,
            expiry_date=EXPIRY_DATE,
        )
        strikes_list = chain.get("strikes", chain.get("data", chain.get("optionChain", [])))
        for item in strikes_list:
            if not isinstance(item, dict):
                continue
            side = item.get("call" if option_type.upper() == "CE" else "put", {})
            item_strike = item.get("strikePrice", item.get("strike_price",
                          side.get("strikePrice", side.get("strike_price", 0))))
            if int(item_strike) == int(strike):
                sym = side.get("tradingSymbol", side.get("trading_symbol", ""))
                if sym:
                    log(f"Option chain symbol: {sym}")
                    return sym
            item_type = item.get("optionType", item.get("option_type", ""))
            if int(item_strike) == int(strike) and item_type.upper() == option_type.upper():
                sym = item.get("tradingSymbol", item.get("trading_symbol", ""))
                if sym:
                    log(f"Option chain symbol: {sym}")
                    return sym
    except Exception as e:
        log(f"Option chain error: {e}")
    sym = _compact_symbol(strike, option_type)
    log(f"Using constructed symbol: {sym}")
    return sym


def place_market_order(groww, trading_symbol, transaction_type):
    try:
        resp = groww.place_order(
            validity=GrowwAPI.VALIDITY_DAY,
            exchange=EXCHANGE,
            order_type=GrowwAPI.ORDER_TYPE_MARKET,
            product=GrowwAPI.PRODUCT_MIS,
            quantity=LOT_SIZE,
            segment=GrowwAPI.SEGMENT_FNO,
            trading_symbol=trading_symbol,
            transaction_type=transaction_type,
        )
        log(f"Order placed: {transaction_type} {trading_symbol} | Response: {resp}")
        return resp
    except Exception as e:
        log(f"Order error: {e}")
        return None


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    log("Connecting to Groww API...")
    token = GrowwAPI.get_access_token(api_key=API_KEY, secret=SECRET)
    groww = GrowwAPI(token)
    log("Connected. Nifty Options Trader running. Press Ctrl+C to stop.")
    log(f"Expiry: {EXPIRY_DATE}  |  Lot: {LOT_SIZE}  |  ATM step: {ATM_STEP}")
    log(f"ST5: Pine ta.supertrend(factor={ST5_FACTOR}, atrPeriod={ST5_PERIOD})  "
        f"ST3: Pine ta.supertrend(factor={ST3_FACTOR}, atrPeriod={ST3_PERIOD})")
    log("All candles: NIFTY spot (NSE CASH)")
    log("Entries start after 9:30 AM (ORB candle: 9:15-9:30)")
    print("-" * 90)

    # state
    position          = None
    pos_symbol        = None
    pos_entry_ltp     = None
    last_5m_cb        = None
    last_3m_cb        = None
    candles_5m        = []
    candles_3m        = []
    prev_3m_dir       = None
    orb_high          = None
    orb_low           = None
    first_trade_done  = False
    current_trade_date = None          # tracks which calendar day we're on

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
                last_5m_cb         = None
                last_3m_cb         = None
                orb_high           = None
                orb_low            = None
                first_trade_done   = False
                prev_3m_dir        = None

            # ── wait until market opens ───────────────────────────────────────
            if now < mo:
                wait = (mo - now).total_seconds()
                log(f"Market opens in {wait/60:.1f} min...")
                time.sleep(min(wait, 30))
                continue

            # ── wait until 9:30 (ORB candle closes) ──────────────────────────
            if now < ts:
                wait = (ts - now).total_seconds()
                log(f"Waiting for ORB candle to close at 9:30... ({wait:.0f}s)")
                time.sleep(min(wait, 10))
                continue

            # ── fetch ORB levels once per day ─────────────────────────────────
            # if orb_high is None:
            #     orb_high, orb_low = get_orb_candle(groww, now)
            #     if orb_high is None:
            #         log("ORB candle not available yet, retrying...")
            #         time.sleep(5)
            #         continue
            #     log(f"ORB candle (9:15-9:30) [SPOT]: HIGH={orb_high:.2f}  LOW={orb_low:.2f}")

            # ── refresh 5m candles ────────────────────────────────────────────
            cb5 = candle_boundary(now, INTERVAL_5M)
            if last_5m_cb is None or cb5 != last_5m_cb:
                candles_5m = get_spot_candles(groww, INTERVAL_5M, now)
                last_5m_cb = cb5

            # ── refresh 3m candles ────────────────────────────────────────────
            cb3 = candle_boundary(now, INTERVAL_3M)
            if last_3m_cb is None or cb3 != last_3m_cb:
                candles_3m = get_spot_candles(groww, INTERVAL_3M, now)
                last_3m_cb = cb3

            # ── live index LTP ────────────────────────────────────────────────
            ltp = get_index_ltp(groww)
            if ltp is None:
                time.sleep(POLL_SEC)
                continue

            atm  = atm_strike(ltp)
            vwap = calculate_vwap(candles_5m)

            # Pine Script Supertrend
            st5_val, st5_d, st5_dir = pine_supertrend(candles_5m, ST5_FACTOR, ST5_PERIOD)
            st3_val, st3_d, st3_dir = pine_supertrend(candles_3m, ST3_FACTOR, ST3_PERIOD)

            # ORB breach flags
            # orb_high_breached = ltp > orb_high
            # orb_low_breached  = ltp < orb_low


            # display strings
            src_tag  = "[SPOT]"
            vwap_str = f"{vwap:.2f}{src_tag}" if vwap > 0 else f"N/A{src_tag}"
            st5_str  = (f"{st5_val:.2f}({st5_dir}){src_tag}" if st5_val is not None
                        else f"warming{src_tag}")
            st3_str  = (f"{st3_val:.2f}({st3_dir}){src_tag}" if st3_val is not None
                        else f"warming{src_tag}")
            pos_str  = f"{position}@{pos_symbol}" if position else "FLAT"
           # orb_str  = (f"ORB H:{orb_high:.0f}/L:{orb_low:.0f} "
                       # f"[{'↑' if orb_high_breached else '-'}/{'↓' if orb_low_breached else '-'}]")
            orb_str = "orb"

            print(f"[{now.strftime('%H:%M:%S')}] LTP:{ltp:.2f} ATM:{atm} "
                  f"VWAP:{vwap_str} ST5:{st5_str} ST3:{st3_str} {orb_str} POS:{pos_str}")

            # ── EXIT logic ────────────────────────────────────────────────────
            if position is not None:
                exit_reason = None

                if position == "CE":
                    if is_bearish_engulfing(candles_5m):
                        exit_reason = "Bearish engulfing (5m)"
                    elif st3_dir == "SELL" and prev_3m_dir == "BUY":
                        exit_reason = "3m ST turned RED (SELL)"

                elif position == "PE":
                    if is_bullish_engulfing(candles_5m):
                        exit_reason = "Bullish engulfing (5m)"
                    elif st3_dir == "BUY" and prev_3m_dir == "SELL":
                        exit_reason = "3m ST turned GREEN (BUY)"

                if exit_reason:
                    log(f"EXIT {position} | Reason: {exit_reason} | Symbol: {pos_symbol}")
                    place_market_order(groww, pos_symbol, GrowwAPI.TRANSACTION_TYPE_SELL)
                    position      = None
                    pos_symbol    = None
                    pos_entry_ltp = None

            # ── ENTRY logic ───────────────────────────────────────────────────
            market_close = now.replace(hour=MARKET_CLOSE_H, minute=MARKET_CLOSE_M,
                                       second=0, microsecond=0)
            if position is None and now < market_close and len(candles_5m) >= 2:
                last_close = float(candles_5m[-1][4])

                if vwap > 0 and st5_dir is not None:
                    if not first_trade_done:
                        # ── FIRST trade:  ─────────────────
                        if last_close > vwap and st5_dir == "BUY":
                            sym = get_option_symbol(groww, atm, "CE")
                            log(f"ENTRY CE (1st) | LTP:{ltp:.2f} > ORB_H:{orb_high:.2f} | "
                                f"Close:{last_close:.2f} > VWAP:{vwap:.2f} | ST5:BUY | {sym}")
                            resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY)
                            if resp:
                                position, pos_symbol, pos_entry_ltp = "CE", sym, ltp
                                first_trade_done = True

                        elif last_close < vwap and st5_dir == "SELL":
                            sym = get_option_symbol(groww, atm, "PE")
                            log(f"ENTRY PE (1st) | LTP:{ltp:.2f} < ORB_L:{orb_low:.2f} | "
                                f"Close:{last_close:.2f} < VWAP:{vwap:.2f} | ST5:SELL | {sym}")
                            resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY)
                            if resp:
                                position, pos_symbol, pos_entry_ltp = "PE", sym, ltp
                                first_trade_done = True
                    else:
                        # ── Subsequent trades: VWAP + ST5 only ───────────────
                        if last_close > vwap and st5_dir == "BUY":
                            sym = get_option_symbol(groww, atm, "CE")
                            log(f"ENTRY CE | Close:{last_close:.2f} > VWAP:{vwap:.2f} | ST5:BUY | {sym}")
                            resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY)
                            if resp:
                                position, pos_symbol, pos_entry_ltp = "CE", sym, ltp

                        elif last_close < vwap and st5_dir == "SELL":
                            sym = get_option_symbol(groww, atm, "PE")
                            log(f"ENTRY PE | Close:{last_close:.2f} < VWAP:{vwap:.2f} | ST5:SELL | {sym}")
                            resp = place_market_order(groww, sym, GrowwAPI.TRANSACTION_TYPE_BUY)
                            if resp:
                                position, pos_symbol, pos_entry_ltp = "PE", sym, ltp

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
