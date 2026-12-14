"""Prueba qué fuentes públicas responden desde GitHub Actions. No guarda nada."""
import json, urllib.request, urllib.parse, datetime as dt
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8", "replace")
now = dt.datetime.now(dt.timezone.utc); f = "%Y%m%d%H%M%S"
for s in ["@SI.1", "CLP=", "@SP.1", ".SPX", "@ES.1", "@HG.1"]:
    try:
        b = json.loads(get(f"https://ts-api.cnbc.com/harmony/app/bars/{urllib.parse.quote(s)}/5M/{(now-dt.timedelta(days=90)).strftime(f)}/{now.strftime(f)}/adjusted/EST5EDT.json"))["barData"]["priceBars"]
        print("BARS", s, len(b), b[-1]["close"], b[-1]["tradeTimeinMills"])
    except Exception as e: print("BARS ERR", s, e)
try: print("BTC", get("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=15m&limit=2")[:80])
except Exception as e: print("BTC ERR", e)
