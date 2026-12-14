"""Analista de sesiones: en qué horario conviene operar cada activo.

Con las velas de 15 m de los últimos ~90 días (las mismas del backtest diario) mide, por sesión:
  - cuánto se mueve el precio (rango medio de la vela, en % del precio): liquidez y volatilidad;
  - cómo le fue a la estrategia principal (Bollinger) con las entradas de esa sesión: operaciones, aciertos y R.

Sesiones en hora UTC (fijas; con el horario de verano se corren una hora):
  Asia 00–07 · Londres 07–12 · Londres + Nueva York 12–16 · Nueva York 16–21 · Cierre 21–24.
Recomienda las sesiones con resultado positivo y suficientes operaciones, y marca las que conviene evitar.
Es informativo: no bloquea señales (todavía no hay suficientes operaciones por sesión para exigirlo).
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import evaluacion

SESIONES = [("asia", "Asia", 0, 7), ("londres", "Londres", 7, 12), ("solape", "Londres + Nueva York", 12, 16),
            ("nuevayork", "Nueva York", 16, 21), ("cierre", "Cierre / pausa", 21, 24)]
MIN_OPS = 5
CL = ZoneInfo("America/Santiago")


def sesion_de(ms: int) -> str:
    h = datetime.fromtimestamp(ms / 1000, timezone.utc).hour
    return next(k for k, _, a, b in SESIONES if a <= h < b)


def horario_chile(a: int, b: int, ref_ms: int | None = None) -> str:
    """Convierte horas UTC a hora de Chile para la fecha de referencia (considera el horario de verano)."""
    ref = datetime.fromtimestamp((ref_ms or 0) / 1000, timezone.utc) if ref_ms else datetime.now(timezone.utc)
    off = ref.astimezone(CL).utcoffset().total_seconds() / 3600
    f = lambda h: f"{int((h + off) % 24):02d}:00"
    return f"{f(a)}–{f(b)}"


def analizar(candles, cost_pct: float, params: dict | None = None, now_ms: int | None = None) -> dict:
    rows = {k: {"id": k, "nombre": nom, "utc": f"{a:02d}–{b:02d}", "chile": horario_chile(a, b, now_ms),
                "velas": 0, "rango_pct": 0.0, "r": [], } for k, nom, a, b in SESIONES}
    for k in candles:
        if k.c <= 0:
            continue
        r = rows[sesion_de(k.t)]
        r["velas"] += 1
        r["rango_pct"] += 100 * (k.h - k.l) / k.c
    trades = evaluacion.simulate(evaluacion.Series(candles), cost_pct, params) if len(candles) > 200 else []
    for t in trades:
        rows[sesion_de(t["t_in"])]["r"].append(t["r"])
    out = []
    for r in rows.values():
        rs = r.pop("r")
        wins = [x for x in rs if x > 0]
        r["rango_pct"] = r["rango_pct"] / r["velas"] if r["velas"] else None
        r.update(operaciones=len(rs), aciertos_pct=100 * len(wins) / len(rs) if rs else None,
                 resultado_r=sum(rs), media_r=sum(rs) / len(rs) if rs else None)
        out.append(r)
    rangos = [r["rango_pct"] for r in out if r["rango_pct"]]
    top = max(rangos) if rangos else None
    for r in out:
        r["actividad"] = round(100 * r["rango_pct"] / top) if top and r["rango_pct"] else 0
        if r["operaciones"] >= MIN_OPS and r["media_r"] > 0:
            r["veredicto"] = "conviene"
        elif r["operaciones"] >= MIN_OPS and r["media_r"] < 0:
            r["veredicto"] = "evitar"
        else:
            r["veredicto"] = "pocos datos"
    buenas = [r for r in out if r["veredicto"] == "conviene"]
    malas = [r for r in out if r["veredicto"] == "evitar"]
    activa = max(out, key=lambda r: r["rango_pct"] or 0)
    if buenas:
        mejor = max(buenas, key=lambda r: r["resultado_r"])
        texto = (f"Mejor horario para la reversión: {mejor['nombre']} ({mejor['chile']} hora Chile), "
                 f"{mejor['operaciones']} operaciones con {mejor['resultado_r']:+.1f} R en 90 días.".replace(".", ",", 1))
    else:
        texto = "Todavía no hay una sesión con resultado positivo y operaciones suficientes."
    if malas:
        texto += " Evitar: " + ", ".join(f"{r['nombre']} ({r['chile']})" for r in malas) + "."
    texto += f" Más movimiento: {activa['nombre']} ({activa['chile']})."
    return {"sesiones": out, "texto": texto, "operaciones": len(trades),
            "conviene": [r["id"] for r in buenas], "evitar": [r["id"] for r in malas]}
