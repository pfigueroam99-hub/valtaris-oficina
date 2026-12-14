"""Informe COT de la CFTC: cómo están posicionados los especuladores grandes en los futuros de EE. UU.

Fuente pública y gratis: publicreporting.cftc.gov (informe "Legacy", solo futuros). Sale cada viernes
con datos del martes. Se usa la posición neta de los "no comerciales" (fondos y especuladores grandes):
  - neto = compras − ventas, y neto como % del interés abierto.
  - índice COT (0 a 100): dónde está el neto de hoy entre el mínimo y el máximo de los últimos 3 años.
    Sobre 90 = especuladores muy cargados a compras (posición "llena"); bajo 10 = muy cargados a ventas.
Los extremos suelen anticipar giros, pero es un dato semanal y lento: sirve de contexto, nunca abre operaciones.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
ANIOS = 3


def _get(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.loads(r.read())


def fetch(code: str, years: int = ANIOS) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=365 * years + 14)).strftime("%Y-%m-%d")
    q = {
        "$select": "report_date_as_yyyy_mm_dd,market_and_exchange_names,open_interest_all,"
                   "noncomm_positions_long_all,noncomm_positions_short_all,comm_positions_long_all,comm_positions_short_all",
        "$where": f"cftc_contract_market_code='{code}' AND report_date_as_yyyy_mm_dd >= '{since}'",
        "$order": "report_date_as_yyyy_mm_dd", "$limit": "1000",
    }
    return _get(URL + "?" + urllib.parse.urlencode(q))


def summarize(rows: list[dict]) -> dict | None:
    pts = []
    for r in rows:
        try:
            lo, sh, oi = float(r["noncomm_positions_long_all"]), float(r["noncomm_positions_short_all"]), float(r["open_interest_all"])
            cl, cs = float(r.get("comm_positions_long_all") or 0), float(r.get("comm_positions_short_all") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        pts.append({"fecha": r["report_date_as_yyyy_mm_dd"][:10], "neto": lo - sh, "neto_pct_oi": 100 * (lo - sh) / oi if oi else 0.0,
                    "comerciales_neto": cl - cs})
    if len(pts) < 10:
        return None
    nets = [p["neto"] for p in pts]
    lo, hi = min(nets), max(nets)
    last, prev = pts[-1], pts[-2]
    idx = 100 * (last["neto"] - lo) / (hi - lo) if hi > lo else 50.0
    return {"mercado": rows[-1].get("market_and_exchange_names"), "fecha": last["fecha"], "neto": last["neto"],
            "neto_pct_oi": last["neto_pct_oi"], "cambio_semana": last["neto"] - prev["neto"], "indice_cot": idx,
            "comerciales_neto": last["comerciales_neto"], "semanas": len(pts),
            "serie": [{"fecha": p["fecha"], "neto": p["neto"]} for p in pts[-52:]]}


def snapshot(assets: list[dict], cache: dict, now_ms: int, every_h: float = 12) -> dict:
    """Actualiza el COT de cada activo como mucho cada `every_h` horas (el informe es semanal)."""
    out = dict(cache)
    for a in assets:
        code = a.get("cot")
        if not code:
            continue
        old = cache.get(a["id"])
        if old and now_ms - old.get("calculado_ms", 0) < every_h * 3_600_000:
            continue
        try:
            s = summarize(fetch(code))
            if s:
                out[a["id"]] = {**s, "codigo": code, "calculado_ms": now_ms}
        except Exception as e:  # la CFTC a veces responde lento: se mantiene el dato anterior
            print(f"[aviso] COT {a['id']}: {type(e).__name__}: {e}")
    return out
