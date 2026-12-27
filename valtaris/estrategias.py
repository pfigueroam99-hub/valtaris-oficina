"""Estrategias nuevas por activo (seguidora de tendencia y ruptura), en velas de 1 hora.

Se prueban con años de historia (las mismas velas que usa la evaluación larga) y SOLO se adoptan
en un activo si pasan todas estas pruebas, con el coste (spread) de ese activo:
  1. Al menos 30 operaciones y profit factor ≥ 1,2 en todo el período.
  2. Fuera de muestra: en el último 30% del período (que no se usó para nada) profit factor ≥ 1,1 con ≥ 10 operaciones.
  3. La mitad de los años o más en positivo.
  4. Robustez: con parámetros vecinos (más cortos y más largos) al menos 2 de cada 3 variantes siguen
     con profit factor ≥ 1. Si solo gana con una combinación exacta, es suerte y no se adopta.
  5. Walk-forward por etapas (la misma prueba que las estrategias por perfil, desde el 15-12-2026): se eligen los
     parámetros con 24 meses, se prueban en los 6 meses siguientes que no se usaron, y así se avanza por todo el
     período. Lo que sale de esas etapas debe sumar ≥ 30 operaciones, profit factor ≥ 1,2 y resultado positivo.
     Sin esta prueba aprobada la estrategia queda en solo observación (ver operable()).

Los parámetros son los clásicos de cada estrategia y no se ajustan al activo (así no se "acomodan" al pasado).
Una estrategia adoptada genera señales en vivo (ver run.py) con aviso por Telegram, pasa por el comité de
riesgo y queda anotada en docs/data/senales_estrategias.json para medir su resultado real.
"""
from __future__ import annotations

import itertools
import math
from datetime import datetime, timezone

from . import indicators as ta
from .data import resample
from .evaluacion import by_year, stats

MIN_OPS, MIN_PF = 30, 1.2
WF_ENTRENO_MESES, WF_PRUEBA_MESES, WF_MIN_OPS, WF_MIN_PF = 24, 6, 30, 1.2
MIN_OPS_OOS, MIN_PF_OOS = 10, 1.1
OOS_FRAC = 0.30

ESTRATEGIAS = {
    "ruptura": {
        "nombre": "Ruptura (Donchian)",
        "descripcion": "Compra cuando la vela de 1 h cierra sobre el máximo de las últimas 20 horas, a favor de la media de 200 "
                       "(vende al revés). Stop 2 ATR. Sale cuando cierra bajo el mínimo de las últimas 10 horas (sigue la tendencia).",
        "defaults": {"n_in": 20, "n_out": 10, "atr_mult": 2.0, "ema": 200},
        "vecinos": {"n_in": [15, 20, 30], "n_out": [7, 10, 15], "atr_mult": [1.5, 2.0, 3.0]},
    },
    "tendencia": {
        "nombre": "Seguidora de tendencia (retroceso a la EMA)",
        "descripcion": "Con EMA 50 sobre EMA 200 y ADX > 20, compra cuando el precio retrocede bajo la EMA 20 y vuelve a cerrar sobre ella "
                       "(vende al revés). Stop 2 ATR. Sale con stop móvil de 3 ATR desde el mejor cierre o si cierra bajo la EMA 50.",
        "defaults": {"fast": 20, "mid": 50, "slow": 200, "adx_min": 20.0, "atr_mult": 2.0, "trail": 3.0},
        "vecinos": {"fast": [10, 20, 30], "adx_min": [15.0, 20.0, 25.0], "trail": [2.0, 3.0, 4.0]},
    },
}


def to_1h(candles_15m):
    return resample(candles_15m, 60)


