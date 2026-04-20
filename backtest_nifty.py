"""
Backtest: Nifty Options Auto-Trader — last 5 trading days
Strategy mirrors nifty_trader.py exactly (updated pine_supertrend with early-start).

Output per day:
  - ORB levels
  - Each trade: symbol, entry time/price, entry trigger, exit time/price, exit reason
"""

from datetime import datetime, timedelta
import pytz
from growwapi import GrowwAPI
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

# ── credentials ────────────────────────────────────────────────────────────────
API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjQwMTYwNDUsImlhdCI6MTc3NTYxNjA0NSwibmJmIjoxNzc1NjE2MDQ1LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCI2YWNmZmI2MC1iZWM0LTQwMjctOTJiMC00NWE2ZGY1NWY0MDJcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjczZDg0Zjg2LWZjZTktNGIxOC1hMWM1LTU0MjYzNWQ0NTQzZFwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMjIuMTcxLjE3Ljg0LDE2Mi4xNTguMjM1LjE5MywzNS4yNDEuMjMuMTIzXCIsXCJ0d29GYUV4cGlyeVRzXCI6MjU2NDAxNjA0NTA1MSxcInZlbmRvck5hbWVcIjpcImdyb3d3QXBpXCJ9IiwiaXNzIjoiYXBleC1hdXRoLXByb2QtYXBwIn0.Vh-U3wTgjIwWv7Gc_JemH-as_flqBuOJ4Y4MLBHvcpArI3IuyjHrVgNYC8ln0mBEWI1iNz9WVZu4hCKPq5xKPw"
SECRET = "t&MdtyAxz(d%yzWC6l8WN$fAm5RKqFE-"

# ── config ─────────────────────────────────────────────────────────────────────
IDX_SYMBOL  = "NIFTY"
EXCHANGE    = "NSE"
ATM_STEP    = 50
INTERVAL_5M = 5
INTERVAL_3M = 3
ST5_FACTOR  = 3
ST5_PERIOD  = 10
ST3_FACTOR  = 3
ST3_PERIOD  = 7
FUT_SYMBOL  = "NIFTY26APR13FUT"

IST = pytz.timezone("Asia/Calcutta")


# ── timestamp helpers ──────────────────────────────────────────────────────────
def fmt_ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def parse_ts(val):
    """Parse candle timestamp to IST-aware datetime."""
    if isinstance(val, (int, float)):
        return datetime.fromtimestamp(val / 1000 if val > 1e10 else val, tz=IST)
    if isinstance(val, str):
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%m-%YT%H:%M:%S"):
            try:
                return IST.localize(datetime.strptime(val, fmt))
            except ValueError:
                continue
    return None


# ── indicators (identical to updated nifty_trader.py) ─────────────────────────
def has_volume(candles):
    for c in candles:
        try:
            if len(c) > 5 and c[5] is not None and float(c[5]) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def calculate_vwap(candles):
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
    """Early-start: seeds ATR with available TRs (min 2 candles)."""
    n = len(candles)
    if n < 2:
        return None, None, None

    highs  = [float(c[2]) for c in candles]
    lows   = [float(c[3]) for c in candles]
    closes = [float(c[4]) for c in candles]

    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i],
                    abs(highs[i] - closes[i-1]),
                    abs(lows[i]  - closes[i-1]))

    atr      = [0.0] * n
    seed_idx = min(atr_period, n - 1)
    atr[seed_idx] = sum(tr[1:seed_idx + 1]) / seed_idx if seed_idx > 0 else tr[1]
    for i in range(seed_idx + 1, n):
        atr[i] = (atr[i-1] * (atr_period - 1) + tr[i]) / atr_period

    upper_band = [0.0] * n
    lower_band = [0.0] * n
    supertrend = [0.0] * n
    direction  = [0]   * n

    for i in range(seed_idx, n):
        hl2       = (highs[i] + lows[i]) / 2.0
        raw_upper = hl2 + factor * atr[i]
        raw_lower = hl2 - factor * atr[i]

        if i == seed_idx:
            upper_band[i] = raw_upper
            lower_band[i] = raw_lower
            direction[i]  = 1
            supertrend[i] = upper_band[i]
        else:
            prev_lb    = lower_band[i-1]
            prev_ub    = upper_band[i-1]
            prev_close = closes[i-1]

            lower_band[i] = raw_lower if (raw_lower > prev_lb or prev_close < prev_lb) else prev_lb
            upper_band[i] = raw_upper if (raw_upper < prev_ub or prev_close > prev_ub) else prev_ub

            if supertrend[i-1] == prev_ub:
                direction[i] = -1 if closes[i] > upper_band[i] else 1
            else:
                direction[i] = 1 if closes[i] < lower_band[i] else -1

            supertrend[i] = lower_band[i] if direction[i] == -1 else upper_band[i]

    d = direction[-1]
    return supertrend[-1], d, ("BUY" if d < 0 else "SELL")


