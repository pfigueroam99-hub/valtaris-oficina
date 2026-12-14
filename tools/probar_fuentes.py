"""Prueba qué fuentes públicas responden desde GitHub Actions. No guarda nada."""
import json, urllib.request, urllib.parse
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept": "*/*"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20) as r:
        return r.read().decode("utf-8", "replace")
for iv in ["15M","15","15m","5M","1H","60M","1D"]:
    try: print("BARS", iv, get(f"https://ts-api.cnbc.com/harmony/app/bars/@GC.1/{iv}/20261210000000/20261214030000/adjusted/EST5EDT.json")[:220])
    except Exception as e: print("BARS ERR", iv, e)
syms = ["@GC.1","@CL.1","@LCO.1","@SI.1","@HG.1","CLP=","EUR=","JPY=","BRL=","MXN=",".DXY",".VIX","US10Y","US2Y",".SPX",".IXIC",".DJI",".GSPTSE",".BVSP",".MXX",".IPSA",".MERV",".FTSE",".GDAXI",".FCHI",".STOXX50E",".N225",".HSI",".SSEC",".KS11",".AXJO",".BSESN",".SPIPSA"]
u = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=" + urllib.parse.quote("|".join(syms)) + "&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1"
j = json.loads(get(u))["FormattedQuoteResult"]["FormattedQuote"]
for q in j: print("Q", q.get("symbol"), q.get("code"), q.get("name"), q.get("last"), q.get("change_pct"), q.get("last_time"), q.get("curmktstatus"))
