"""Backtest de la estrategia principal (Bollinger 3σ) sobre unos 90 días de velas de 15 m.

Mismas reglas que el agente: entra al cierre fuera de banda con ADX < 25, stop 1,5 ATR,
sale al cierre en la media. Resta el coste (spread) de ida y vuelta. Resultados en R
(1 R = lo que se arriesga hasta el stop), así no depende del capital.
"""
from __future__ import annotations

import math

from . import indicators as ta
from .agents.bollinger import Bollinger

MIN_TRADES, MIN_PF = 15, 1.2


def run(candles, cost_pct: float, params: dict | None = None) -> dict:
    p = {**Bollinger.defaults, **(params or {})}
    c, h, l = [x.c for x in candles], [x.h for x in candles], [x.l for x in candles]
    mid, sd = ta.sma(c, p["bb_len"]), ta.stdev(c, p["bb_len"])
    a, adx = ta.atr(h, l, c, p["atr_len"]), ta.adx(h, l, c, p["adx_len"])[0]
    trades, side, entry, stop = [], 0, 0.0, 0.0

    def close(exit_px):
        risk = abs(entry - stop)
        gross = (exit_px - entry) * side
        fee = entry * cost_pct / 100
        trades.append((gross - fee) / risk)

    for i in range(len(c)):
        if side == 1 and l[i] <= stop:
            close(stop); side = 0
        elif side == -1 and h[i] >= stop:
            close(stop); side = 0
        if math.isnan(mid[i]) or math.isnan(adx[i]) or math.isnan(a[i]):
            continue
        up, lo = mid[i] + p["bb_mult"] * sd[i], mid[i] - p["bb_mult"] * sd[i]
        if side == 1 and c[i] >= mid[i]:
            close(c[i]); side = 0
        elif side == -1 and c[i] <= mid[i]:
            close(c[i]); side = 0
        elif side == 0 and adx[i] < p["adx_max"] and (c[i] < lo or c[i] > up):
            side = 1 if c[i] < lo else -1
            entry, stop = c[i], c[i] - side * p["atr_mult"] * a[i]
    wins = [t for t in trades if t > 0]
    loss = [t for t in trades if t <= 0]
    eq, peak, dd = 0.0, 0.0, 0.0
    for t in trades:
        eq += t
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    pf = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else (math.inf if wins else 0.0)
    days = (candles[-1].t - candles[0].t) / 86_400_000 if candles else 0
    ok = len(trades) >= MIN_TRADES and pf >= MIN_PF
    return {"dias": round(days, 1), "operaciones": len(trades), "aciertos_pct": 100 * len(wins) / len(trades) if trades else 0,
            "profit_factor": None if math.isinf(pf) else pf, "resultado_r": sum(trades), "media_r": sum(trades) / len(trades) if trades else 0,
            "max_caida_r": dd, "coste_pct": cost_pct, "validada": ok,
            "veredicto": (f"Validada: {len(trades)} operaciones, profit factor {pf:.2f}." if ok else
                          f"No validada: {len(trades)} operaciones y profit factor {pf:.2f} "
                          f"(se exigen ≥{MIN_TRADES} y ≥{MIN_PF}). Solo observación.")}
