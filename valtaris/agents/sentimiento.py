"""Analista de sentimiento: posicionamiento de los especuladores grandes según el informe COT de la CFTC.

Es contexto: no abre operaciones. Solo marca dirección en los extremos, y al revés de la masa
(si todos ya compraron, queda poca gente para seguir comprando):
  - índice COT ≥ 90: especuladores muy comprados → sesgo bajista (riesgo de corrección).
  - índice COT ≤ 10: especuladores muy vendidos  → sesgo alcista (riesgo de rebote).
En el medio, describe la posición y su cambio semanal sin dar dirección.
"""
from __future__ import annotations

from .base import Agent, Market, COMPRAR, VENDER, NADA


def _k(x: float) -> str:
    return f"{x / 1000:+,.1f} mil".replace(",", "X").replace(".", ",").replace("X", ".")


class Sentimiento(Agent):
    key = "sentimiento"
    name = "Sentimiento (COT)"
    role = "Contexto · posición de fondos y especuladores en futuros"
    kind = "contexto"
    defaults = {"extremo_alto": 90.0, "extremo_bajo": 10.0}

    def analyze(self, m: Market):
        c = m.sentiment
        if not c:
            return self.opinion(NADA, "Este activo no tiene informe COT de la CFTC (o no respondió). Sin dato de posicionamiento.")
        p, idx = self.params, c["indice_cot"]
        metrics = {"indice_cot": idx, "neto_contratos": c["neto"], "neto_pct_oi": c["neto_pct_oi"], "cambio_semana": c["cambio_semana"]}
        base = (f"Los especuladores grandes tienen un neto de {_k(c['neto'])} contratos ({c['neto_pct_oi']:+.1f}% del interés abierto), "
                f"{'subiendo' if c['cambio_semana'] > 0 else 'bajando'} {_k(abs(c['cambio_semana']))[1:]} en la semana. "
                f"Índice COT {idx:.0f}/100 frente a los últimos 3 años (informe del {c['fecha']}).")
        if idx >= p["extremo_alto"]:
            return self.opinion(VENDER, base + " Posición muy llena de compras: si se dan vuelta, el precio puede corregir. "
                                "Sesgo bajista como contexto.", direction=-1, metrics=metrics, extra={"serie": c.get("serie", [])})
        if idx <= p["extremo_bajo"]:
            return self.opinion(COMPRAR, base + " Posición muy cargada a ventas: hay espacio para un rebote. "
                                "Sesgo alcista como contexto.", direction=1, metrics=metrics, extra={"serie": c.get("serie", [])})
        return self.opinion(NADA, base + " Sin extremo: no inclina la balanza.", metrics=metrics, extra={"serie": c.get("serie", [])})
