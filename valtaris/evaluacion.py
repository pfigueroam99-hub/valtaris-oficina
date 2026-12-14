"""Evaluación honesta de la estrategia principal (Bollinger 3σ) con historial largo.

Tres pruebas, todas con las mismas reglas que el agente y el coste (spread) de cada activo:
  1. Backtest largo: 2 a 5 años de velas de 15 m, con resultados por año.
  2. Walk-forward: se eligen los parámetros con 12 meses de datos y se prueban en los
     3 meses siguientes, que el ajuste nunca vio. Se repite avanzando de 3 en 3 meses.
     Si la estrategia solo funciona "con los parámetros del pasado", aquí se nota.
  3. Modelo predictivo (ver modelo.py): un filtro que intenta adivinar qué señales van a
     salir bien. Solo se aprueba si mejora a las reglas solas en datos que nunca vio.

Resultados en R (1 R = lo que se arriesga hasta el stop), así no dependen del capital.
"""
from __future__ import annotations

import itertools
import math
from datetime import datetime, timezone

from . import indicators as ta
from .agents.bollinger import Bollinger

# Rejilla de parámetros que prueba el walk-forward (27 combinaciones, a propósito pocas).
GRID = {"bb_mult": [2.5, 3.0, 3.5], "atr_mult": [1.0, 1.5, 2.0], "adx_max": [20.0, 25.0, 30.0]}
TRAIN_MESES, TEST_MESES = 12, 3
MIN_OPS_TRAIN = 20          # una combinación con menos operaciones en el entrenamiento no se elige
MIN_OPS_OOS, MIN_PF_OOS = 30, 1.2
MES_MS = 30.44 * 86_400_000


class Series:
    """Indicadores que no dependen de la rejilla: se calculan una sola vez por activo."""

    def __init__(self, candles, bb_len=20, atr_len=14, adx_len=14):
        self.t = [k.t for k in candles]
        self.c, self.h, self.l = [k.c for k in candles], [k.h for k in candles], [k.l for k in candles]
        self.mid, self.sd = ta.sma(self.c, bb_len), ta.stdev(self.c, bb_len)
        self.atr = ta.atr(self.h, self.l, self.c, atr_len)
        self.adx = ta.adx(self.h, self.l, self.c, adx_len)[0]
        self._feat = None

    def features(self):
        """Datos de contexto en cada vela, para el modelo predictivo (se calculan solo si se piden)."""
        if self._feat is None:
            c = self.c
            atr_pct = [100 * a / x if not math.isnan(a) else math.nan for a, x in zip(self.atr, c)]
            usual = _rolling_median(atr_pct, 200)
            # EMA 200 y 800 de 15 m ≈ EMA 50 y 200 de 1 h (lo que mira el analista de tendencia).
            self._feat = {"rsi": ta.rsi(c), "atr_pct": atr_pct, "atr_ratio": [a / u if u else math.nan for a, u in zip(atr_pct, usual)],
                          "ema_f": ta.ema(c, 200), "ema_s": ta.ema(c, 800)}
        return self._feat


