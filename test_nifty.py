from growwapi import GrowwAPI
from datetime import datetime, timedelta
import pytz

API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjM5MzY0NTksImlhdCI6MTc3NTUzNjQ1OSwibmJmIjoxNzc1NTM2NDU5LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCI5ZGM2MzBhYS1mNThjLTQxYzItYWJiYy1jNDM1NTVkOTNlZjhcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcImYzODVhYWU4LTE4MmUtNGMzMC1iOTQ0LWI3ZDI0YTFhOTJiZlwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMDMuMjI5LjE5LjIzLDE3Mi42OS4xMzEuMTg4LDM1LjI0MS4yMy4xMjNcIixcInR3b0ZhRXhwaXJ5VHNcIjoyNTYzOTM2NDU5ODA0LFwidmVuZG9yTmFtZVwiOlwiZ3Jvd3dBcGlcIn0iLCJpc3MiOiJhcGV4LWF1dGgtcHJvZC1hcHAifQ.F7Thxxx87TDqFwUIxxn5H4g7NV5edYeTV8yGSSrci-sIHzRCj3zNftMUYEpYqFkWk3sjO9R7unLXVhangrxgiQ"
SECRET = "bF%le*hU4hh_3OCSy7#bPn6GInOZ!knm"

IST = pytz.timezone("Asia/Calcutta")
now = datetime.now(IST)
start = now.replace(hour=9, minute=15, second=0, microsecond=0)
start_str = start.strftime("%Y-%m-%dT%H:%M:%S")
end_str   = now.strftime("%Y-%m-%dT%H:%M:%S")

print(f"start={start_str}  end={end_str}")

token = GrowwAPI.get_access_token(api_key=API_KEY, secret=SECRET)
g = GrowwAPI(token)
print("Connected")

# Test 1: get_historical_candle_data with trading_symbol
print("\n--- Test 1: get_historical_candle_data NIFTY CASH ---")
try:
    r = g.get_historical_candle_data(
        trading_symbol="NIFTY",
        exchange="NSE",
        segment=GrowwAPI.SEGMENT_CASH,
        start_time=start_str,
        end_time=end_str,
        interval_in_minutes=5,
    )
    print(r)
except Exception as e:
    print(f"Error: {e}")

# Test 2: get_historical_candles with NIFTY FNO futures
print("\n--- Test 2: get_historical_candles NIFTY26APRFUT FNO ---")
try:
    r = g.get_historical_candles(
        exchange=GrowwAPI.EXCHANGE_NSE,
        segment=GrowwAPI.SEGMENT_FNO,
        groww_symbol="NIFTY26APRFUT",
        start_time=start_str,
        end_time=end_str,
        candle_interval=GrowwAPI.CANDLE_INTERVAL_MIN_5,
    )
    print(r)
except Exception as e:
    print(f"Error: {e}")

# Test 3: get_historical_candle_data with NIFTY FNO
print("\n--- Test 3: get_historical_candle_data NIFTY26APRFUT FNO ---")
try:
    r = g.get_historical_candle_data(
        trading_symbol="NIFTY26APRFUT",
        exchange="NSE",
        segment=GrowwAPI.SEGMENT_FNO,
        start_time=start_str,
        end_time=end_str,
        interval_in_minutes=5,
    )
    print(r)
except Exception as e:
    print(f"Error: {e}")

# Test 4: get_historical_candles NIFTY CASH
print("\n--- Test 4: get_historical_candles NIFTY50 CASH ---")
try:
    r = g.get_historical_candles(
        exchange=GrowwAPI.EXCHANGE_NSE,
        segment=GrowwAPI.SEGMENT_CASH,
        groww_symbol="NIFTY50",
        start_time=start_str,
        end_time=end_str,
        candle_interval=GrowwAPI.CANDLE_INTERVAL_MIN_5,
    )
    print(r)
except Exception as e:
    print(f"Error: {e}")

# Test 5: get_expiries for NIFTY to find correct symbol
print("\n--- Test 5: get_expiries NIFTY ---")
try:
    import inspect
    sig = inspect.signature(g.get_expiries)
    print("get_expiries signature:", sig)
    r = g.get_expiries(exchange=GrowwAPI.EXCHANGE_NSE, segment=GrowwAPI.SEGMENT_FNO, trading_symbol="NIFTY")
    print(r)
except Exception as e:
    print(f"Error: {e}")
