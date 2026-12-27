"""Consenso determinista. Solo la estrategia principal abre operaciones; el resto ajusta la confianza."""
from __future__ import annotations

from .agents.base import Opinion, COMPRAR, VENDER, MANTENER, CERRAR, PRECAUCION
from .risk import BLOQUEADO

NO_OPERAR = "NO OPERAR"


def decide(principal: Opinion, others: list[Opinion], risk: Opinion, validation: dict | None = None) -> dict:
    ctx = [o for o in others if o.kind == "contexto"]
    caution = any(o.rec == PRECAUCION for o in others)
    lv = {"entry": principal.entry, "sl": principal.sl, "tp": principal.tp}
    if validation is not None and not validation.get("validada") and principal.rec in (COMPRAR, VENDER, MANTENER, CERRAR):
        what = {COMPRAR: "señal técnica de compra", VENDER: "señal técnica de venta",
                MANTENER: "una posición teórica abierta", CERRAR: "una salida teórica"}[principal.rec]
        return {"decision": NO_OPERAR, "observacion": principal.rec if principal.signal else None,
                "why": f"Hay {what}, pero la estrategia no está validada en este activo. {validation.get('veredicto', '')}",
                "confianza": None, **(lv if principal.signal else {}), "direction": principal.direction}
    if principal.rec == CERRAR:
        return {"decision": CERRAR, "why": principal.why, "confianza": None}
    if principal.rec == MANTENER:
        return {"decision": MANTENER, "why": principal.why, "confianza": None, **lv, "direction": principal.direction}
    if not principal.signal:
        hints = [f"{o.name} dice {o.rec.lower()}" for o in ctx if o.rec in (COMPRAR, VENDER)]
        why = "La estrategia principal no tiene señal. " + principal.why
        if hints:
            why += f" ({', '.join(hints)}: solo contexto, sin backtest, no abre operaciones.)"
        return {"decision": NO_OPERAR, "why": why, "confianza": None}
    if risk.rec == BLOQUEADO:
        return {"decision": NO_OPERAR, "why": f"Hay señal de {principal.rec.lower()}, pero Riesgo la bloquea: {risk.why}",
                "confianza": None, **lv}
    d = principal.direction
    against = [o.name.lower() for o in ctx if o.direction == -d]
    conf = "alta" if not against else "media" if len(against) == 1 else "baja"
    why = f"{principal.why} {risk.why} Confianza {conf}"
    why += f" ({' y '.join(against)} en contra)." if against else "."
    if caution:
        why += " Ojo con la volatilidad."
    return {"decision": principal.rec, "why": why, "confianza": conf, **lv, "direction": d, "size": risk.metrics or None}
