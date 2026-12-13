"""Filtro: compara la volatilidad actual con la habitual y revisa que los datos estén al día."""
from __future__ import annotations

from .. import indicators as ta
from ..data import TF_SECONDS
from .base import Agent, Market, OK, PRECAUCION, VETO


class Volatilidad(Agent):
    key = "volatilidad"
    name = "Volatilidad"
    role = "Filtro · ATR actual vs habitual"
    kind = "filtro"
    defaults = {"caution": 1.6, "veto": 2.2, "lookback": 200}

    def analyze(self, m: Market):
        p, k = self.params, m.main
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        pct = [100 * a / b for a, b in zip(ta.atr(h, l, c), c)]
        now, usual = pct[-1], ta.median(pct[-p["lookback"]:])
        ratio = now / usual
        age_min = (m.now_ms - k[-1].ct) / 60000
        metrics = {"atr_pct": now, "atr_pct_habitual": usual, "ratio": ratio, "antiguedad_min": age_min}
        if age_min > TF_SECONDS[m.tf] / 60 * 2 + 5:
            return self.opinion(VETO, f"Los datos tienen {age_min:.0f} minutos: están desfasados. No operes hasta que se actualicen.", metrics=metrics)
        if ratio > p["veto"]:
            return self.opinion(VETO, f"Volatilidad {ratio:.1f} veces la habitual (posible noticia). El spread se abre y el stop salta fácil.", metrics=metrics)
        if ratio > p["caution"]:
            return self.opinion(PRECAUCION, f"Volatilidad {ratio:.1f} veces la habitual. Revisa el spread en xStation antes de entrar.", metrics=metrics)
        return self.opinion(OK, f"Volatilidad normal ({ratio:.1f} veces la habitual).", metrics=metrics)
