"""Analista de sentimiento: posicionamiento de los especuladores grandes según el informe COT de la CFTC.

Es contexto: no abre operaciones. Solo marca dirección en los extremos, y al revés de la masa
(si todos ya compraron, queda poca gente para seguir comprando):
  - índice COT ≥ 90: especuladores muy comprados → sesgo bajista (riesgo de corrección).
  - índice COT ≤ 10: especuladores muy vendidos  → sesgo alcista (riesgo de rebote).
En el medio, describe la posición y su cambio semanal sin dar dirección.
"""
from __future__ import annotations

from .base import tesis, Agent, Market, COMPRAR, VENDER, NADA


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
        ch = c["cambio_semana"]
        flujo = ("Los especuladores siguen comprando: el posicionamiento acompaña al alza." if ch > 0 else
                 "Los especuladores están reduciendo compras o sumando ventas." if ch < 0 else "Posición sin cambios en la semana.")
        sesgo = ("Contrario bajista (exceso de compras)" if idx >= p["extremo_alto"] else
                 "Contrario alcista (exceso de ventas)" if idx <= p["extremo_bajo"] else "Sin extremo")
        th = tesis(sesgo, [f"Índice COT {idx:.0f}/100 frente a 3 años.", flujo],
                   None, ["El COT es semanal y lento: sirve para no estar del lado de la masa en los extremos, no para el gatillo."],
                   f"Deja de ser extremo si el índice vuelve entre {p['extremo_bajo']:.0f} y {p['extremo_alto']:.0f}.")
        if idx >= p["extremo_alto"]:
            return self.opinion(VENDER, base + " Posición muy llena de compras: si se dan vuelta, el precio puede corregir. "
                                "Sesgo bajista como contexto.", direction=-1, metrics=metrics, extra={"serie": c.get("serie", []), "tesis": th})
        if idx <= p["extremo_bajo"]:
            return self.opinion(COMPRAR, base + " Posición muy cargada a ventas: hay espacio para un rebote. "
                                "Sesgo alcista como contexto.", direction=1, metrics=metrics, extra={"serie": c.get("serie", []), "tesis": th})
        return self.opinion(NADA, base + " Sin extremo: no inclina la balanza.", metrics=metrics, extra={"serie": c.get("serie", []), "tesis": th})
