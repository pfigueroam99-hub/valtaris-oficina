"""Datos de mercado generales: dólar, tasas, materias primas, bolsas del mundo e indicadores de Chile.

Fuentes gratuitas sin clave:
  - CNBC (cotizaciones con algunos minutos de retraso en bolsas, casi en vivo en divisas y futuros)
  - mindicador.cl (valores oficiales del Banco Central de Chile: dólar observado, UF, UTM, TPM, IPC, cobre)
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
CNBC_QUOTE = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols={s}"
              "&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1")


def _get(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        return json.loads(r.read())


def _num(x) -> float | None:
    if x in (None, "", "UNCH"):
        return 0.0 if x == "UNCH" else None
    try:
        return float(str(x).replace(",", "").replace("%", "").replace("+", ""))
    except ValueError:
        return None


def quotes(symbols: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(symbols), 20):
        chunk = symbols[i:i + 20]
        data = _get(CNBC_QUOTE.format(s=urllib.parse.quote("|".join(chunk))))
        rows = data["FormattedQuoteResult"]["FormattedQuote"]
        for q in rows:
            if str(q.get("code")) != "0":
                continue
            out[q["symbol"]] = {"nombre": q.get("name"), "precio": _num(q.get("last")), "cambio": _num(q.get("change")),
                                "cambio_pct": _num(q.get("change_pct")), "hora": q.get("last_time") or q.get("last_timedate"),
                                "estado": q.get("curmktstatus")}
    return out


def chile() -> dict:
    j = _get("https://mindicador.cl/api")
    keys = {"dolar": "Dólar observado", "euro": "Euro", "uf": "UF", "utm": "UTM", "tpm": "Tasa de política monetaria",
            "ipc": "IPC mensual", "imacec": "Imacec", "libra_cobre": "Cobre (USD/lb)", "tasa_desempleo": "Desempleo"}
    return {k: {"nombre": v, "valor": j[k]["valor"], "unidad": j[k].get("unidad_medida"), "fecha": j[k].get("fecha")}
            for k, v in keys.items() if k in j}


def snapshot(cfg: dict) -> dict:
    """Arma el bloque 'mercado' del panel. Cada parte falla por separado sin tumbar el resto."""
    out: dict = {"errores": []}
    groups = {k: v for k, v in cfg.items() if isinstance(v, list)}
    syms = sorted({row["cnbc"] for rows in groups.values() for row in rows if row.get("cnbc")})
    try:
        q = quotes(syms)
    except Exception as e:
        q = {}
        out["errores"].append(f"CNBC: {type(e).__name__}")
    for g, rows in groups.items():
        out[g] = [{**row, **q.get(row.get("cnbc"), {})} for row in rows]
    try:
        out["chile"] = chile()
    except Exception as e:
        out["chile"] = {}
        out["errores"].append(f"mindicador: {type(e).__name__}")
    out["macro"] = {row["id"]: q.get(row["cnbc"], {}) for rows in groups.values() for row in rows if row.get("id")}
    return out
