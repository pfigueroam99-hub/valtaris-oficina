"""Analista fundamental: lee los motores macro del activo y el tono de los titulares.

Es contexto: da un sesgo (alcista, bajista o neutral) que sube o baja la confianza,
pero nunca abre operaciones. Reglas fijas por perfil de activo.
"""
from __future__ import annotations

from .base import Agent, Market, COMPRAR, VENDER, NADA
from ..news import score

KEYWORDS = {
    "oro": (["sube", "alza", "récord", "record", "máximo", "refugio", "recorte de tasas", "compras de bancos centrales",
             "tensión", "guerra", "rises", "rally", "surge", "record high", "safe haven", "rate cut"],
            ["cae", "caída", "desplome", "pierde", "retrocede", "mínimo", "dólar se fortalece", "alza de tasas",
             "falls", "drops", "slides", "slump", "rate hike"]),
    "petroleo": (["sube", "alza", "recorte", "sanciones", "tensión", "interrupción", "ataque", "inventarios caen",
                  "rises", "rally", "output cut", "supply disruption", "draw"],
                 ["cae", "caída", "desplome", "pierde", "inventarios suben", "aumento de producción", "exceso de oferta",
                  "demanda débil", "falls", "drops", "glut", "surplus", "build"]),
    "cripto": (["sube", "alza", "récord", "aprobación", "entradas", "etf", "rises", "rally", "surge", "inflows"],
               ["cae", "caída", "desplome", "hackeo", "salidas", "regulación", "liquidaciones", "falls", "drops", "hack", "outflows"]),
}


def _chg(m: Market, key: str, field: str = "cambio_pct"):
    v = (m.macro.get(key) or {}).get(field)
    return None if v is None else float(v)


class Fundamental(Agent):
    key = "fundamental"
    name = "Fundamental"
    role = "Contexto · dólar, tasas, riesgo y noticias"
    kind = "contexto"
    defaults = {"perfil": "oro"}

    def analyze(self, m: Market):
        perfil = m.asset.get("perfil", self.params["perfil"])
        pts, notes = 0, []

        def add(v: int, txt: str):
            nonlocal pts
            pts += v
            notes.append(("▲ " if v > 0 else "▼ " if v < 0 else "• ") + txt)

        dxy = _chg(m, "dxy")
        if dxy is not None:
            if dxy <= -0.15:
                add(1, f"el dólar (DXY) cae {dxy:+.2f}%, lo que suele favorecer a las materias primas")
            elif dxy >= 0.15:
                add(-1, f"el dólar (DXY) sube {dxy:+.2f}%, lo que suele pesar sobre las materias primas")
            else:
                add(0, f"dólar estable ({dxy:+.2f}%)")
        if perfil == "oro":
            y = _chg(m, "us10y", "cambio")
            if y is not None:
                if y <= -0.03:
                    add(1, f"la tasa a 10 años de EE. UU. baja {y * 100:+.0f} pb (el oro no paga interés y gana atractivo)")
                elif y >= 0.03:
                    add(-1, f"la tasa a 10 años sube {y * 100:+.0f} pb (resta atractivo al oro)")
            vix = (m.macro.get("vix") or {}).get("precio")
            if vix is not None:
                if vix >= 22:
                    add(1, f"VIX en {vix:.1f}: hay miedo y se busca refugio")
                elif vix <= 14:
                    add(-1, f"VIX en {vix:.1f}: mercado tranquilo, menos demanda de refugio")
        else:
            idx = "nasdaq" if perfil == "cripto" else "spx"
            r = _chg(m, idx)
            if r is not None:
                if r >= 0.5:
                    add(1, f"apetito por riesgo: {'Nasdaq' if idx == 'nasdaq' else 'S&P 500'} {r:+.2f}%")
                elif r <= -0.5:
                    add(-1, f"aversión al riesgo: {'Nasdaq' if idx == 'nasdaq' else 'S&P 500'} {r:+.2f}%")
        bull, bear = KEYWORDS.get(perfil, KEYWORDS["oro"])
        tone, _ = score(m.news, bull, bear)
        if m.news:
            if tone >= 2:
                add(1, f"titulares mayormente alcistas ({tone:+d})")
            elif tone <= -2:
                add(-1, f"titulares mayormente bajistas ({tone:+d})")
            else:
                add(0, f"titulares mixtos ({tone:+d})")
        d = 1 if pts >= 2 else -1 if pts <= -2 else 0
        head = {1: "Sesgo fundamental alcista", -1: "Sesgo fundamental bajista", 0: "Sin sesgo fundamental claro"}[d]
        why = f"{head} (puntaje {pts:+d}): " + "; ".join(n[2:] for n in notes) + "." if notes else "Sin datos macro disponibles."
        return self.opinion(COMPRAR if d == 1 else VENDER if d == -1 else NADA, why, direction=d,
                            metrics={"puntaje": pts, "tono_noticias": tone}, extra={"factores": notes})