def simulate(candles, kind: str, cost_pct: float, params: dict | None = None):
    """Recorre velas de 1 h. Devuelve (operaciones cerradas, posición abierta o None)."""
    p = {**ESTRATEGIAS[kind]["defaults"], **(params or {})}
    o_, h, l, c = [k.o for k in candles], [k.h for k in candles], [k.l for k in candles], [k.c for k in candles]
    t = [k.t for k in candles]
    atr = ta.atr(h, l, c, 14)
    trades, pos = [], None

    def close(i, px, why):
        nonlocal pos
        risk = abs(pos["entrada"] - pos["stop"]) or 1e-12
        r = ((px - pos["entrada"]) * pos["lado"] - pos["entrada"] * cost_pct / 100) / risk
        trades.append({"t_in": pos["t_in"], "t_out": t[i] + 3_600_000, "lado": pos["lado"], "entrada": pos["entrada"],
                       "stop": pos["stop"], "salida": px, "r": r, "motivo": why})
        pos = None

    if kind == "ruptura":
        ema = ta.ema(c, p["ema"])
        n_in, n_out = int(p["n_in"]), int(p["n_out"])
        for i in range(len(c)):
            if pos:
                if pos["lado"] == 1 and l[i] <= pos["stop"]:
                    close(i, min(pos["stop"], o_[i]), "stop"); continue
                if pos["lado"] == -1 and h[i] >= pos["stop"]:
                    close(i, max(pos["stop"], o_[i]), "stop"); continue
            if i < max(n_in, n_out) or math.isnan(atr[i]) or math.isnan(ema[i]):
                continue
            if pos:
                lo_out, hi_out = min(l[i - n_out:i]), max(h[i - n_out:i])
                if pos["lado"] == 1 and c[i] < lo_out:
                    close(i, c[i], f"cierre bajo el mínimo de {n_out} h")
                elif pos["lado"] == -1 and c[i] > hi_out:
                    close(i, c[i], f"cierre sobre el máximo de {n_out} h")
                continue
            hh, ll = max(h[i - n_in:i]), min(l[i - n_in:i])
            side = 1 if c[i] > hh and c[i] > ema[i] else -1 if c[i] < ll and c[i] < ema[i] else 0
            if side:
                pos = {"lado": side, "entrada": c[i], "stop": c[i] - side * p["atr_mult"] * atr[i], "t_in": t[i] + 3_600_000}
    elif kind == "tendencia":
        ef, em, es = ta.ema(c, int(p["fast"])), ta.ema(c, int(p["mid"])), ta.ema(c, int(p["slow"]))
        adx = ta.adx(h, l, c, 14)[0]
        for i in range(len(c)):
            if pos:
                if pos["lado"] == 1 and l[i] <= pos["stop"]:
                    close(i, min(pos["stop"], o_[i]), "stop"); continue
                if pos["lado"] == -1 and h[i] >= pos["stop"]:
                    close(i, max(pos["stop"], o_[i]), "stop"); continue
            if i < 1 or any(math.isnan(x) for x in (atr[i], es[i], adx[i], ef[i - 1])):
                continue
            if pos:
                pos["mejor"] = max(pos["mejor"], c[i]) if pos["lado"] == 1 else min(pos["mejor"], c[i])
                if pos["lado"] == 1 and (c[i] < pos["mejor"] - p["trail"] * atr[i] or c[i] < em[i]):
                    close(i, c[i], "stop móvil o cierre bajo la EMA 50")
                elif pos["lado"] == -1 and (c[i] > pos["mejor"] + p["trail"] * atr[i] or c[i] > em[i]):
                    close(i, c[i], "stop móvil o cierre sobre la EMA 50")
                continue
            if adx[i] <= p["adx_min"]:
                continue
            if em[i] > es[i] and c[i - 1] < ef[i - 1] and c[i] > ef[i] and c[i] > em[i]:
                side = 1
            elif em[i] < es[i] and c[i - 1] > ef[i - 1] and c[i] < ef[i] and c[i] < em[i]:
                side = -1
            else:
                continue
            pos = {"lado": side, "entrada": c[i], "stop": c[i] - side * p["atr_mult"] * atr[i], "t_in": t[i] + 3_600_000,
                   "mejor": c[i]}
    else:
        raise ValueError(f"estrategia desconocida: {kind}")
    return trades, pos


def _pf(st: dict) -> float:
    return st["profit_factor"] if st["profit_factor"] is not None else (9.99 if st["resultado_r"] > 0 else 0.0)