def is_bearish_engulfing(candles):
    if len(candles) < 2:
        return False
    prev, curr = candles[-2], candles[-1]
    po, pc = float(prev[1]), float(prev[4])
    co, cc = float(curr[1]), float(curr[4])
    return pc > po and cc < co and co >= pc and cc <= po


def is_bullish_engulfing(candles):
    if len(candles) < 2:
        return False
    prev, curr = candles[-2], candles[-1]
    po, pc = float(prev[1]), float(prev[4])
    co, cc = float(curr[1]), float(curr[4])
    return pc < po and cc > co and co <= pc and cc >= po


def atm_strike(price):
    return int(round(price / ATM_STEP) * ATM_STEP)


# ── data helpers ───────────────────────────────────────────────────────────────
def fetch_candles(groww, day, interval_min, segment=None, symbol=None):
    seg = segment or GrowwAPI.SEGMENT_CASH
    sym = symbol or IDX_SYMBOL
    mo  = IST.localize(datetime(day.year, day.month, day.day, 9, 15, 0))
    mc  = IST.localize(datetime(day.year, day.month, day.day, 15, 30, 0))
    try:
        r = groww.get_historical_candle_data(
            trading_symbol=sym,
            exchange=EXCHANGE,
            segment=seg,
            start_time=fmt_ts(mo),
            end_time=fmt_ts(mc),
            interval_in_minutes=interval_min,
        )
        return r.get("candles", []) if isinstance(r, dict) else (r or [])
    except Exception as e:
        print(f"    [WARN] candle fetch ({sym} {interval_min}m {day}): {e}")
        return []


def get_trading_days(n=5):
    """Last n Mon-Fri days up to and including today."""
    today = datetime.now(IST).date()
    days, d = [], today
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return list(reversed(days))


