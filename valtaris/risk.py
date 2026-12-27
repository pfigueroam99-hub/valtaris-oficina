"""Agente de riesgo: aplica las reglas de la cuenta y muestra el tamaño que se operaría en el bróker conectado.

El tamaño y los mínimos son los de IBKR (sección [ibkr] de config.toml, ver valtaris/ibkr.py), que es donde el
ejecutor envía las órdenes. El límite diario y las posiciones abiertas los revisan el comité y el ejecutor.
"""
from __future__ import annotations

from . import ibkr
from .agents.base import n, Opinion, OK, VETO

BLOQUEADO = "BLOQUEADO"


def evaluate(principal: Opinion, filters: list[Opinion], account: dict, asset: dict,
             broker: dict | None = None) -> Opinion:
    base = dict(agent="riesgo", name="Riesgo", role="Reglas de la cuenta · tamaño", kind="riesgo")
    blocks = [f"{f.name} vetó la entrada: {f.why}" for f in filters if f.rec == VETO]
    if account["riesgo_pct"] > 1:
        blocks.append("El riesgo por operación supera el 1%: bájalo en config.toml.")
    if not principal.signal:
        rec = BLOQUEADO if blocks else OK
        return Opinion(rec=rec, why=" ".join(blocks) or "Reglas en orden. Esperando señal de la estrategia principal.", **base)
    sz, motivo = ibkr.dimensionar(asset["id"], principal.entry, principal.sl, broker)
    if motivo:
        blocks.append(f"No se puede operar: {motivo}")
    if blocks:
        return Opinion(rec=BLOQUEADO, why=" ".join(blocks), **base)
    if sz is None:
        return Opinion(rec=OK, why="Señal dentro de las reglas. El ejecutor calcula el tamaño con el precio de IBKR.", **base)
    return Opinion(rec=OK, why=f"IBKR: {sz['cantidad']:g} {sz['simbolo']} (unos {n(sz['nocional_usd'])} USD). Si salta el stop se "
                               f"pierden unos {n(sz['riesgo_usd'])} USD ({sz['riesgo_pct_real']:.2f}% del capital).", metrics=sz, **base)
