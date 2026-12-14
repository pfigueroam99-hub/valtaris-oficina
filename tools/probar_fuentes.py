"""Prueba qué fuentes públicas responden desde GitHub Actions. No guarda nada."""
import urllib.parse
import json, urllib.request, xml.etree.ElementTree as ET
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20) as r:
        return r.read()
T = ["GC=F","CL=F","BZ=F","SI=F","HG=F","USDCLP=X","DX-Y.NYB","EURUSD=X","^VIX","^TNX","^GSPC","^IXIC","^DJI","^GSPTSE","^BVSP","^MXX","^IPSA","^MERV","^FTSE","^GDAXI","^FCHI","^STOXX50E","^N225","^HSI","000001.SS","^KS11","^AXJO","^BSESN"]
for t in T:
    for host in ("query1","query2"):
        try:
            j = json.loads(get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{t}?interval=15m&range=5d"))
            r = j["chart"]["result"][0]; m = r["meta"]; n = len(r["timestamp"])
            print("OK ", t, host, m.get("regularMarketPrice"), m.get("previousClose") or m.get("chartPreviousClose"), m.get("exchangeTimezoneName"), "velas", n); break
        except Exception as e:
            print("ERR", t, host, type(e).__name__, str(e)[:80])
try:
    j = json.loads(get("https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=15m&range=60d")); print("GC 60d velas", len(j["chart"]["result"][0]["timestamp"]))
except Exception as e: print("ERR 60d", e)
try:
    j = json.loads(get("https://mindicador.cl/api")); print("mindicador", {k: j[k]["valor"] for k in ("dolar","euro","uf","utm","tpm","libra_cobre","ipc","imacec") if k in j})
except Exception as e: print("ERR mindicador", e)
for q in ("oro+precio","petróleo+precio","gold+price","oil+prices+OPEC"):
    try:
        x = ET.fromstring(get(f"https://news.google.com/rss/search?q={urllib.parse.quote(q,safe='+')}&hl=es-419&gl=CL&ceid=CL:es-419"))
        it = x.findall(".//item"); print("news", q, len(it), "|", it[0].find("title").text[:90] if it else "")
    except Exception as e: print("ERR news", q, e)
