"""Lectura de precio como la hace un trader de mesa: giros (swings), estructura, niveles y rangos diarios.

Funciones puras y deterministas sobre listas de velas cerradas. Las usan los analistas para escribir
su tesis (sesgo, niveles clave, escenarios e invalidación). Nada de esto abre operaciones: la única
que abre es la estrategia validada con backtest.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import indicators as ta
from .data import Candle

DAY_MS = 86_400_000


def fmt(x: float) -> str:
    """Número con formato español (2.949,24). Copia de agents.base.n para no crear una importación circular."""
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@dataclass
class Swing:
    i: int          # índice de la vela del giro
    price: float
    kind: str       # "H" máximo, "L" mínimo


def swings(h: list[float], l: list[float], left: int = 3, right: int = 3) -> list[Swing]:
    """Giros confirmados: un máximo con `left` velas más bajas antes y `right` después (igual para mínimos).
    Las últimas `right` velas no pueden confirmar giro (así no se repinta)."""
    out: list[Swing] = []
    for i in range(left, len(h) - right):
        wh, wl = h[i - left: i + right + 1], l[i - left: i + right + 1]
        if h[i] == max(wh) and h[i] > max(h[i - left: i]):
            out.append(Swing(i, h[i], "H"))
        if l[i] == min(wl) and l[i] < min(l[i - left: i]):
            out.append(Swing(i, l[i], "L"))
    return out


def structure(sw: list[Swing], close: float) -> dict:
    """Estructura con los dos últimos máximos y mínimos de giro.
    Máximos y mínimos crecientes = alcista; decrecientes = bajista; lo demás = rango o transición.
    Además marca la ruptura de estructura (el cierre supera el último giro en contra)."""
    hs, ls = [s for s in sw if s.kind == "H"], [s for s in sw if s.kind == "L"]
    if len(hs) < 2 or len(ls) < 2:
        return {"estado": "sin datos", "dir": 0, "ruptura": None, "max": hs[-1].price if hs else None, "min": ls[-1].price if ls else None}
    h1, h2, l1, l2 = hs[-2].price, hs[-1].price, ls[-2].price, ls[-1].price
    if h2 > h1 and l2 > l1:
        estado, d = "alcista (máximos y mínimos crecientes)", 1
    elif h2 < h1 and l2 < l1:
        estado, d = "bajista (máximos y mínimos decrecientes)", -1
    elif h2 < h1 and l2 > l1:
        estado, d = "en compresión (triángulo: máximos más bajos y mínimos más altos)", 0
    else:
        estado, d = "en expansión o transición (sin secuencia limpia)", 0
    ruptura = None
    if close > h2:
        ruptura = "cambio de carácter alcista" if d == -1 else "ruptura alcista de estructura"
        d = 1 if d >= 0 else 0
    elif close < l2:
        ruptura = "cambio de carácter bajista" if d == 1 else "ruptura bajista de estructura"
        d = -1 if d <= 0 else 0
    return {"estado": estado, "dir": d, "ruptura": ruptura, "max": h2, "min": l2, "max_prev": h1, "min_prev": l1}


def daily(candles: list[Candle]) -> list[dict]:
    """Agrupa velas intradía por día UTC: apertura, máximo, mínimo, cierre."""
    days: list[dict] = []
    for k in candles:
        d = k.t // DAY_MS
        if days and days[-1]["d"] == d:
            x = days[-1]
            x["h"], x["l"], x["c"] = max(x["h"], k.h), min(x["l"], k.l), k.c
        else:
            days.append({"d": d, "o": k.o, "h": k.h, "l": k.l, "c": k.c})
    return days


def levels(candles: list[Candle], atr: float, max_swings: int = 40) -> list[dict]:
    """Soportes y resistencias: giros de la temporalidad de contexto, máximo y mínimo del día anterior,
    apertura del día y punto pivote clásico. Los niveles a menos de 0,3 ATR se juntan en una zona;
    la fuerza es cuántas referencias coinciden ahí."""
    if not candles or not atr or math.isnan(atr):
        return []
    h, l = [k.h for k in candles], [k.l for k in candles]
    raw = [(s.price, "giro " + ("máximo" if s.kind == "H" else "mínimo")) for s in swings(h, l)[-max_swings:]]
    dd = daily(candles)
    if len(dd) >= 2:
        p = dd[-2]
        piv = (p["h"] + p["l"] + p["c"]) / 3
        raw += [(p["h"], "máximo de ayer"), (p["l"], "mínimo de ayer"), (dd[-1]["o"], "apertura del día"), (piv, "pivote diario")]
    if len(dd) >= 6:
        wk = dd[-6:-1]
        raw += [(max(x["h"] for x in wk), "máximo de 5 días"), (min(x["l"] for x in wk), "mínimo de 5 días")]
    raw.sort()
    zones: list[dict] = []
    for price, src in raw:
        if zones and price - zones[-1]["hasta"] <= 0.3 * atr:
            z = zones[-1]
            z["hasta"], z["fuentes"] = price, z["fuentes"] + [src]
        else:
            zones.append({"desde": price, "hasta": price, "fuentes": [src]})
    for z in zones:
        z["precio"] = (z["desde"] + z["hasta"]) / 2
        z["fuerza"] = len(z["fuentes"])
    return zones


def nearest(zones: list[dict], price: float, atr: float) -> tuple[dict | None, dict | None]:
    """Resistencia más cercana sobre el precio y soporte más cercano bajo él (se ignora lo que está a menos
    de 0,15 ATR: es donde está el precio ahora)."""
    above = [z for z in zones if z["precio"] > price + 0.15 * atr]
    below = [z for z in zones if z["precio"] < price - 0.15 * atr]
    return (min(above, key=lambda z: z["precio"]) if above else None,
            max(below, key=lambda z: z["precio"]) if below else None)


def describe(z: dict | None) -> str:
    if not z:
        return "sin referencia cercana"
    fu = ", ".join(dict.fromkeys(z["fuentes"]))
    return f"{fmt(z['precio'])} ({fu})"


def adr(candles: list[Candle], days: int = 10) -> dict:
    """Rango diario medio de los últimos días completos y cuánto ya recorrió el día actual."""
    dd = daily(candles)
    full = dd[-days - 1:-1]
    if len(full) < 3:
        return {}
    avg = sum(x["h"] - x["l"] for x in full) / len(full)
    today = dd[-1]["h"] - dd[-1]["l"]
    return {"adr": avg, "rango_hoy": today, "consumido_pct": 100 * today / avg if avg else math.nan}


def divergence(price_h: list[float], price_l: list[float], osc: list[float], lookback: int = 60) -> dict | None:
    """Divergencia clásica entre precio y oscilador en los dos últimos giros dentro de `lookback` velas.
    Bajista: el precio hace un máximo más alto y el RSI uno más bajo. Alcista: al revés en los mínimos."""
    n = len(price_h)
    sw = [s for s in swings(price_h, price_l, 3, 2) if s.i >= n - lookback]
    hs, ls = [s for s in sw if s.kind == "H"], [s for s in sw if s.kind == "L"]
    out = None
    if len(hs) >= 2:
        a, b = hs[-2], hs[-1]
        if b.price > a.price and not math.isnan(osc[a.i]) and osc[b.i] < osc[a.i] - 2:
            out = {"tipo": "bajista", "i": b.i, "osc_prev": osc[a.i], "osc": osc[b.i], "velas_atras": n - 1 - b.i}
    if len(ls) >= 2:
        a, b = ls[-2], ls[-1]
        if b.price < a.price and not math.isnan(osc[a.i]) and osc[b.i] > osc[a.i] + 2:
            cand = {"tipo": "alcista", "i": b.i, "osc_prev": osc[a.i], "osc": osc[b.i], "velas_atras": n - 1 - b.i}
            if out is None or cand["i"] > out["i"]:
                out = cand
    return out


def percentile_rank(series: list[float], value: float) -> float:
    vals = [x for x in series if not math.isnan(x)]
    if not vals or math.isnan(value):
        return math.nan
    return 100 * sum(1 for x in vals if x <= value) / len(vals)


def bb_width(c: list[float], n: int = 20, mult: float = 2.0) -> list[float]:
    mid, sd = ta.sma(c, n), ta.stdev(c, n)
    return [2 * mult * s / m * 100 if m and not math.isnan(m) else math.nan for m, s in zip(mid, sd)]
