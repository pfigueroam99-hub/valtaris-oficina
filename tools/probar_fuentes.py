"""Prueba qué fuentes públicas responden desde GitHub Actions. No guarda nada."""
import json, urllib.request, urllib.parse
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept": "*/*"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20) as r:
        return r.read().decode("utf-8", "replace")
def probe(label, u, n=160):
    try: print("OK ", label, get(u)[:n].replace("\n", " | "))
    except Exception as e: print("ERR", label, type(e).__name__, str(e)[:80])
for s in ["xauusd","cl.f","cb.f","usdclp","^spx","^dax","^nkx","^ipsa","^bvp","^ukx","^hsi","dx.f","^vix","10usy.b"]:
    probe("stooq " + s, f"https://stooq.com/q/l/?s={urllib.parse.quote(s)}&f=sd2t2ohlcp&h&e=csv")
probe("stooq intraday xauusd", "https://stooq.com/q/d/l/?s=xauusd&i=15", 300)
probe("stooq intraday cl.f", "https://stooq.com/q/a2/d/?s=cl.f&i=15", 200)
syms = "@GC.1|@CL.1|@LCO.1|CLP=|.DXY|.VIX|US10Y|.SPX|.IPSA|.GDAXI|.N225|.FTSE|.BVSP"
probe("cnbc", "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=" + urllib.parse.quote(syms) + "&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1", 600)
probe("cnbc bars GC", "https://ts-api.cnbc.com/harmony/app/bars/@GC.1/15M/20261201000000/20261214000000/adjusted/EST5EDT.json", 300)
probe("yahoo spark", "https://query1.finance.yahoo.com/v7/finance/spark?symbols=GC%3DF&range=1d&interval=15m")
probe("binance paxg", "https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval=15m&limit=2")
probe("frankfurter", "https://api.frankfurter.app/latest?from=USD&to=EUR,JPY,BRL,MXN")
probe("er-api", "https://open.er-api.com/v6/latest/USD", 200)
