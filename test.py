from growwapi import GrowwAPI
from datetime import datetime
import pandas as pd
# ── credentials ───────────────────────────────
API_KEY = "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9.eyJleHAiOjI1NjQwMTYwNDUsImlhdCI6MTc3NTYxNjA0NSwibmJmIjoxNzc1NjE2MDQ1LCJzdWIiOiJ7XCJ0b2tlblJlZklkXCI6XCI2YWNmZmI2MC1iZWM0LTQwMjctOTJiMC00NWE2ZGY1NWY0MDJcIixcInZlbmRvckludGVncmF0aW9uS2V5XCI6XCJlMzFmZjIzYjA4NmI0MDZjODg3NGIyZjZkODQ5NTMxM1wiLFwidXNlckFjY291bnRJZFwiOlwiMjAwMzMwNzEtM2Q2OS00NTZmLWFkYTYtNzM3YmMwYzE4ZjI4XCIsXCJkZXZpY2VJZFwiOlwiZDM2NmM2MzItZjJmZC01MmQxLWEyNDktNGU5M2RlNjJkMGM5XCIsXCJzZXNzaW9uSWRcIjpcIjczZDg0Zjg2LWZjZTktNGIxOC1hMWM1LTU0MjYzNWQ0NTQzZFwiLFwiYWRkaXRpb25hbERhdGFcIjpcIno1NC9NZzltdjE2WXdmb0gvS0EwYk43amd3N2Z5S1k2ZExmb0NwV0h1M1JSTkczdTlLa2pWZDNoWjU1ZStNZERhWXBOVi9UOUxIRmtQejFFQisybTdRPT1cIixcInJvbGVcIjpcImF1dGgtdG90cFwiLFwic291cmNlSXBBZGRyZXNzXCI6XCIxMjIuMTcxLjE3Ljg0LDE2Mi4xNTguMjM1LjE5MywzNS4yNDEuMjMuMTIzXCIsXCJ0d29GYUV4cGlyeVRzXCI6MjU2NDAxNjA0NTA1MSxcInZlbmRvck5hbWVcIjpcImdyb3d3QXBpXCJ9IiwiaXNzIjoiYXBleC1hdXRoLXByb2QtYXBwIn0.Vh-U3wTgjIwWv7Gc_JemH-as_flqBuOJ4Y4MLBHvcpArI3IuyjHrVgNYC8ln0mBEWI1iNz9WVZu4hCKPq5xKPw"
SECRET = "t&MdtyAxz(d%yzWC6l8WN$fAm5RKqFE-"

def get_crude_contracts():
    # Connect to Groww
    token = GrowwAPI.get_access_token(api_key=API_KEY, secret=SECRET)
    groww = GrowwAPI(token)
    chain = groww.get_all_instruments()
    row = chain[chain['trading_symbol'] == "CRUDEOILM20APR26FUT"]
    pd.set_option("display.max_columns", None)
    pd.set_option("display.max_rows", None)
    pd.set_option("display.width", None)
    print(row)
#    print(chain['segment'])
    # x = chain['trading_symbol']
    # for sym in x:
    #     if "CRUDEOILM20APR26FUT" in sym:
    #         print(x)

if __name__ == "__main__":
    contracts = get_crude_contracts()
