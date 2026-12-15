"""Agente de riesgo: calcula el tamaño y aplica las reglas de la cuenta.

El servidor no ve tu cuenta de XTB (no hay API), así que aquí solo se calcula el tamaño
con el capital de config.toml. El límite diario y las posiciones abiertas los revisa
el panel con lo que tú escribas, y te los recuerda cada aviso de Telegram.
"""
from __future__ import annotations

import math

from .agents.base import n, Opinion, OK, VETO

BLOQUEADO = "BLOQUEADO"


def size(entry: float, sl: float, account: dict, asset: dict) -> dict:
    dist = abs(entry - sl)
    capital = account["capital_usd"]
    # USDCLP y USDJPY cotizan en pesos o yenes: la ganancia por unidad se pasa a dólares dividiendo por el precio.
    conv = 1 / entry if asset.get("moneda_precio", "USD") != "USD" else 1.0
    q_risk = capital * account["riesgo_pct"] / 100 / (dist * conv)
    q_cap = capital * account["tope_pct"] / 100 / (entry * conv)
    q = min(q_risk, q_cap)
    per_lot = asset.get("unidades_por_lote", 1)
    lots = math.floor(q / per_lot * 100) / 100
    units = lots * per_lot
    return {"lotes": lots, "unidades": units, "nocional_usd": units * entry * conv, "riesgo_usd": units * dist * conv,
            "riesgo_pct_real": 100 * units * dist * conv / capital if capital else 0, "limitado_por_tope": q_cap < q_risk,
            "distancia_stop": dist}


def evaluate(principal: Opinion, filters: list[Opinion], account: dict, asset: dict) -> Opinion:
    base = dict(agent="riesgo", name="Riesgo", role="Reglas de la cuenta · tamaño", kind="riesgo")
    blocks = [f"{f.name} vetó la entrada: {f.why}" for f in filters if f.rec == VETO]
    if account["riesgo_pct"] > 1:
        blocks.append("El riesgo por operación supera el 1%: bájalo en config.toml.")
    if not principal.signal:
        rec = BLOQUEADO if blocks else OK
        return Opinion(rec=rec, why=" ".join(blocks) or "Reglas en orden. Esperando señal de la estrategia principal.", **base)
    if account.get("capital_usd", 0) <= 0:
        why = " ".join(blocks) if blocks else "Señal dentro de las reglas. Calcula los lotes en el panel con tu capital."
        return Opinion(rec=BLOQUEADO if blocks else OK, why=why, **base)
    s = size(principal.entry, principal.sl, account, asset)
    if s["lotes"] < asset.get("lote_min", 0.01):
        blocks.append(f"El tamaño correcto ({s['lotes']:.2f} lotes) queda bajo el mínimo de XTB ({asset.get('lote_min')}). "
                      "Con este capital no se puede respetar el riesgo: no entres.")
    why = " ".join(blocks) if blocks else (
        f"Abre {s['lotes']:.2f} lotes (unos {n(s['nocional_usd'])} USD). Si salta el stop pierdes unos "
        f"{n(s['riesgo_usd'])} USD ({s['riesgo_pct_real']:.2f}% del capital)."
        + (f" Limitado por el tope del {account['tope_pct']}% del capital." if s["limitado_por_tope"] else ""))
    return Opinion(rec=BLOQUEADO if blocks else OK, why=why, metrics=s, **base)
