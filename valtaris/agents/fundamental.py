"""Analista fundamental: lee los motores macro del activo y el tono de los titulares.

Es contexto: da un sesgo (alcista, bajista o neutral) que sube o baja la confianza,
pero nunca abre operaciones. Reglas fijas por perfil de activo.
"""
from __future__ import annotations

from .base import tesis, Agent, Market, COMPRAR, VENDER, NADA
from ..news import score

KEYWORDS = {
    "usdclp": (["dólar sube", "alza del dólar", "peso chileno cae", "peso se deprecia", "cobre cae", "dólar se dispara", "dólar al alza"],
               ["dólar cae", "baja del dólar", "peso se aprecia", "peso chileno sube", "cobre sube", "dólar a la baja", "dólar retrocede"]),
    "indice": (["sube", "alza", "récord", "máximos", "rally", "gains", "record high", "rebound", "rebota"],
               ["cae", "caída", "desplome", "pierde", "selloff", "falls", "drops", "slump", "tumble"]),
    "metal": None,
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


KEYWORDS["metal"] = KEYWORDS["oro"]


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
        if perfil == "usdclp":
            if dxy is not None:
                if dxy >= 0.15:
                    add(1, f"el dólar global (DXY) sube {dxy:+.2f}%, suele arrastrar al dólar en Chile")
                elif dxy <= -0.15:
                    add(-1, f"el dólar global (DXY) cae {dxy:+.2f}%")
                else:
                    add(0, f"dólar global estable ({dxy:+.2f}%)")
            cu = _chg(m, "cobre")
            if cu is not None:
                if cu <= -0.5:
                    add(1, f"el cobre cae {cu:+.2f}%: menos dólares entrando a Chile, peso más débil")
                elif cu >= 0.5:
                    add(-1, f"el cobre sube {cu:+.2f}%: favorece al peso chileno")
            vix = (m.macro.get("vix") or {}).get("precio")
            if vix is not None and vix >= 22:
                add(1, f"VIX en {vix:.1f}: con miedo, los emergentes como el peso suelen caer")
            dxy = None  # ya usado
        elif perfil == "indice":
            vix = (m.macro.get("vix") or {}).get("precio")
            if vix is not None:
                if vix >= 22:
                    add(-1, f"VIX en {vix:.1f}: hay miedo en el mercado de acciones")
                elif vix <= 15:
                    add(1, f"VIX en {vix:.1f}: mercado tranquilo, favorece a las acciones")
            y = _chg(m, "us10y", "cambio")
            if y is not None:
                if y >= 0.05:
                    add(-1, f"la tasa a 10 años sube {y * 100:+.0f} pb, presiona a las acciones")
                elif y <= -0.05:
                    add(1, f"la tasa a 10 años baja {y * 100:+.0f} pb, ayuda a las acciones")
            dxy = None
        if dxy is not None:
            if dxy <= -0.15:
                add(1, f"el dólar (DXY) cae {dxy:+.2f}%, lo que suele favorecer a las materias primas")
            elif dxy >= 0.15:
                add(-1, f"el dólar (DXY) sube {dxy:+.2f}%, lo que suele pesar sobre las materias primas")
            else:
                add(0, f"dólar estable ({dxy:+.2f}%)")
        if perfil in ("oro", "metal"):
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
        elif perfil in ("cripto", "petroleo"):
            idx = "nasdaq" if perfil == "cripto" else "spx"
            r = _chg(m, idx)
            if r is not None:
                if r >= 0.5:
                    add(1, f"apetito por riesgo: {'Nasdaq' if idx == 'nasdaq' else 'S&P 500'} {r:+.2f}%")
                elif r <= -0.5:
                    add(-1, f"aversión al riesgo: {'Nasdaq' if idx == 'nasdaq' else 'S&P 500'} {r:+.2f}%")
        bull, bear = KEYWORDS.get(perfil) or KEYWORDS["oro"]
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
                            metrics={"puntaje": pts, "tono_noticias": tone},
                            extra={"factores": notes, "tesis": self._tesis(perfil, d, pts, notes)})

    @staticmethod
    def _tesis(perfil: str, d: int, pts: int, notes: list[str]) -> dict:
        a_favor = [x[2:] for x in notes if x.startswith("▲")]
        en_contra = [x[2:] for x in notes if x.startswith("▼")]
        lectura = ([f"Empujan al alza: {'; '.join(a_favor)}."] if a_favor else []) + \
                  ([f"Empujan a la baja: {'; '.join(en_contra)}."] if en_contra else [])
        if not lectura:
            lectura = ["Los motores macro del día no se mueven lo suficiente para inclinar la balanza."]
        vigilar = {"oro": "dólar (DXY), tasa real a 10 años de EE. UU. y datos de la Fed",
                   "metal": "dólar (DXY), tasas de EE. UU. y demanda industrial (China)",
                   "petroleo": "inventarios EIA del miércoles, OPEP+ y apetito por riesgo",
                   "indice": "tasa a 10 años, VIX y resultados de empresas grandes",
                   "usdclp": "cobre, DXY y el diferencial de tasas Chile–EE. UU.",
                   "cripto": "Nasdaq, flujos de ETF y regulación"}.get(perfil, "dólar, tasas y apetito por riesgo")
        esc = [("Viento a favor de compras: las caídas técnicas tienen respaldo macro." if d == 1 else
                "Viento a favor de ventas: los rebotes técnicos van contra el macro." if d == -1 else
                "Sin viento macro: manda la técnica."),
               f"Qué vigilar: {vigilar}."]
        return tesis({1: "Macro alcista", -1: "Macro bajista", 0: "Macro neutral"}[d] + f" (puntaje {pts:+d})", lectura, None, esc,
                     "El sesgo se recalcula cada 15 minutos: un giro del dólar o de las tasas lo cambia.")