def evaluar(candles_15m, kind: str, cost_pct: float, params: dict | None = None, min_pf: float | None = None) -> dict:
    """Prueba completa de una estrategia en un activo. Devuelve métricas, veredicto y si se adopta.
    `min_pf`: profit factor exigido en todo el período y en el walk-forward (por defecto MIN_PF = 1,2). Se puede bajar
    por activo en config.toml (min_pf_estrategias); la prueba fuera de muestra (≥ 1,1) y las demás no cambian."""
    k1 = to_1h(candles_15m)
    trades, _ = simulate(k1, kind, cost_pct, params)
    st, years = stats(trades), by_year(trades)
    cut = k1[int(len(k1) * (1 - OOS_FRAC))].t if k1 else 0
    oos = stats([x for x in trades if x["t_in"] >= cut])
    ins = stats([x for x in trades if x["t_in"] < cut])
    base = {**ESTRATEGIAS[kind]["defaults"], **(params or {})}
    vec = ESTRATEGIAS[kind]["vecinos"]
    variantes = []
    sims = []
    for vals in itertools.product(*vec.values()):
        pp = {**base, **dict(zip(vec, vals))}
        tr = simulate(k1, kind, cost_pct, pp)[0]
        sims.append((pp, tr))
        s = stats(tr)
        variantes.append({"parametros": dict(zip(vec, vals)), "operaciones": s["operaciones"], "profit_factor": s["profit_factor"],
                          "resultado_r": s["resultado_r"]})
    robustas = sum(1 for v in variantes if v["operaciones"] >= 10 and _pf(v) >= 1.0)
    wf_ops, ventanas = walk_forward(k1, kind, cost_pct, base, sims)
    wf = stats(wf_ops)
    pos_years = sum(1 for y in years if y["resultado_r"] > 0)
    pruebas, adoptada, veredicto, min_pf = _veredicto(st, oos, years, pos_years, robustas, len(variantes), wf, min_pf)
    return {"estrategia": kind, "nombre": ESTRATEGIAS[kind]["nombre"], "parametros": base, "total": st, "dentro_muestra": ins,
            "fuera_de_muestra": oos, "corte_oos": datetime.fromtimestamp(cut / 1000, timezone.utc).strftime("%Y-%m-%d") if cut else None,
            "por_anio": years, "anios_positivos": pos_years, "variantes": variantes, "variantes_robustas": robustas,
            "walk_forward": wf, "ventanas": ventanas, "parametros_vivo": ventanas[-1]["parametros"] if ventanas else base,
            "pruebas": pruebas, "adoptada": adoptada, "veredicto": veredicto, "min_pf": min_pf}


def _veredicto(st: dict, oos: dict, years: list, pos_years: int, robustas: int, n_var: int, wf: dict,
               min_pf: float | None = None):
    """Las 5 pruebas de adopción. Devuelve (pruebas, adoptada, veredicto, min_pf usado)."""
    min_pf = MIN_PF if min_pf is None else float(min_pf)
    wf_pf = min(WF_MIN_PF, min_pf)
    pruebas = {
        "total": st["operaciones"] >= MIN_OPS and _pf(st) >= min_pf,
        "fuera_de_muestra": oos["operaciones"] >= MIN_OPS_OOS and _pf(oos) >= MIN_PF_OOS,
        "anios": bool(years) and pos_years >= math.ceil(len(years) / 2),
        "robustez": robustas >= math.ceil(n_var * 2 / 3),
        "walk_forward": wf["operaciones"] >= WF_MIN_OPS and _pf(wf) >= wf_pf and wf["resultado_r"] > 0,
    }
    adoptada = all(pruebas.values())
    fallas = {"total": f"profit factor {_pf(st):.2f} con {st['operaciones']} operaciones (se exige ≥ {min_pf} y ≥ {MIN_OPS})",
              "fuera_de_muestra": f"en el último 30% da profit factor {_pf(oos):.2f} con {oos['operaciones']} operaciones",
              "anios": f"solo {pos_years} de {len(years)} años en positivo",
              "robustez": f"solo {robustas} de {n_var} variantes de parámetros ganan",
              "walk_forward": f"en el walk-forward por etapas da profit factor {_pf(wf):.2f}, {wf['resultado_r']:+.1f} R con "
                              f"{wf['operaciones']} operaciones (se exige ≥ {wf_pf}, ≥ {WF_MIN_OPS} y resultado positivo)"}
    if adoptada:
        veredicto = (f"Adoptada: {st['operaciones']} operaciones, profit factor {_pf(st):.2f}, {st['resultado_r']:+.1f} R; "
                     f"fuera de muestra {_pf(oos):.2f}; {pos_years}/{len(years)} años positivos; {robustas}/{n_var} variantes ganan; "
                     f"walk-forward {wf['operaciones']} operaciones, profit factor {_pf(wf):.2f}, {wf['resultado_r']:+.1f} R.")
        if min_pf < MIN_PF:
            veredicto += f" Exigencia rebajada a profit factor {min_pf} para este activo (config.toml)."
    else:
        veredicto = "No se adopta: " + "; ".join(fallas[k] for k, ok in pruebas.items() if not ok) + "."
    return pruebas, adoptada, veredicto, min_pf