# ── per-day simulation ─────────────────────────────────────────────────────────
def backtest_day(groww, day):
    print(f"\n{'═'*72}")
    print(f"  {day.strftime('%A, %d %b %Y')}")
    print(f"{'═'*72}")

    all_5m = fetch_candles(groww, day, INTERVAL_5M)
    all_3m = fetch_candles(groww, day, INTERVAL_3M)

    if not all_5m:
        print("  ✗  No 5m data — skipping.")
        return []

    # VWAP source: spot if it has volume, else futures
    if has_volume(all_5m):
        vwap_src_all = all_5m
        vwap_note    = "spot"
    else:
        fut_5m = fetch_candles(groww, day, INTERVAL_5M,
                               segment=GrowwAPI.SEGMENT_FNO, symbol=FUT_SYMBOL)
        if has_volume(fut_5m):
            vwap_src_all = fut_5m
            vwap_note    = "futures"
        else:
            vwap_src_all = all_5m
            vwap_note    = "spot(no-vol)"

    trade_start  = IST.localize(datetime(day.year, day.month, day.day, 9, 30, 0))
    market_close = IST.localize(datetime(day.year, day.month, day.day, 15, 25, 0))

    # ORB: high/low of 5m candles whose open-time < 9:30
    orb_candles = [c for c in all_5m
                   if parse_ts(c[0]) is not None and parse_ts(c[0]) < trade_start]
    if not orb_candles:
        print("  ✗  No ORB candles — skipping.")
        return []

    orb_high = max(float(c[2]) for c in orb_candles)
    orb_low  = min(float(c[3]) for c in orb_candles)
    print(f"  ORB (9:15–9:30)  HIGH: {orb_high:.2f}   LOW: {orb_low:.2f}   VWAP-src: {vwap_note}")

    # Build sorted event list: (open_time, sort_key, type, candle)
    # 3m sorts before 5m at same timestamp (3m candle closes first)
    events = []
    for c in all_5m:
        ts = parse_ts(c[0])
        if ts and trade_start <= ts <= market_close:
            events.append((ts, 1, "5m", c))
    for c in all_3m:
        ts = parse_ts(c[0])
        if ts and trade_start <= ts <= market_close:
            events.append((ts, 0, "3m", c))
    events.sort(key=lambda x: (x[0], x[1]))

    # Cumulative candle lists pre-seeded with pre-trade candles
    cum_5m   = list(orb_candles)
    cum_3m   = [c for c in all_3m
                if parse_ts(c[0]) is not None and parse_ts(c[0]) < trade_start]
    cum_vwap = [c for c in vwap_src_all
                if parse_ts(c[0]) is not None and parse_ts(c[0]) < trade_start]

    vwap_map = {parse_ts(c[0]): c for c in vwap_src_all if parse_ts(c[0]) is not None}

    # State
    position         = None   # "CE" or "PE"
    entry_close_time = None
    entry_ltp        = None
    entry_trigger    = None
    entry_strike     = None
    first_trade_done = False
    prev_3m_dir      = None
    trades           = []

    for open_ts, _, evt_type, candle in events:
        interval = INTERVAL_5M if evt_type == "5m" else INTERVAL_3M
        close_ts = open_ts + timedelta(minutes=interval)

        # ── 5m candle close ────────────────────────────────────────────────────
        if evt_type == "5m":
            cum_5m.append(candle)
            cum_vwap.append(vwap_map.get(open_ts, candle))

            vwap      = calculate_vwap(cum_vwap)
            _, _, st5 = pine_supertrend(cum_5m, ST5_FACTOR, ST5_PERIOD)

            last_close        = float(candle[4])
            ltp               = last_close
            atm               = atm_strike(ltp)
            orb_high_breached = ltp > orb_high
            orb_low_breached  = ltp < orb_low

            # EXIT — engulfing
            if position is not None:
                reason = None
                if position == "CE" and is_bearish_engulfing(cum_5m):
                    reason = "Bearish Engulfing (5m)"
                elif position == "PE" and is_bullish_engulfing(cum_5m):
                    reason = "Bullish Engulfing (5m)"
                if reason:
                    trades.append({
                        "entry_close_time": entry_close_time,
                        "entry_strike":     entry_strike,
                        "position":         position,
                        "entry_trigger":    entry_trigger,
                        "exit_close_time":  close_ts,
                        "exit_trigger":     reason,
                        "entry_ltp":        entry_ltp,
                        "exit_ltp":         ltp,
                    })
                    position = entry_close_time = entry_ltp = None
                    entry_trigger = entry_strike = None

            # ENTRY
            if position is None and close_ts <= market_close and len(cum_5m) >= 2:
                if vwap > 0 and st5 is not None:
                    if not first_trade_done:
                        # First trade: ORB breach required
                        if orb_high_breached and last_close > vwap and st5 == "BUY":
                            position         = "CE"
                            entry_close_time = close_ts
                            entry_ltp        = ltp
                            entry_strike     = atm
                            entry_trigger    = (
                                f"ORB HIGH breach | LTP {ltp:.2f} > ORB_H {orb_high:.2f} | "
                                f"Close {last_close:.2f} > VWAP {vwap:.2f} | ST5 BUY"
                            )
                            first_trade_done = True

                        elif orb_low_breached and last_close < vwap and st5 == "SELL":
                            position         = "PE"
                            entry_close_time = close_ts
                            entry_ltp        = ltp
                            entry_strike     = atm
                            entry_trigger    = (
                                f"ORB LOW breach  | LTP {ltp:.2f} < ORB_L {orb_low:.2f} | "
                                f"Close {last_close:.2f} < VWAP {vwap:.2f} | ST5 SELL"
                            )
                            first_trade_done = True
                    else:
                        # Subsequent trades: VWAP + ST5 only
                        if last_close > vwap and st5 == "BUY":
                            position         = "CE"
                            entry_close_time = close_ts
                            entry_ltp        = ltp
                            entry_strike     = atm
                            entry_trigger    = (
                                f"VWAP+ST5 BUY | Close {last_close:.2f} > VWAP {vwap:.2f}"
                            )
                        elif last_close < vwap and st5 == "SELL":
                            position         = "PE"
                            entry_close_time = close_ts
                            entry_ltp        = ltp
                            entry_strike     = atm
                            entry_trigger    = (
                                f"VWAP+ST5 SELL | Close {last_close:.2f} < VWAP {vwap:.2f}"
                            )

        # ── 3m candle close ────────────────────────────────────────────────────
        elif evt_type == "3m":
            cum_3m.append(candle)
            _, _, st3 = pine_supertrend(cum_3m, ST3_FACTOR, ST3_PERIOD)

            if position is not None and st3 is not None and prev_3m_dir is not None:
                reason = None
                if position == "CE" and st3 == "SELL" and prev_3m_dir == "BUY":
                    reason = "3m ST turned RED (SELL)"
                elif position == "PE" and st3 == "BUY" and prev_3m_dir == "SELL":
                    reason = "3m ST turned GREEN (BUY)"
                if reason:
                    ltp = float(candle[4])
                    trades.append({
                        "entry_close_time": entry_close_time,
                        "entry_strike":     entry_strike,
                        "position":         position,
                        "entry_trigger":    entry_trigger,
                        "exit_close_time":  close_ts,
                        "exit_trigger":     reason,
                        "entry_ltp":        entry_ltp,
                        "exit_ltp":         ltp,
                    })
                    position = entry_close_time = entry_ltp = None
                    entry_trigger = entry_strike = None

            if st3 is not None:
                prev_3m_dir = st3

    # Force-close any open position at market close
    if position is not None:
        trades.append({
            "entry_close_time": entry_close_time,
            "entry_strike":     entry_strike,
            "position":         position,
            "entry_trigger":    entry_trigger,
            "exit_close_time":  market_close,
            "exit_trigger":     "Market Close (15:25)",
            "entry_ltp":        entry_ltp,
            "exit_ltp":         None,
        })

    # ── print results ──────────────────────────────────────────────────────────
    if not trades:
        print("  No trades taken.")
    else:
        for i, t in enumerate(trades, 1):
            sym = f"NIFTY{t['entry_strike']}{t['position']}"
            ent = t["entry_close_time"].strftime("%H:%M") if t["entry_close_time"] else "?"
            ext = t["exit_close_time"].strftime("%H:%M")  if t["exit_close_time"]  else "?"
            eltp = f"{t['entry_ltp']:.2f}" if t["entry_ltp"] is not None else "N/A"
            xltp = f"{t['exit_ltp']:.2f}"  if t["exit_ltp"]  is not None else "N/A"
            print(f"\n  Trade #{i}  ──  {sym}")
            print(f"    Entry  : {ent}  @  {eltp}")
            print(f"    Trigger: {t['entry_trigger']}")
            print(f"    Exit   : {ext}  @  {xltp}")
            print(f"    Reason : {t['exit_trigger']}")

    return trades


