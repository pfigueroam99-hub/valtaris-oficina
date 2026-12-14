"""Prueba qué fuentes públicas responden desde GitHub Actions. No guarda nada."""
import json, urllib.request, urllib.parse
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept": "*/*"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8", "replace")
for s, iv, a in [("@GC.1","5M","20261114000000"),("@CL.1","5M","20261114000000"),("@LCO.1","5M","20261201000000"),("@GC.1","1H","20260901000000"),("@GC.1","5M","20260901000000")]:
    try:
        b = json.loads(get(f"https://ts-api.cnbc.com/harmony/app/bars/{s}/{iv}/{a}/20261214040000/adjusted/EST5EDT.json"))["barData"]["priceBars"]
        print("BARS", s, iv, a, len(b), b[0]["tradeTimeinMills"], b[-1]["tradeTimeinMills"], b[-1]["close"])
    except Exception as e: print("BARS ERR", s, iv, e)
syms = [".IPSA.SN","IPSA",".SPIPSA.SN","SPIPSA",".IPSA.CL",".CLX",".MERVAL","MERV",".SENSEX",".BSESN.BO",".NSEI",".TWII",".STI",".GSPC",".SPCLXIPSA","S&P IPSA",".IGPA",".SPCLXIGPA"]
u = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=" + urllib.parse.quote("|".join(syms)) + "&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1"
for q in json.loads(get(u))["FormattedQuoteResult"]["FormattedQuote"]: print("Q", q.get("symbol"), q.get("code"), q.get("name"), q.get("last"), q.get("change_pct"))
for u in ["https://www.bolsadesantiago.com/api/RV_ResumenMercado/getIndicesRV","https://query1.finance.yahoo.com/v8/finance/chart/%5EIPSA","https://www.google.com/finance/quote/SPIPSA:INDEXSP"]:
    try: print("X", u[:60], get(u)[:200].replace("\n"," "))
    except Exception as e: print("X ERR", u[:60], e)