def reevaluar(r: dict, min_pf: float | None = None) -> dict:
    """Vuelve a aplicar las pruebas a un resultado guardado (sin volver a simular), con otra exigencia."""
    pruebas, adoptada, veredicto, min_pf = _veredicto(r["total"], r["fuera_de_muestra"], r["por_anio"], r["anios_positivos"],
                                                      r["variantes_robustas"], len(r["variantes"]), r["walk_forward"], min_pf)
    return {**r, "pruebas": pruebas, "adoptada": adoptada, "veredicto": veredicto, "min_pf": min_pf}


def _mes(t_ms: int, n: int) -> int:
    d = datetime.fromtimestamp(t_ms / 1000, timezone.utc)
    m = d.month - 1 + n
    return int(datetime(d.year + m // 12, m % 12 + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def walk_forward(k1, kind: str, cost_pct: float, base: dict, sims: list | None = None):
    """Por etapas: con los 24 meses previos elige la variante de parámetros que más ganó y la usa en los 6 meses
    siguientes (que no se usaron para elegir). Devuelve (operaciones de las etapas de prueba, ventanas)."""
    if not k1:
        return [], []
    if sims is None:
        vec = ESTRATEGIAS[kind]["vecinos"]
        sims = [({**base, **dict(zip(vec, v))}, simulate(k1, kind, cost_pct, {**base, **dict(zip(vec, v))})[0])
                for v in itertools.product(*vec.values())]
    test0, end = _mes(k1[0].t, WF_ENTRENO_MESES + 1), k1[-1].t
    oos, ventanas = [], []
    while test0 < end:
        test1, tr0 = _mes(test0, WF_PRUEBA_MESES), _mes(test0, -WF_ENTRENO_MESES)
        best, best_score = base, -math.inf
        for pp, tr in sims:
            sel = [x for x in tr if tr0 <= x["t_in"] < test0]
            if len(sel) < 5:
                continue
            score = sum(x["r"] for x in sel)
            if score > best_score or (score == best_score and pp == base):
                best, best_score = pp, score
        trades = next((tr for pp, tr in sims if pp == best), None)
        if trades is None:
            trades = simulate(k1, kind, cost_pct, best)[0]
        got = [x for x in trades if test0 <= x["t_in"] < test1]
        oos += got
        ventanas.append({"desde": datetime.fromtimestamp(test0 / 1000, timezone.utc).strftime("%Y-%m"), "parametros": best,
                         **{k: v for k, v in stats(got).items() if k in ("operaciones", "profit_factor", "resultado_r")}})
        test0 = test1
    return oos, ventanas


def operable(r: dict | None) -> bool:
    """Solo opera en vivo si se adoptó Y pasó el walk-forward por etapas. Resultados viejos sin esa prueba: observación."""
    return isinstance(r, dict) and bool(r.get("adoptada")) and (r.get("pruebas") or {}).get("walk_forward") is True


# ---------------- en vivo ----------------

def en_vivo(candles_1h, kind: str, cost_pct: float, params: dict | None = None) -> dict:
    """Mira las velas de 1 h cerradas y dice qué pasó en la última: entrada, salida, mantener o nada."""
    trades, pos = simulate(candles_1h, kind, cost_pct, params)
    if not candles_1h:
        return {"evento": "nada"}
    last_close = candles_1h[-1].t + 3_600_000
    if pos and pos["t_in"] == last_close:
        return {"evento": "entrada", "lado": pos["lado"], "entrada": pos["entrada"], "stop": pos["stop"], "t_in": pos["t_in"]}
    if trades and trades[-1]["t_out"] == last_close:
        x = trades[-1]
        return {"evento": "salida", "lado": x["lado"], "motivo": x["motivo"], "salida": x["salida"], "t_in": x["t_in"]}
    if pos:
        return {"evento": "mantener", "lado": pos["lado"], "entrada": pos["entrada"], "stop": pos["stop"], "t_in": pos["t_in"]}
    return {"evento": "nada"}


def registrar(log: list[dict], activo: str, kind: str, ev: dict, validada: bool, cost_pct: float) -> bool:
    key = f"{activo}:{kind}@{ev['t_in']}"
    if ev["evento"] != "entrada":
        return False
    previa = next((s for s in log if s["id"] == key), None)
    if previa:
        # Rechazada en una pasada (noticia, veto) y aprobada en otra de la misma vela: pasa a ser operada.
        if validada and previa["estado"] == "abierta":
            previa["validada"] = True
        return False
    log.append({"id": key, "activo": activo, "estrategia": kind, "lado": ev["lado"], "fecha_ms": ev["t_in"],
                "entrada": ev["entrada"], "stop": ev["stop"], "coste_pct": cost_pct, "validada": validada, "estado": "abierta"})
    return True


def operada(log: list[dict], activo: str, kind: str, t_in: int | None) -> bool:
    """¿La mesa aprobó esa entrada? Si no, la posición es solo simulada y no hay nada que cerrar."""
    return any(s["id"] == f"{activo}:{kind}@{t_in}" and s.get("validada") for s in log)


def seguir(log: list[dict], activo: str, kind: str, candles_1h, cost_pct: float, params: dict | None = None) -> None:
    """Cierra en el registro las operaciones que la simulación ya cerró (mismas reglas que el backtest)."""
    abiertas = [s for s in log if s["activo"] == activo and s["estrategia"] == kind and s["estado"] == "abierta"]
    if not abiertas or not candles_1h:
        return
    trades, pos = simulate(candles_1h, kind, cost_pct, params)
    por_entrada = {x["t_in"]: x for x in trades}
    for s in abiertas:
        x = por_entrada.get(s["fecha_ms"])
        if x:
            r = ((x["salida"] - s["entrada"]) * s["lado"] - s["entrada"] * cost_pct / 100) / (abs(s["entrada"] - s["stop"]) or 1e-12)
            s.update(estado="cerrada", salida=x["salida"], salida_ms=x["t_out"], motivo_salida=x["motivo"], r=r)
            s.pop("precio_actual", None); s.pop("r_abierta", None)
            continue
        # Respaldo: si la simulación ya no ve esa entrada (ventana de velas corrida), al menos se respeta el stop.
        after = [k for k in candles_1h if k.t >= s["fecha_ms"]]
        hit = next((k for k in after if (s["lado"] == 1 and k.l <= s["stop"]) or (s["lado"] == -1 and k.h >= s["stop"])), None)
        if hit:
            r = ((s["stop"] - s["entrada"]) * s["lado"] - s["entrada"] * cost_pct / 100) / (abs(s["entrada"] - s["stop"]) or 1e-12)
            s.update(estado="cerrada", salida=s["stop"], salida_ms=hit.t + 3_600_000, motivo_salida="stop", r=r)
            continue
        px = candles_1h[-1].c
        s["precio_actual"] = px
        s["r_abierta"] = ((px - s["entrada"]) * s["lado"]) / (abs(s["entrada"] - s["stop"]) or 1e-12)
