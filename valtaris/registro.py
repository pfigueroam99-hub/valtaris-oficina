"""Registro de la demo (forward test): anota cada señal de la estrategia principal y la sigue hasta su salida.

Cada pasada (cada 15 min):
  1. Si Bollinger da una entrada nueva, se anota con su precio, stop y si era operable
     ("validada") o solo de observación (activo sin validar o bloqueada por riesgo).
  2. Las señales abiertas se siguen vela a vela con las mismas reglas del backtest:
     sale en el stop si el mínimo/máximo lo toca, o al cierre cuando vuelve a la media de Bollinger.
  3. Se resume todo por semana y por activo, en R y en % de la cuenta (R × riesgo por operación).

Así se compara lo que dijo el backtest con lo que pasa de verdad, sin tocar nada a mano.
Los precios son los de la fuente (CNBC/Binance); en el bróker pueden diferir un poco por el spread.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from . import indicators as ta

MAX_SENALES = 3000


def record(signals: list[dict], res: dict, principal: dict, cost_pct: float) -> bool:
    """Anota la señal nueva de este activo, si la hay. Devuelve True si agregó una."""
    if not principal.get("signal") or principal.get("entry") is None or principal.get("sl") is None:
        return False
    key = f"{res['id']}@{res['vela_cerrada_ms']}"
    if any(s["id"] == key for s in signals):
        return False
    c = res["consenso"]
    signals.append({
        "id": key, "activo": res["id"], "lado": 1 if principal["rec"] == "COMPRAR" else -1,
        "fecha_ms": res["vela_cerrada_ms"], "entrada": principal["entry"], "stop": principal["sl"],
        "objetivo_inicial": principal.get("tp"), "coste_pct": cost_pct,
        "validada": c["decision"] in ("COMPRAR", "VENDER"), "decision": c["decision"], "confianza": c.get("confianza"),
        "estado": "abierta",
    })
    return True


def operada(signals: list[dict], asset_id: str, salida_ms: int) -> bool:
    """¿La salida de esta vela es de una entrada que la mesa aprobó? (update() ya la cerró en esta pasada.)"""
    return any(s["activo"] == asset_id and s.get("validada") and (s["estado"] == "abierta" or s.get("salida_ms", 0) >= salida_ms)
               for s in signals)


def update(signals: list[dict], asset_id: str, candles, bb_len: int = 20) -> None:
    """Sigue las señales abiertas de un activo con sus velas de 15 m cerradas."""
    open_ = [s for s in signals if s["activo"] == asset_id and s["estado"] == "abierta"]
    if not open_ or not candles:
        return
    mid = ta.sma([k.c for k in candles], bb_len)
    for s in open_:
        # Velas que abrieron después de la entrada. Si la operación lleva días abierta y las primeras velas ya no
        # están, no pasa nada: en pasadas anteriores se revisaron y no tocaron el stop ni la media.
        after = [i for i, k in enumerate(candles) if k.t >= s["fecha_ms"]]
        for i in after:
            k = candles[i]
            if (s["lado"] == 1 and k.l <= s["stop"]) or (s["lado"] == -1 and k.h >= s["stop"]):
                _close(s, s["stop"], k.ct + 1, "stop")
                break
            if not math.isnan(mid[i]) and ((s["lado"] == 1 and k.c >= mid[i]) or (s["lado"] == -1 and k.c <= mid[i])):
                _close(s, k.c, k.ct + 1, "vuelta a la media")
                break
        else:
            k = candles[-1]
            s["precio_actual"] = k.c
            s["r_abierta"] = _r(s, k.c)


def _r(s: dict, px: float) -> float:
    risk = abs(s["entrada"] - s["stop"]) or 1e-12
    return ((px - s["entrada"]) * s["lado"] - s["entrada"] * s.get("coste_pct", 0) / 100) / risk


def _close(s: dict, px: float, when_ms: int, why: str) -> None:
    s.update(estado="cerrada", salida=px, salida_ms=when_ms, motivo_salida=why, r=_r(s, px))
    s.pop("precio_actual", None)
    s.pop("r_abierta", None)


def _summary(rows: list[dict], riesgo_pct: float) -> dict:
    rs = [s["r"] for s in rows]
    wins, loss = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    pf = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else None
    return {"operaciones": len(rs), "ganadas": len(wins), "aciertos_pct": 100 * len(wins) / len(rs) if rs else None,
            "resultado_r": sum(rs), "profit_factor": pf, "cuenta_pct": sum(rs) * riesgo_pct}


def stats(signals: list[dict], riesgo_pct: float, backtest: dict | None = None) -> dict:
    closed = [s for s in signals if s["estado"] == "cerrada" and s.get("r") is not None]
    weeks: dict[str, list] = {}
    for s in closed:
        y, w, _ = datetime.fromtimestamp(s["salida_ms"] / 1000, timezone.utc).isocalendar()
        weeks.setdefault(f"{y}-S{w:02d}", []).append(s)
    by_asset: dict[str, list] = {}
    for s in closed:
        by_asset.setdefault(s["activo"], []).append(s)
    out = {
        "riesgo_pct": riesgo_pct,
        "abiertas": [s for s in signals if s["estado"] == "abierta"],
        "todas": _summary(closed, riesgo_pct),
        "validadas": _summary([s for s in closed if s["validada"]], riesgo_pct),
        "observacion": _summary([s for s in closed if not s["validada"]], riesgo_pct),
        "por_semana": [{"semana": k, **_summary(v, riesgo_pct), "validadas": _summary([s for s in v if s["validada"]], riesgo_pct)}
                       for k, v in sorted(weeks.items(), reverse=True)],
        "por_activo": [],
    }
    for k, v in sorted(by_asset.items()):
        row = {"activo": k, **_summary(v, riesgo_pct)}
        bt = (backtest or {}).get(k) or {}
        if bt.get("media_r") is not None:
            row["backtest_media_r"] = bt["media_r"]   # lo que "prometía" el backtest de 90 días, por operación
        out["por_activo"].append(row)
    return out
