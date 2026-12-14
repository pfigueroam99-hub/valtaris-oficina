"""Modelo predictivo simple: estima cuánto va a rendir cada señal de Bollinger antes de entrar.

Es una regresión lineal con freno (ridge) sobre datos que se conocen al cierre de la vela de entrada:
cuánto se salió de la banda, ADX, RSI, volatilidad, tendencia mayor y hora del día.
Se usa como FILTRO: si el modelo estima un resultado negativo, la señal se salta.

Regla de adopción (la decide el código, no una opinión): el modelo se entrena solo con operaciones
que ya habían cerrado y se prueba en los 3 meses siguientes, avanzando de 3 en 3 meses. Se aprueba
únicamente si, en esos períodos nunca vistos, el filtro deja un profit factor mejor que tomar todas
las señales, con suficientes operaciones y sin perder resultado total. Sin librerías externas.
"""
from __future__ import annotations

import math

from .evaluacion import FEATURE_NAMES, MES_MS, TEST_MESES, TRAIN_MESES, _pf, stats

LAMBDA = 5.0            # freno: con pocos datos el modelo no se cree demasiado lo que ve
MIN_TRAIN = 60          # operaciones mínimas para entrenar
MIN_OPS = 30            # operaciones mínimas fuera de muestra para aprobar
MEJORA_PF = 0.10        # el filtro debe subir el profit factor al menos esto


class Ridge:
    def fit(self, X: list[list[float]], y: list[float]) -> "Ridge":
        k = len(X[0])
        self.mu = [sum(r[j] for r in X) / len(X) for j in range(k)]
        self.sd = [math.sqrt(sum((r[j] - self.mu[j]) ** 2 for r in X) / len(X)) or 1.0 for j in range(k)]
        Z = [self._z(r) for r in X]
        ym = sum(y) / len(y)
        # (ZᵀZ + λI) w = Zᵀ(y − ȳ)
        A = [[sum(z[i] * z[j] for z in Z) + (LAMBDA if i == j else 0.0) for j in range(k)] for i in range(k)]
        b = [sum(z[i] * (yy - ym) for z, yy in zip(Z, y)) for i in range(k)]
        self.w, self.b0 = _solve(A, b), ym
        return self

    def _z(self, r):
        return [(x - m) / s for x, m, s in zip(r, self.mu, self.sd)]

    def predict(self, r: list[float]) -> float:
        return self.b0 + sum(w * z for w, z in zip(self.w, self._z(r)))


def _solve(A, b):
    n = len(b)
    M = [row[:] + [bb] for row, bb in zip(A, b)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [a - f * bb for a, bb in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(n)]


def _clip(r: float) -> float:
    return max(-2.0, min(3.0, r))   # que un par de operaciones raras no muevan todo el modelo


def walk_forward(trades: list[dict], t0: int, t1: int) -> dict:
    trades = [t for t in trades if t.get("x") and all(not math.isnan(v) for v in t["x"])]
    taken, all_oos, windows = [], [], 0
    start = t0 + TRAIN_MESES * MES_MS
    last = None
    while start < t1:
        end = start + TEST_MESES * MES_MS
        train = [t for t in trades if t["t_out"] < start]
        test = [t for t in trades if start <= t["t_in"] < end]
        start = end
        if len(train) < MIN_TRAIN or not test:
            continue
        m = Ridge().fit([t["x"] for t in train], [_clip(t["r"]) for t in train])
        last = m
        windows += 1
        all_oos += test
        taken += [t for t in test if m.predict(t["x"]) > 0]
    s_all, s_f = stats(all_oos), stats(taken)
    ok = (s_f["operaciones"] >= MIN_OPS and _pf(s_f) >= _pf(s_all) + MEJORA_PF and _pf(s_f) >= 1.0
          and s_f["resultado_r"] >= s_all["resultado_r"])
    weights = []
    if last:
        weights = sorted(({"dato": n, "peso": w} for n, w in zip(FEATURE_NAMES, last.w)), key=lambda d: -abs(d["peso"]))
    if not windows:
        txt = "No hay suficientes señales para entrenar el modelo."
    elif ok:
        txt = (f"El filtro gana fuera de muestra: profit factor {_pf(s_f):.2f} con {s_f['operaciones']} operaciones, "
               f"contra {_pf(s_all):.2f} tomando todas. Candidato a usarse como filtro.")
    else:
        txt = (f"No le gana a las reglas solas: con filtro {_pf(s_f):.2f} ({s_f['operaciones']} operaciones, {s_f['resultado_r']:+.1f} R), "
               f"sin filtro {_pf(s_all):.2f} ({s_all['operaciones']} operaciones, {s_all['resultado_r']:+.1f} R). No se usa.")
    return {"ventanas": windows, "sin_filtro": s_all, "con_filtro": s_f, "aprobado": bool(ok), "veredicto": txt,
            "pesos": weights}
