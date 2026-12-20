"""Filtro de volatilidad y calidad de datos.

Decisión (sin cambios): VETO si los datos están desfasados o el ATR supera 2,2 veces lo habitual;
PRECAUCION sobre 1,6 veces.

Lectura de mesa (solo informa): percentil del ATR, compresión de Bollinger (squeeze: suele anticipar
expansión), cuánto del rango diario medio ya recorrió el día (si queda poco recorrido, los objetivos
lejanos son poco probables) y el movimiento esperado de la próxima vela de contexto.
"""
from __future__ import annotations

import math

from .. import indicators as ta
from .. import estructura as es
from ..data import TF_SECONDS
from .base import n, tesis, Agent, Market, OK, PRECAUCION, VETO


class Volatilidad(Agent):
    key = "volatilidad"
    name = "Volatilidad"
    role = "Filtro · régimen de volatilidad, rango diario y datos al día"
    kind = "filtro"
    defaults = {"caution": 1.6, "veto": 2.2, "lookback": 200, "squeeze_pct": 15.0}

    def analyze(self, m: Market):
        p, k = self.params, m.main
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        atrs = ta.atr(h, l, c)
        pct = [100 * a / b for a, b in zip(atrs, c)]
        now, usual = pct[-1], ta.median(pct[-p["lookback"]:])
        ratio = now / usual
        age_min = (m.now_ms - k[-1].ct) / 60000
        metrics = {"atr_pct": now, "atr_pct_habitual": usual, "ratio": ratio, "antiguedad_min": age_min}

        # --- Lectura de mesa ---
        atr_rank = es.percentile_rank(pct[-p["lookback"]:], now)
        bw = es.bb_width(c)
        bw_rank = es.percentile_rank(bw[-p["lookback"]:], bw[-1])
        ctx = m.candles.get(m.ctx_tf) or k
        rng = es.adr(ctx)
        cc = [x.c for x in ctx]
        a_ctx = ta.atr([x.h for x in ctx], [x.l for x in ctx], cc)[-1]
        lectura = [f"ATR en el percentil {atr_rank:.0f} de las últimas {p['lookback']} velas de {m.tf}."]
        esc = []
        if bw_rank <= p["squeeze_pct"]:
            lectura.append(f"Bollinger comprimido (ancho en percentil {bw_rank:.0f}): squeeze. Tras una compresión suele venir "
                           "una expansión fuerte; la reversión a la media pierde ventaja si el precio rompe con fuerza.")
            esc.append("Si una vela rompe el rango de la compresión con cuerpo amplio, tratarlo como inicio de movimiento, no como exceso.")
        elif bw_rank >= 85:
            lectura.append(f"Bandas muy abiertas (percentil {bw_rank:.0f}): el mercado ya está en expansión; suelen seguir días de calma.")
        if rng:
            cons = rng["consumido_pct"]
            lectura.append(f"El día ya recorrió {cons:.0f}% de su rango diario medio de 10 días ({n(rng['adr'])})."
                           + (" Queda poco recorrido: objetivos lejanos son poco probables hoy." if cons >= 90 else
                              " Hay espacio para moverse." if cons <= 50 else ""))
            metrics.update({"rango_diario_medio": rng["adr"], "rango_consumido_pct": cons})
        if not math.isnan(a_ctx):
            lectura.append(f"Movimiento esperado en la próxima vela de {m.ctx_tf}: ±{n(a_ctx)} ({100 * a_ctx / cc[-1]:.2f}%).")
        metrics.update({"atr_percentil": atr_rank, "ancho_bb_percentil": bw_rank})
        regime = ("Volatilidad baja" if atr_rank <= 25 else "Volatilidad alta" if atr_rank >= 75 else "Volatilidad normal")
        t = lambda inval=None: {"tesis": tesis(regime, lectura, None, esc, inval)}

        if age_min > TF_SECONDS[m.tf] / 60 * 2 + 5:
            return self.opinion(VETO, f"Los datos tienen {age_min:.0f} minutos: están desfasados. No operes hasta que se actualicen.",
                                metrics=metrics, extra=t("Datos al día otra vez."))
        if ratio > p["veto"]:
            return self.opinion(VETO, f"Volatilidad {ratio:.1f} veces la habitual (posible noticia). El spread se abre y el stop salta fácil.",
                                metrics=metrics, extra=t(f"Volver bajo {p['veto']:.1f} veces lo habitual."))
        if ratio > p["caution"]:
            return self.opinion(PRECAUCION, f"Volatilidad {ratio:.1f} veces la habitual. Revisa el spread en xStation antes de entrar.",
                                metrics=metrics, extra=t())
        return self.opinion(OK, f"Volatilidad normal ({ratio:.1f} veces la habitual). " + lectura[0], metrics=metrics, extra=t())