def _rolling_median(a, n, every=16):
    """Mediana de las últimas n velas. Se recalcula cada `every` velas para que sea rápido con años de datos."""
    out, last = [], math.nan
    for i in range(len(a)):
        if i % every == 0:
            w = sorted(x for x in a[max(0, i - n + 1): i + 1] if not math.isnan(x))
            last = w[len(w) // 2] if len(w) >= n // 2 else math.nan
        out.append(last)
    return out


def simulate(s: Series, cost_pct: float, params: dict | None = None, with_features: bool = False) -> list[dict]:
    """Recorre las velas con las reglas exactas de backtest.run y devuelve cada operación."""
    p = {**Bollinger.defaults, **(params or {})}
    c, h, l, mid, sd, atr, adx = s.c, s.h, s.l, s.mid, s.sd, s.atr, s.adx
    feat = s.features() if with_features else None
    trades, side, entry, stop, t_in, f_in = [], 0, 0.0, 0.0, 0, None

    def close(i, px, why):
        risk = abs(entry - stop)
        r = ((px - entry) * side - entry * cost_pct / 100) / risk
        trades.append({"t_in": t_in, "t_out": s.t[i], "lado": side, "entrada": entry, "stop": stop, "salida": px,
                       "r": r, "motivo": why, **({"x": f_in} if f_in is not None else {})})

    for i in range(len(c)):
        if side == 1 and l[i] <= stop:
            close(i, stop, "stop"); side = 0
        elif side == -1 and h[i] >= stop:
            close(i, stop, "stop"); side = 0
        if math.isnan(mid[i]) or math.isnan(adx[i]) or math.isnan(atr[i]):
            continue
        up, lo = mid[i] + p["bb_mult"] * sd[i], mid[i] - p["bb_mult"] * sd[i]
        if side == 1 and c[i] >= mid[i]:
            close(i, c[i], "media"); side = 0
        elif side == -1 and c[i] <= mid[i]:
            close(i, c[i], "media"); side = 0
        elif side == 0 and adx[i] < p["adx_max"] and (c[i] < lo or c[i] > up):
            side = 1 if c[i] < lo else -1
            entry, stop, t_in = c[i], c[i] - side * p["atr_mult"] * atr[i], s.t[i]
            f_in = _entry_features(s, feat, i, side, up, lo) if feat else None
    return trades


def _entry_features(s, feat, i, side, up, lo):
    a = s.atr[i]
    beyond = (lo - s.c[i]) / a if side == 1 else (s.c[i] - up) / a
    rsi = feat["rsi"][i]
    ef, es = feat["ema_f"][i], feat["ema_s"][i]
    trend = 0.0 if math.isnan(es) else (1.0 if ef > es else -1.0) * side   # +1 = la tendencia mayor acompaña
    hour = datetime.fromtimestamp(s.t[i] / 1000, timezone.utc).hour
    return [beyond, s.adx[i], (50 - rsi) * side if not math.isnan(rsi) else 0.0,
            feat["atr_ratio"][i] if not math.isnan(feat["atr_ratio"][i]) else 1.0,
            feat["atr_pct"][i], trend, math.sin(2 * math.pi * hour / 24), math.cos(2 * math.pi * hour / 24),
            (s.mid[i] - s.c[i]) * side / a]


FEATURE_NAMES = ["fuera de banda (ATR)", "ADX", "RSI extremo", "volatilidad vs habitual", "ATR %",
                 "tendencia mayor a favor", "hora (seno)", "hora (coseno)", "distancia a la media (ATR)"]


def stats(trades: list[dict]) -> dict:
    rs = [t["r"] for t in trades]
    wins, loss = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    pf = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else (None if not wins else math.inf)
    return {"operaciones": len(rs), "aciertos_pct": 100 * len(wins) / len(rs) if rs else 0.0,
            "profit_factor": None if pf is None or math.isinf(pf) else pf, "resultado_r": sum(rs),
            "media_r": sum(rs) / len(rs) if rs else 0.0, "max_caida_r": dd}


def _pf(st: dict) -> float:
    return st["profit_factor"] if st["profit_factor"] is not None else (9.99 if st["resultado_r"] > 0 else 0.0)


def by_year(trades: list[dict]) -> list[dict]:
    years: dict[int, list] = {}
    for t in trades:
        years.setdefault(datetime.fromtimestamp(t["t_in"] / 1000, timezone.utc).year, []).append(t)
    return [{"anio": y, **stats(v)} for y, v in sorted(years.items())]


def combos():
    keys = list(GRID)
    for vals in itertools.product(*GRID.values()):
        yield dict(zip(keys, vals))


def _key(p: dict) -> str:
    return f"bb {p['bb_mult']:g}σ · stop {p['atr_mult']:g} ATR · ADX<{p['adx_max']:g}"


def walk_forward(s: Series, cost_pct: float, all_trades: dict[str, list] | None = None, fixed: dict | None = None) -> dict:
    """Ventanas de 12 meses para elegir parámetros y 3 meses para probarlos, avanzando 3 meses."""
    fixed = {**Bollinger.defaults, **(fixed or {})}
    all_trades = dict(all_trades or {_key({**fixed, **p}): simulate(s, cost_pct, {**fixed, **p}) for p in combos()})
    default_key = _key(fixed)
    if default_key not in all_trades:
        all_trades[default_key] = simulate(s, cost_pct, fixed)
    t0, t1 = s.t[0], s.t[-1]
    windows, oos_opt, oos_fixed = [], [], []
    start = t0
    while start + (TRAIN_MESES + TEST_MESES) * MES_MS <= t1 + MES_MS * 0.5:
        tr_a, tr_b = start, start + TRAIN_MESES * MES_MS
        te_b = min(tr_b + TEST_MESES * MES_MS, t1 + 1)
        best, best_score = None, -math.inf
        for k, tr in all_trades.items():
            st = stats([t for t in tr if tr_a <= t["t_in"] < tr_b])
            if st["operaciones"] < MIN_OPS_TRAIN:
                continue
            score = _pf(st) + st["resultado_r"] / 1000   # profit factor y, a igualdad, más R
            if score > best_score:
                best, best_score = k, score
        test_fixed = [t for t in all_trades[default_key] if tr_b <= t["t_in"] < te_b]
        test_opt = [t for t in all_trades[best] if tr_b <= t["t_in"] < te_b] if best else []
        oos_opt += test_opt
        oos_fixed += test_fixed
        windows.append({"desde": _iso(tr_b), "hasta": _iso(te_b), "parametros": best or "ninguna combinación con suficientes operaciones",
                        "r_ajustada": stats(test_opt)["resultado_r"], "r_fija": stats(test_fixed)["resultado_r"],
                        "ops_ajustada": len(test_opt), "ops_fija": len(test_fixed)})
        start += TEST_MESES * MES_MS
    so, sf = stats(oos_opt), stats(oos_fixed)
    return {"ventanas": windows, "fuera_de_muestra_ajustada": so, "fuera_de_muestra_fija": sf,
            "aprobada": so["operaciones"] >= MIN_OPS_OOS and _pf(so) >= MIN_PF_OOS,
            "aprobada_fija": sf["operaciones"] >= MIN_OPS_OOS and _pf(sf) >= MIN_PF_OOS,
            "ventanas_positivas_fija": sum(1 for w in windows if w["r_fija"] > 0)}


def _iso(ms: float) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def evaluate_asset(candles, cost_pct: float, params: dict | None = None) -> dict:
    """Todo junto para un activo: backtest largo, por año, rejilla, walk-forward y modelo."""
    from . import modelo
    s = Series(candles)
    base = {**Bollinger.defaults, **(params or {})}
    all_trades = {_key(p): simulate(s, cost_pct, {**base, **p}) for p in combos()}
    fixed = simulate(s, cost_pct, base, with_features=True)
    all_trades[_key(base)] = fixed
    st = stats(fixed)
    grid = sorted(({"parametros": k, **stats(v)} for k, v in all_trades.items()), key=lambda x: -_pf(x))
    wf = walk_forward(s, cost_pct, all_trades, base)
    years = by_year(fixed)
    ok = st["operaciones"] >= MIN_OPS_OOS and _pf(st) >= MIN_PF_OOS
    pos_years = sum(1 for y in years if y["resultado_r"] > 0)
    model = modelo.walk_forward(fixed, s.t[0], s.t[-1])
    return {
        "desde": _iso(s.t[0]), "hasta": _iso(s.t[-1]), "velas": len(s.t),
        "anios": round((s.t[-1] - s.t[0]) / 86_400_000 / 365.25, 1), "coste_pct": cost_pct,
        "parametros": _key(base), "total": st, "por_anio": years, "anios_positivos": pos_years,
        "rejilla": grid[:10], "walk_forward": wf, "modelo": model,
        "veredicto": verdict(st, years, wf, ok, pos_years),
        "validada_larga": bool(ok and wf["aprobada_fija"] and pos_years >= math.ceil(len(years) / 2)),
    }


def verdict(st, years, wf, ok, pos_years) -> str:
    f = wf["fuera_de_muestra_fija"]
    parts = [f"{st['operaciones']} operaciones en {len(years)} años, profit factor {_pf(st):.2f}, {st['resultado_r']:+.1f} R en total"
             f" ({pos_years} de {len(years)} años en positivo)."]
    parts.append(f"Fuera de muestra (los períodos que ningún ajuste vio): profit factor {_pf(f):.2f} con {f['operaciones']} operaciones.")
    if ok and wf["aprobada_fija"] and pos_years >= math.ceil(len(years) / 2):
        parts.append("Pasa la prueba larga.")
    elif ok:
        parts.append("Gana en el total, pero no aguanta la prueba fuera de muestra o pierde en la mayoría de los años: es frágil.")
    else:
        parts.append(f"No llega al mínimo exigido (profit factor ≥ {MIN_PF_OOS} con ≥ {MIN_OPS_OOS} operaciones): "
                     "no operar este activo con esta estrategia.")
    return " ".join(parts)
