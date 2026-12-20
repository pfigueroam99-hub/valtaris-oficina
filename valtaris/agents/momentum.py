"""Analista de momentum (temporalidad principal).

Decisión (sin cambios, es la que pesa en la confianza): RSI 14 en extremo (bajo 35 o sobre 65) confirmado
por el giro del histograma MACD.

Lectura de mesa (solo informa): régimen del RSI (en tendencia alcista el RSI vive entre 40 y 80, en bajista
entre 20 y 60), divergencias entre precio y RSI en los últimos giros, posición del MACD respecto de cero
(quién controla el impulso) y cuántas velas lleva el histograma acelerando o frenando.
"""
from __future__ import annotations

import math

from .. import indicators as ta
from .. import estructura as es
from .base import tesis, Agent, Market, COMPRAR, VENDER, NADA


def _streak(hist: list[float]) -> int:
    """Velas seguidas con el histograma subiendo (+) o bajando (−)."""
    s = 0
    for i in range(len(hist) - 1, 0, -1):
        if math.isnan(hist[i - 1]):
            break
        ch = hist[i] - hist[i - 1]
        if s >= 0 and ch > 0:
            s += 1
        elif s <= 0 and ch < 0:
            s -= 1
        else:
            break
    return s


class Momentum(Agent):
    key = "momentum"
    name = "Momentum"
    role = "Contexto · RSI 14, MACD, divergencias y régimen"
    kind = "contexto"
    defaults = {"rsi_low": 35.0, "rsi_high": 65.0, "sl_atr": 1.5, "rr": 1.5, "regimen_velas": 50}

    def analyze(self, m: Market):
        p, k = self.params, m.main
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        rs = ta.rsi(c)
        r, hist, A, C = rs[-1], ta.macd_hist(c), ta.atr(h, l, c)[-1], c[-1]
        H, Hp = hist[-1], hist[-2]
        macd_line = [a - b for a, b in zip(ta.ema(c, 12), ta.ema(c, 26))][-1]

        # --- Lectura de mesa ---
        win = [x for x in rs[-p["regimen_velas"]:] if not math.isnan(x)]
        lo, hi = (min(win), max(win)) if win else (math.nan, math.nan)
        if lo >= 38:
            reg, rd = f"régimen alcista: en {p['regimen_velas']} velas el RSI no bajó de {lo:.0f} (los compradores defienden los retrocesos)", 1
        elif hi <= 62:
            reg, rd = f"régimen bajista: en {p['regimen_velas']} velas el RSI no superó {hi:.0f} (los rebotes se venden)", -1
        else:
            reg, rd = f"régimen mixto: el RSI osciló entre {lo:.0f} y {hi:.0f}", 0
        dv = es.divergence(h, l, rs)
        dv_txt = (f"divergencia {dv['tipo']} hace {dv['velas_atras']} velas: el precio marcó un "
                  f"{'mínimo más bajo' if dv['tipo'] == 'alcista' else 'máximo más alto'} pero el RSI no lo acompañó "
                  f"({dv['osc_prev']:.0f} → {dv['osc']:.0f}); el impulso se agota") if dv else "sin divergencias en los últimos giros"
        stk = _streak(hist)
        ctrl = "compradores" if macd_line > 0 else "vendedores"
        lectura = [
            f"RSI {r:.1f}: {reg}.",
            f"{dv_txt[0].upper() + dv_txt[1:]}.",
            f"MACD {'sobre' if macd_line > 0 else 'bajo'} cero (impulso de fondo de los {ctrl}); el histograma lleva "
            f"{abs(stk)} vela{'s' if abs(stk) != 1 else ''} {'acelerando' if stk > 0 else 'frenando' if stk < 0 else 'sin cambio'}.",
        ]
        bias = (dv and (1 if dv["tipo"] == "alcista" else -1)) or rd
        sesgo = {1: "Impulso alcista", -1: "Impulso bajista", 0: "Impulso neutral"}[bias]
        esc = []
        if dv:
            esc.append(f"La divergencia {dv['tipo']} se confirma si el histograma MACD cruza "
                       f"{'sobre' if dv['tipo'] == 'alcista' else 'bajo'} cero; sin eso es solo una advertencia.")
        if rd == 1:
            esc.append("En régimen alcista, un RSI cerca de 40 es zona de compra de retroceso, no de venta.")
        elif rd == -1:
            esc.append("En régimen bajista, un RSI cerca de 60 es zona de venta de rebote, no de compra.")
        inval = ("Un RSI que rompa 38 a la baja termina el régimen alcista." if rd == 1 else
                 "Un RSI que supere 62 termina el régimen bajista." if rd == -1 else None)
        metrics = {"rsi": r, "macd_hist": H, "macd_hist_prev": Hp, "rsi_min_regimen": lo, "rsi_max_regimen": hi,
                   "racha_histograma": stk}
        extra = {"tesis": tesis(sesgo, lectura, None, esc, inval), "divergencia": dv}
        tail = " " + lectura[1] if dv else ""

        if r < p["rsi_low"] and H > Hp:
            sl = C - p["sl_atr"] * A
            return self.opinion(COMPRAR, f"RSI {r:.1f} en zona baja y el MACD gira al alza.{tail}",
                                entry=C, sl=sl, tp=C + p["rr"] * (C - sl), direction=1, metrics=metrics, extra=extra)
        if r > p["rsi_high"] and H < Hp:
            sl = C + p["sl_atr"] * A
            return self.opinion(VENDER, f"RSI {r:.1f} en zona alta y el MACD gira a la baja.{tail}",
                                entry=C, sl=sl, tp=C - p["rr"] * (sl - C), direction=-1, metrics=metrics, extra=extra)
        d = 1 if r < 45 and H > Hp else -1 if r > 55 and H < Hp else 0
        return self.opinion(NADA, f"RSI {r:.1f} sin extremo confirmado por el MACD; {reg}.{tail}", direction=d,
                            metrics=metrics, extra=extra)
