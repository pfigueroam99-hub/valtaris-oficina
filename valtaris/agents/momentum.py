"""Agente de contexto: momentum con RSI 14 y giro del histograma MACD."""
from __future__ import annotations

from .. import indicators as ta
from .base import Agent, Market, COMPRAR, VENDER, NADA


class Momentum(Agent):
    key = "momentum"
    name = "Momentum"
    role = "Contexto · RSI 14 + MACD"
    kind = "contexto"
    defaults = {"rsi_low": 35.0, "rsi_high": 65.0, "sl_atr": 1.5, "rr": 1.5}

    def analyze(self, m: Market):
        p, k = self.params, m.main
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        r, hist, A, C = ta.rsi(c)[-1], ta.macd_hist(c), ta.atr(h, l, c)[-1], c[-1]
        H, Hp = hist[-1], hist[-2]
        metrics = {"rsi": r, "macd_hist": H, "macd_hist_prev": Hp}
        if r < p["rsi_low"] and H > Hp:
            sl = C - p["sl_atr"] * A
            return self.opinion(COMPRAR, f"RSI {r:.1f} en zona baja y el MACD gira al alza.",
                                entry=C, sl=sl, tp=C + p["rr"] * (C - sl), direction=1, metrics=metrics)
        if r > p["rsi_high"] and H < Hp:
            sl = C + p["sl_atr"] * A
            return self.opinion(VENDER, f"RSI {r:.1f} en zona alta y el MACD gira a la baja.",
                                entry=C, sl=sl, tp=C - p["rr"] * (sl - C), direction=-1, metrics=metrics)
        d = 1 if r < 45 and H > Hp else -1 if r > 55 and H < Hp else 0
        return self.opinion(NADA, f"RSI {r:.1f} sin extremo confirmado por el MACD.", direction=d, metrics=metrics)
