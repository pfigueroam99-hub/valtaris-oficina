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

# Corte de las velas de 1 h: con la consulta sin redondear y redondeada a la hora (ver valtaris/data.py).
def barras(s, iv, ini, fin):
    return json.loads(get(f"https://ts-api.cnbc.com/harmony/app/bars/{urllib.parse.quote(s)}/{iv}/{ini.strftime(f)}/{fin.strftime(f)}/adjusted/EST5EDT.json"))["barData"]["priceBars"]
hora = now.replace(minute=0, second=0, microsecond=0)
for s in ["@GC.1", "@ES.1", "CLP="]:
    for nombre, ini, fin in [("sin redondear", now - dt.timedelta(days=20), now + dt.timedelta(hours=1)),
                             ("redondeada", hora - dt.timedelta(days=20), hora + dt.timedelta(hours=2))]:
        for iv in ("1H", "5M"):
            try:
                b = barras(s, iv, ini, fin)
                m = sorted({int(x["tradeTimeinMills"]) // 60000 % (60 if iv == "1H" else 5) for x in b})
                print("CORTE", s, iv, nombre, len(b), "minutos", m, [(x["tradeTimeinMills"], x["open"], x["close"]) for x in b[-3:]])
            except Exception as e: print("CORTE ERR", s, iv, nombre, e)