# ── main ───────────────────────────────────────────────────────────────────────
def main():
    print("Connecting to Groww API...")
    token = GrowwAPI.get_access_token(api_key=API_KEY, secret=SECRET)
    groww = GrowwAPI(token)
    print("Connected.")

    trading_days = get_trading_days(5)
    print(f"Backtesting last 5 trading days: {[str(d) for d in trading_days]}")

    all_trades = []
    for day in trading_days:
        result = backtest_day(groww, day)
        for t in result:
            t["date"] = day
        all_trades.extend(result)

    # ── summary table ──────────────────────────────────────────────────────────
    print(f"\n\n{'═'*72}")
    print("  SUMMARY")
    print(f"{'═'*72}")
    print(f"  {'Date':<12} {'Symbol':<16} {'Entry':>6} {'Exit':>6} {'Entry@':>8} {'Exit@':>8}  Exit Reason")
    print(f"  {'-'*11} {'-'*15} {'-'*6} {'-'*6} {'-'*8} {'-'*8}  {'-'*30}")

    for t in all_trades:
        sym  = f"NIFTY{t['entry_strike']}{t['position']}"
        ent  = t["entry_close_time"].strftime("%H:%M") if t["entry_close_time"] else "?"
        ext  = t["exit_close_time"].strftime("%H:%M")  if t["exit_close_time"]  else "?"
        eltp = f"{t['entry_ltp']:.2f}" if t["entry_ltp"] is not None else "N/A"
        xltp = f"{t['exit_ltp']:.2f}"  if t["exit_ltp"]  is not None else "N/A"
        print(f"  {str(t['date']):<12} {sym:<16} {ent:>6} {ext:>6} {eltp:>8} {xltp:>8}  {t['exit_trigger']}")

    print(f"\n  Total trades: {len(all_trades)}")


if __name__ == "__main__":
    main()
