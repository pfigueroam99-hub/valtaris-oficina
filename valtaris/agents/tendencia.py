"""Agente de contexto: tendencia en la temporalidad mayor (EMA 50/200 + ADX)."""
from __future__ import annotations

import math

from .. import indicators as ta
from .base import Agent, Market, COMPRAR, VENDER, NADA


class Tendencia(Agent):
    key = "tendencia"
    name = "Tendencia"
    role = "Contexto · EMA 50/200 + ADX en temporalidad mayor"
    kind = "contexto"
    defaults = {"fast": 50, "slow": 200, "adx_min": 20.0, "sl_atr": 2.0, "rr": 2.0}

    def analyze(self, m: Market):
        p, k = self.params, m.candles[m.ctx_tf]
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        e1, e2 = ta.ema(c, p["fast"])[-1], ta.ema(c, p["slow"])[-1]
        X, A, price = ta.adx(h, l, c)[0][-1], ta.atr(h, l, c)[-1], m.price
        metrics = {f"ema{p['fast']}": e1, f"ema{p['slow']}": e2, "adx": X, "temporalidad": m.ctx_tf}
        if math.isnan(e2):
            return self.opinion(NADA, f"Faltan velas de {m.ctx_tf} para la EMA {p['slow']}.", metrics=metrics)
        up, dn = price > e1 > e2, price < e1 < e2
        d = 1 if up else -1 if dn else 0
        if d and X >= p["adx_min"]:
            sl = price - d * p["sl_atr"] * A
            tp = price + d * p["rr"] * abs(price - sl)
            return self.opinion(
                COMPRAR if d == 1 else VENDER,
                f"Tendencia {'alcista' if d == 1 else 'bajista'} en {m.ctx_tf}: precio {'sobre' if d == 1 else 'bajo'} EMA{p['fast']} "
                f"y EMA{p['fast']} {'sobre' if d == 1 else 'bajo'} EMA{p['slow']}, ADX {X:.1f}.",
                entry=price, sl=sl, tp=tp, direction=d, metrics=metrics)
        why = (f"Sesgo {'alcista' if d == 1 else 'bajista'} pero débil (ADX {X:.1f} < {p['adx_min']:.0f})." if d
               else "Medias cruzadas o precio entre ellas: sin tendencia clara.")
        return self.opinion(NADA, why, direction=d, metrics=metrics)
