"""Estrategia principal: reversión a la media con Bollinger 20 / 3σ en 15m.

Entrada: la vela CIERRA fuera de la banda y ADX(14) < 25 (mercado en rango).
Stop: 1,5 × ATR(14). Salida: cierre de vuelta en la media. Igual que el Pine de alertas.
"""
from __future__ import annotations

import math

from .. import indicators as ta
from .base import n, Agent, Market, COMPRAR, VENDER, NADA, MANTENER, CERRAR


class Bollinger(Agent):
    key = "bollinger"
    name = "Bollinger 3σ"
    role = "Estrategia principal · con backtest"
    kind = "principal"
    defaults = {"bb_len": 20, "bb_mult": 3.0, "atr_len": 14, "atr_mult": 1.5, "adx_len": 14, "adx_max": 25.0}

    def analyze(self, m: Market):
        p = self.params
        k = m.main
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        mid, sd = ta.sma(c, p["bb_len"]), ta.stdev(c, p["bb_len"])
        up = [a + p["bb_mult"] * b for a, b in zip(mid, sd)]
        lo = [a - p["bb_mult"] * b for a, b in zip(mid, sd)]
        a = ta.atr(h, l, c, p["atr_len"])
        adx = ta.adx(h, l, c, p["adx_len"])[0]

        # Recorre las velas como el indicador Pine para saber si hay una posición teórica abierta.
        side, stop, entry, event = 0, math.nan, math.nan, None
        for i in range(len(k)):
            event = None
            if side == 1 and l[i] <= stop:
                side, event = 0, "stop"
            elif side == -1 and h[i] >= stop:
                side, event = 0, "stop"
            if math.isnan(up[i]) or math.isnan(adx[i]) or math.isnan(a[i]):
                continue
            if event is None and side == 1 and c[i] >= mid[i]:
                side, event = 0, "salida"
            elif event is None and side == -1 and c[i] <= mid[i]:
                side, event = 0, "salida"
            elif side == 0 and adx[i] < p["adx_max"] and c[i] < lo[i]:
                side, entry, stop, event = 1, c[i], c[i] - p["atr_mult"] * a[i], "entrada"
            elif side == 0 and adx[i] < p["adx_max"] and c[i] > up[i]:
                side, entry, stop, event = -1, c[i], c[i] + p["atr_mult"] * a[i], "entrada"

        C, M, A, X = c[-1], mid[-1], a[-1], adx[-1]
        metrics = {"banda_sup": up[-1], "media": M, "banda_inf": lo[-1], "adx": X, "atr": A}
        extra = {"atr": A, "bands": {"up": up[-96:], "mid": mid[-96:], "lo": lo[-96:], "close": c[-96:]}}
        kw = dict(metrics=metrics, extra=extra)

        if event == "entrada":
            buy = side == 1
            return self.opinion(
                COMPRAR if buy else VENDER,
                f"La vela cerró {'bajo la banda inferior' if buy else 'sobre la banda superior'} ({n(C)}) "
                f"con ADX {X:.1f} < {p['adx_max']:.0f}: mercado en rango, se espera vuelta a la media.",
                entry=C, sl=stop, tp=M, direction=side, signal=True, **kw)
        if event == "salida":
            return self.opinion(CERRAR, f"El precio volvió a la media ({n(M)}). Si tienes la posición abierta en XTB, ciérrala.", **kw)
        if event == "stop":
            return self.opinion(CERRAR, "El stop teórico se tocó en la última vela. Comprueba en XTB que la posición se cerró.", **kw)
        if side != 0:
            return self.opinion(
                MANTENER,
                f"Hay una {'compra' if side == 1 else 'venta'} abierta desde {n(entry)}. Mantener hasta que cierre en la media "
                f"({n(M)}) o toque el stop ({n(stop)}). No abrir otra.",
                entry=entry, sl=stop, tp=M, direction=side, **kw)
        if X >= p["adx_max"]:
            why = f"ADX {X:.1f} ≥ {p['adx_max']:.0f}: hay tendencia fuerte y la reversión es peligrosa. Sin señal."
        else:
            why = (f"El precio está dentro de las bandas: a {(up[-1] - C) / A:.1f} ATR de la superior y "
                   f"{(C - lo[-1]) / A:.1f} ATR de la inferior. Sin señal.")
        return self.opinion(NADA, why, **kw)
