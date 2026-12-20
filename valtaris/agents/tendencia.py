"""Analista de tendencia y estructura (temporalidad mayor).

Decisión (sin cambios, es la que pesa en la confianza): precio sobre EMA 50 y EMA 50 sobre EMA 200 en 1 h
con ADX ≥ 20 = tendencia firme; al revés para bajista.

Lectura de mesa (solo informa): alineación de 4 h, 1 h y 15 m, pendiente de la EMA 50, fuerza direccional
(+DI/−DI), estructura de giros (máximos y mínimos), soportes y resistencias, si el precio está estirado
lejos de su media y el plan: dónde tendría sentido operar a favor y qué invalida la lectura.
"""
from __future__ import annotations

import math

from .. import indicators as ta
from .. import estructura as es
from ..data import resample
from .base import n, tesis, Agent, Market, COMPRAR, VENDER, NADA


def _align(c: list[float], fast: int, slow: int) -> int:
    if len(c) < slow + 2:
        return 0
    f, s = ta.ema(c, fast)[-1], ta.ema(c, slow)[-1]
    if math.isnan(s):
        return 0
    return 1 if c[-1] > f > s else -1 if c[-1] < f < s else 0


WORD = {1: "alcista", -1: "bajista", 0: "neutral"}


class Tendencia(Agent):
    key = "tendencia"
    name = "Tendencia"
    role = "Contexto · tendencia multi-temporalidad, estructura y niveles"
    kind = "contexto"
    defaults = {"fast": 50, "slow": 200, "adx_min": 20.0, "sl_atr": 2.0, "rr": 2.0, "extendido_atr": 2.5}

    def analyze(self, m: Market):
        p, k = self.params, m.candles[m.ctx_tf]
        c, h, l = [x.c for x in k], [x.h for x in k], [x.l for x in k]
        e1s, e2 = ta.ema(c, p["fast"]), ta.ema(c, p["slow"])[-1]
        e1 = e1s[-1]
        adx, pdi, mdi = ta.adx(h, l, c)
        X, A, price = adx[-1], ta.atr(h, l, c)[-1], m.price
        metrics = {f"ema{p['fast']}": e1, f"ema{p['slow']}": e2, "adx": X, "temporalidad": m.ctx_tf}
        if math.isnan(e2):
            return self.opinion(NADA, f"Faltan velas de {m.ctx_tf} para la EMA {p['slow']}.", metrics=metrics)
        up, dn = price > e1 > e2, price < e1 < e2
        d = 1 if up else -1 if dn else 0
        firm = bool(d and X >= p["adx_min"])

        # --- Lectura de mesa ---
        big = m.ctx_tf not in ("4h", "1d")   # 4 h solo aporta si el contexto es más corto
        tf4 = _align([x.c for x in resample(k, 240)], 20, 50) if big else 0
        tf15 = _align([x.c for x in m.main], 20, 50)
        al = ({"4 h": tf4} if big else {}) | {m.ctx_tf: d, m.tf: tf15}
        same = [t for t, v in al.items() if v == d and d]
        slope = (e1 - e1s[-11]) / A if len(e1s) > 11 and not math.isnan(e1s[-11]) and A else 0.0
        ext = (price - e1) / A if A else 0.0
        st = es.structure(es.swings(h, l), c[-1])
        zones = es.levels(k, A)
        res, sup = es.nearest(zones, price, A)
        metrics.update({"alineacion_4h": tf4, "alineacion_15m": tf15, "pendiente_ema50_atr": slope,
                        "distancia_ema50_atr": ext, "di_mas": pdi[-1], "di_menos": mdi[-1]})

        if d and len(same) == len(al):
            mtf = f"todas las temporalidades ({', '.join(al)}) están alineadas {WORD[d]}s"
        else:
            mtf = "alineación: " + ", ".join(f"{t} {WORD[v]}" for t, v in al.items())
        dom = "compradores" if pdi[-1] > mdi[-1] else "vendedores"
        lectura = [
            f"Estructura de {m.ctx_tf} {st['estado']}" + (f"; última vela con {st['ruptura']}" if st["ruptura"] else "") + ".",
            f"{mtf[0].upper() + mtf[1:]}.",
            f"EMA {p['fast']} con pendiente {slope:+.1f} ATR en 10 velas; dominan los {dom} (+DI {pdi[-1]:.0f} / −DI {mdi[-1]:.0f}), ADX {X:.0f}.",
            f"Precio a {ext:+.1f} ATR de la EMA {p['fast']}" + (": estirado, no se persigue; mejor esperar retroceso." if abs(ext) >= p["extendido_atr"]
                                                                else ": en zona de valor." if abs(ext) <= 1 else "."),
            f"Resistencia {es.describe(res)}; soporte {es.describe(sup)}.",
        ]
        niveles = [("Resistencia", res and res["precio"]), ("Soporte", sup and sup["precio"]),
                   (f"EMA {p['fast']} {m.ctx_tf}", e1), (f"EMA {p['slow']} {m.ctx_tf}", e2)]
        if d == 1:
            esc = [f"A favor: comprar retrocesos hacia {n(sup['precio']) if sup else n(e1)} o la EMA {p['fast']} ({n(e1)}) con vela de rechazo; "
                   f"objetivo {n(res['precio']) if res else 'nuevos máximos'}.",
                   f"Alerta: un cierre de {m.ctx_tf} bajo {n(st['min'])} (último mínimo de giro) rompe la estructura alcista." if st.get("min") else None]
            inval = f"Cierre de {m.ctx_tf} bajo la EMA {p['slow']} ({n(e2)})."
        elif d == -1:
            esc = [f"A favor: vender rebotes hacia {n(res['precio']) if res else n(e1)} o la EMA {p['fast']} ({n(e1)}) con vela de rechazo; "
                   f"objetivo {n(sup['precio']) if sup else 'nuevos mínimos'}.",
                   f"Alerta: un cierre de {m.ctx_tf} sobre {n(st['max'])} (último máximo de giro) rompe la estructura bajista." if st.get("max") else None]
            inval = f"Cierre de {m.ctx_tf} sobre la EMA {p['slow']} ({n(e2)})."
        else:
            caja = (f"rango entre {n(sup['precio'])} y {n(res['precio'])}" if sup and res else
                    f"techo en {n(res['precio'])}, sin soporte cercano" if res else
                    f"piso en {n(sup['precio'])}, sin resistencia cercana" if sup else "sin niveles cercanos")
            esc = [f"Sin tendencia que seguir: {caja}.",
                   f"Un cierre de {m.ctx_tf} fuera del rango con ADX subiendo sería el primer aviso de tendencia nueva."]
            inval = None
        sesgo = (f"{WORD[d].capitalize()} {'firme' if firm else 'débil'}" if d else "Lateral")
        t = tesis(sesgo, lectura, niveles, esc, inval)
        extra = {"tesis": t}

        if firm:
            sl = price - d * p["sl_atr"] * A
            tp = price + d * p["rr"] * abs(price - sl)
            return self.opinion(
                COMPRAR if d == 1 else VENDER,
                f"Tendencia {'alcista' if d == 1 else 'bajista'} en {m.ctx_tf}: precio {'sobre' if d == 1 else 'bajo'} EMA{p['fast']} "
                f"y EMA{p['fast']} {'sobre' if d == 1 else 'bajo'} EMA{p['slow']}, ADX {X:.1f}. " + " ".join(lectura[:2]),
                entry=price, sl=sl, tp=tp, direction=d, metrics=metrics, extra=extra)
        why = (f"Sesgo {'alcista' if d == 1 else 'bajista'} pero débil (ADX {X:.1f} < {p['adx_min']:.0f})." if d
               else "Medias cruzadas o precio entre ellas: sin tendencia clara.")
        return self.opinion(NADA, why + " " + " ".join(lectura[:2]), direction=d, metrics=metrics, extra=extra)
