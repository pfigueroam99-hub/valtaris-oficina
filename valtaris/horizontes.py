"""Estrategias por perfil de inversor (intradía, mediano y largo plazo), elegidas por su evidencia pública.

No son inventos ni rankings de copy trading: cada una viene de un estudio publicado o de una práctica
documentada por años, y aquí se vuelve a probar con nuestros activos y los costos de XTB.

  Intradía (velas de 15 m, se cierra todo antes del final de la sesión, sin swap)
    orb      Ruptura del rango de apertura (Crabel 1990; Zarattini y Aziz 2023, SSRN 4416622).
    momdia   Momentum intradía: la primera media hora anticipa la última (Gao, Han, Li y Zhou 2018, JFE).
  Mediano plazo (velas diarias, días a semanas)
    donchian Ruptura de canal tipo "Tortugas" (Dennis 1983; Clenow, Following the Trend 2013).
    rsi2     Reversión de corto plazo a favor de la tendencia (Connors y Alvarez 2008).
  Largo plazo (velas diarias, se decide una vez al mes)
    tsmom    Momentum de serie de tiempo de 12 meses, base de los fondos CTA
             (Moskowitz, Ooi y Pedersen 2012; Hurst, Ooi y Pedersen 2017, "A Century of Evidence").
    faber    Filtro de tendencia de 10 meses, solo compra (Faber 2007, "A Quantitative Approach to TAA").

Todas tienen stop obligatorio (así 1 R = lo que se arriesga y se puede usar el 0,5% por operación del comité)
y una salida por regla. Los costos se descuentan en cada operación: spread de XTB con un 25% extra por
deslizamiento, y swap (financiamiento nocturno) por cada noche abierta.

Cómo se decide si una estrategia sirve en un activo (todo fuera de muestra, ver `evaluar`):
  1. Walk-forward: con una ventana de entrenamiento se elige la mejor variante de una rejilla chica y se
     opera en el período siguiente, que el ajuste no vio. Se avanza y se repite. Solo cuentan esos períodos.
  2. Con los parámetros clásicos (los del estudio, sin ajustar) también tiene que ganar en todo el historial.
  3. La mitad de los años (o de los bloques de 3 años, en largo plazo) en positivo.
"""
from __future__ import annotations

import itertools
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import indicators as ta

DAY_MS = 86_400_000

# Financiamiento nocturno (swap) supuesto, % anual sobre el valor de la posición. Conservador: XTB cobra la tasa
# de referencia más un recargo y en la práctica casi siempre se paga en las dos direcciones.
SWAP_ANUAL = {
    "metal": (6.0, 2.0),      # (compra, venta)
    "petroleo": (5.0, 3.0),
    "indice": (7.0, 2.0),
    "usdclp": (3.0, 3.0),
    "cripto": (20.0, 20.0),
}
DESLIZ = 1.25   # el spread se cobra con un 25% extra por deslizamiento en entradas y stops

# Sesión (hora local) en la que se opera el intradía de cada perfil.
SESIONES = {
    "indice": ("America/New_York", (9, 30), (16, 0)),
    "metal": ("America/New_York", (8, 30), (13, 30)),      # COMEX
    "petroleo": ("America/New_York", (9, 0), (14, 30)),    # NYMEX
    "usdclp": ("America/Santiago", (9, 0), (13, 30)),      # mercado cambiario chileno, horas de más liquidez
    "cripto": ("America/New_York", (9, 30), (16, 0)),      # el bitcoin se mueve con la sesión de EE. UU.
}

ESTRATEGIAS = {
    "orb": {
        "horizonte": "intradia", "tf": "15m", "publicada": 2023,
        "nombre": "Ruptura del rango de apertura",
        "fuente": "Crabel (1990); Zarattini y Aziz (2023), SSRN 4416622",
        "descripcion": "Se marca el máximo y el mínimo de los primeros 30 minutos de la sesión. Si una vela de 15 min cierra "
                       "fuera de ese rango, se entra a favor (una sola vez al día). Stop al otro lado del rango. "
                       "Se cierra al final de la sesión. Nunca queda abierta de noche.",
        "defaults": {"rango_min": 30, "stop": "opuesto"},
        "rejilla": {"rango_min": [15, 30, 60], "stop": ["opuesto", "medio"]},
    },
    "momdia": {
        "horizonte": "intradia", "tf": "15m", "publicada": 2018,
        "nombre": "Momentum intradía (primera y última media hora)",
        "fuente": "Gao, Han, Li y Zhou (2018), Journal of Financial Economics 129(2)",
        "descripcion": "Si desde el cierre de ayer hasta los primeros 30 minutos de hoy el precio subió, se compra en la "
                       "última media hora de la sesión (y se vende si bajó). Se cierra al final de la sesión. Stop 2 ATR de 15 min.",
        "defaults": {"primera_min": 30, "ultima_min": 30},
        "rejilla": {"primera_min": [30, 60], "ultima_min": [30, 60]},
    },
    "donchian": {
        "horizonte": "mediano", "tf": "1d", "publicada": 1983,
        "nombre": "Ruptura de canal (Tortugas)",
        "fuente": "Reglas de las Tortugas de R. Dennis (1983); Clenow, Following the Trend (2013)",
        "descripcion": "Compra si el cierre diario supera el máximo de los últimos 55 días; vende si rompe el mínimo. "
                       "Stop inicial 2 ATR. Sale cuando cierra al otro lado del canal de 20 días (deja correr la tendencia).",
        "defaults": {"canal": 55, "atr_mult": 2.0},
        "rejilla": {"canal": [20, 55, 100], "atr_mult": [2.0, 3.0]},
    },
    "rsi2": {
        "horizonte": "mediano", "tf": "1d", "publicada": 2008,
        "nombre": "Retroceso corto a favor de la tendencia (RSI 2)",
        "fuente": "Connors y Alvarez, Short Term Trading Strategies That Work (2008)",
        "descripcion": "Con el precio sobre su media de 200 días, compra cuando el RSI de 2 días baja de 10 (una caída corta "
                       "dentro de una subida). Sale cuando cierra sobre la media de 5 días. Stop 3 ATR y salida a los 10 días. "
                       "En tendencia bajista, al revés.",
        "defaults": {"umbral": 10, "lados": "ambos"},
        "rejilla": {"umbral": [5, 10, 20], "lados": ["ambos", "compra"]},
    },
    "tsmom": {
        "horizonte": "largo", "tf": "1d", "publicada": 2012,
        "nombre": "Tendencia de 12 meses (estilo fondos CTA)",
        "fuente": "Moskowitz, Ooi y Pedersen (2012), JFE 104(2); Hurst, Ooi y Pedersen (2017)",
        "descripcion": "El último día de cada mes: si el precio está más alto que hace 12 meses se queda comprado, si está más "
                       "bajo se queda vendido. Stop de protección 5 ATR que solo sube (se ajusta cada fin de mes).",
        "defaults": {"meses": 12, "atr_mult": 5.0, "lados": "ambos"},
        "rejilla": {"meses": [3, 6, 12], "atr_mult": [5.0], "lados": ["ambos", "compra"]},
    },
    "faber": {
        "horizonte": "largo", "tf": "1d", "publicada": 2007,
        "nombre": "Filtro de tendencia de 10 meses (solo compra)",
        "fuente": "Faber (2007), A Quantitative Approach to Tactical Asset Allocation",
        "descripcion": "El último día de cada mes: si el precio cierra sobre su media de 10 meses (unos 210 días) se queda "
                       "comprado; si no, fuera del mercado. Stop de protección 5 ATR que solo sube.",
        "defaults": {"media": 210, "atr_mult": 5.0},
        "rejilla": {"media": [150, 210, 250], "atr_mult": [5.0]},
    },
}

HORIZONTES = {
    "intradia": {"nombre": "Intradía", "entreno_meses": 24, "prueba_meses": 6, "min_ops": 30, "min_pf": 1.2},
    "mediano": {"nombre": "Mediano plazo", "entreno_meses": 60, "prueba_meses": 12, "min_ops": 30, "min_pf": 1.2},
    "largo": {"nombre": "Largo plazo", "entreno_meses": 60, "prueba_meses": 12, "min_ops": 10, "min_pf": 1.3},
}


# ---------------------------------------------------------------- utilidades

def resample_dia(candles):
    """Velas diarias (día UTC) a partir de velas más cortas."""
    from .data import Candle
    out = []
    for k in candles:
        t0 = k.t - k.t % DAY_MS
        if out and out[-1].t == t0:
            o = out[-1]
            out[-1] = Candle(o.t, o.o, max(o.h, k.h), min(o.l, k.l), k.c, t0 + DAY_MS - 1)
        else:
            out.append(Candle(t0, k.o, k.h, k.l, k.c, t0 + DAY_MS - 1))
    return out


def _trade(pos, t_out, px, why, cost_pct, swap):
    risk = abs(pos["entrada"] - pos["stop0"]) or 1e-12
    noches = max(0, round((t_out - pos["t_in"]) / DAY_MS)) if swap else 0
    rate = (swap[0] if pos["lado"] == 1 else swap[1]) if swap else 0.0
    costo = pos["entrada"] * (cost_pct * DESLIZ / 100 + rate / 100 * noches / 365)
    r = ((px - pos["entrada"]) * pos["lado"] - costo) / risk
    return {"t_in": pos["t_in"], "t_out": t_out, "lado": pos["lado"], "entrada": pos["entrada"], "stop": pos["stop0"],
            "salida": px, "r": r, "motivo": why, "noches": noches}


def _stop_hit(pos, k):
    """Precio de salida si la vela toca el stop (con hueco, al precio de apertura), o None."""
    if pos["lado"] == 1 and k.l <= pos["stop"]:
        return min(pos["stop"], k.o)
    if pos["lado"] == -1 and k.h >= pos["stop"]:
        return max(pos["stop"], k.o)
    return None


def _fin_de_mes(t):
    """True si la vela diaria t es la última del mes (la siguiente es de otro mes)."""
    out = []
    for i in range(len(t)):
        if i + 1 < len(t):
            a = datetime.fromtimestamp(t[i] / 1000, timezone.utc)
            b = datetime.fromtimestamp(t[i + 1] / 1000, timezone.utc)
            out.append(a.month != b.month)
        else:
            out.append(False)   # la última vela: no se sabe si el mes terminó
    return out


# ---------------------------------------------------------------- simuladores

def simulate(candles, kind: str, cost_pct: float, perfil: str, params: dict | None = None, sin_swap: bool = False,
             ahora_ms: int | None = None):
    """Recorre las velas y devuelve (operaciones cerradas, posición abierta o None).
    Las decisiones se toman al cierre de cada vela con datos hasta esa vela (nada del futuro)."""
    p = {**ESTRATEGIAS[kind]["defaults"], **(params or {})}
    if kind in ("orb", "momdia"):
        return _intradia(candles, kind, cost_pct, perfil, p, ahora_ms)
    swap = (0.0, 0.0) if sin_swap else SWAP_ANUAL.get(perfil, (6.0, 3.0))
    o_, h, l, c = [k.o for k in candles], [k.h for k in candles], [k.l for k in candles], [k.c for k in candles]
    t = [k.t for k in candles]
    atr = ta.atr(h, l, c, 20)
    trades, pos = [], None
    close_ms = [x + DAY_MS for x in t]   # se decide al cierre del día

    def salir(i, px, why):
        nonlocal pos
        trades.append(_trade(pos, close_ms[i] if why != "stop" else t[i] + DAY_MS // 2, px, why, cost_pct, swap))
        pos = None

    def entrar(i, side, mult):
        nonlocal pos
        st = c[i] - side * mult * atr[i]
        pos = {"lado": side, "entrada": c[i], "stop": st, "stop0": st, "t_in": close_ms[i], "dias": 0}

    if kind == "donchian":
        n_in = int(p["canal"])
        n_out = max(5, n_in * 20 // 55)
        for i in range(len(c)):
            if pos:
                px = _stop_hit(pos, candles[i])
                if px is not None:
                    salir(i, px, "stop"); continue
            if i < n_in or math.isnan(atr[i]):
                continue
            if pos:
                lo, hi = min(l[i - n_out:i]), max(h[i - n_out:i])
                if pos["lado"] == 1 and c[i] < lo:
                    salir(i, c[i], f"cierre bajo el mínimo de {n_out} días")
                elif pos["lado"] == -1 and c[i] > hi:
                    salir(i, c[i], f"cierre sobre el máximo de {n_out} días")
                continue
            hh, ll = max(h[i - n_in:i]), min(l[i - n_in:i])
            side = 1 if c[i] > hh else -1 if c[i] < ll else 0
            if side:
                entrar(i, side, p["atr_mult"])
    elif kind == "rsi2":
        r2, s200, s5 = ta.rsi(c, 2), ta.sma(c, 200), ta.sma(c, 5)
        u = float(p["umbral"])
        for i in range(len(c)):
            if pos:
                px = _stop_hit(pos, candles[i])
                if px is not None:
                    salir(i, px, "stop"); continue
                pos["dias"] += 1
                if (pos["lado"] == 1 and c[i] > s5[i]) or (pos["lado"] == -1 and c[i] < s5[i]):
                    salir(i, c[i], "volvió a la media de 5 días"); continue
                if pos["dias"] >= 10:
                    salir(i, c[i], "10 días sin salida"); continue
                continue
            if math.isnan(s200[i]) or math.isnan(atr[i]):
                continue
            if c[i] > s200[i] and r2[i] < u:
                entrar(i, 1, 3.0)
            elif p["lados"] == "ambos" and c[i] < s200[i] and r2[i] > 100 - u:
                entrar(i, -1, 3.0)
    elif kind in ("tsmom", "faber"):
        fin = _fin_de_mes(t)
        look = int(round(p.get("meses", 12) * 21))
        media = ta.sma(c, int(p["media"])) if kind == "faber" else None
        for i in range(len(c)):
            if pos:
                px = _stop_hit(pos, candles[i])
                if px is not None:
                    salir(i, px, "stop de protección")
            if not fin[i] or math.isnan(atr[i]):
                continue
            if kind == "tsmom":
                if i < look:
                    continue
                side = 1 if c[i] > c[i - look] else -1
                if side == -1 and p.get("lados") == "compra":
                    side = 0
            else:
                if math.isnan(media[i]):
                    continue
                side = 1 if c[i] > media[i] else 0
            if pos and pos["lado"] != side:
                salir(i, c[i], "cambió la señal de fin de mes")
            if pos:   # misma dirección: se mantiene y el stop solo se acerca a favor
                nuevo = c[i] - pos["lado"] * p["atr_mult"] * atr[i]
                pos["stop"] = max(pos["stop"], nuevo) if pos["lado"] == 1 else min(pos["stop"], nuevo)
            elif side:
                entrar(i, side, p["atr_mult"])
    else:
        raise ValueError(f"estrategia desconocida: {kind}")
    return trades, pos


def _sesion_ms(day, perfil):
    tz, (h0, m0), (h1, m1) = SESIONES[perfil]
    z = ZoneInfo(tz)
    a = datetime(day.year, day.month, day.day, h0, m0, tzinfo=z)
    b = datetime(day.year, day.month, day.day, h1, m1, tzinfo=z)
    return int(a.timestamp() * 1000), int(b.timestamp() * 1000)


def _intradia(candles, kind, cost_pct, perfil, p, ahora_ms=None):
    """Una operación como máximo por día; siempre se cierra al final de la sesión (sin swap).
    En vivo (`ahora_ms`), la sesión que todavía no termina no se cierra a la fuerza: queda como posición abierta."""
    if not candles:
        return [], None
    step = 900_000
    h, l, c = [k.h for k in candles], [k.l for k in candles], [k.c for k in candles]
    atr = ta.atr(h, l, c, 14)
    tz = ZoneInfo(SESIONES[perfil][0])
    # índice de velas por día local de la sesión
    dias: dict = {}
    for i, k in enumerate(candles):
        d = datetime.fromtimestamp(k.t / 1000, tz).date()
        dias.setdefault(d, []).append(i)
    trades, pos = [], None
    prev_close = None
    abierta = None
    for d in sorted(dias):
        if d.weekday() >= 5 and perfil != "cripto":
            continue
        s0, s1 = _sesion_ms(d, perfil)
        idx = [i for i in dias[d] if s0 <= candles[i].t < s1]
        if len(idx) < 4:
            prev_close = None
            continue
        if kind == "orb":
            n_or = max(1, int(p["rango_min"]) // 15)
            rng = idx[:n_or]
            hi, lo = max(h[i] for i in rng), min(l[i] for i in rng)
            for j in idx[n_or:]:
                k = candles[j]
                if pos:
                    px = _stop_hit(pos, k)
                    if px is not None:
                        trades.append(_trade(pos, k.t + step, px, "stop", cost_pct, None)); pos = None; break
                    if j == idx[-1]:
                        trades.append(_trade(pos, k.t + step, k.c, "cierre de sesión", cost_pct, None)); pos = None
                    continue
                if j == idx[-1] or k.t + step > s1 - 3_600_000:   # no se entra en la última hora
                    break
                side = 1 if c[j] > hi else -1 if c[j] < lo else 0
                if side:
                    st = (lo if side == 1 else hi) if p["stop"] == "opuesto" else (hi + lo) / 2
                    if abs(c[j] - st) < 3 * c[j] * cost_pct / 100:   # stop tan corto que el costo se come todo
                        break
                    pos = {"lado": side, "entrada": c[j], "stop": st, "stop0": st, "t_in": k.t + step}
            if pos and ahora_ms is not None and ahora_ms < s1:   # en vivo: la sesión sigue
                abierta, pos = pos, None
                break
            if pos:   # sesión sin vela final (feriado corto): se cierra con la última
                j = idx[-1]
                trades.append(_trade(pos, candles[j].t + step, c[j], "cierre de sesión", cost_pct, None)); pos = None
        else:   # momdia
            n1 = int(p["primera_min"]) // 15
            n2 = int(p["ultima_min"]) // 15
            if ahora_ms is not None and ahora_ms < s1:
                # En vivo: la entrada es al cierre de la vela que deja `ultima_min` minutos de sesión.
                entra_ms = s1 - n2 * 60_000
                if prev_close is not None and len(idx) >= n1 and candles[idx[-1]].t + step == entra_ms:
                    r1 = c[idx[n1 - 1]] / prev_close - 1
                    side = 1 if r1 > 0 else -1 if r1 < 0 else 0
                    j0 = idx[-1]
                    if side and not math.isnan(atr[j0]):
                        abierta = {"lado": side, "entrada": c[j0], "stop": c[j0] - side * 2 * atr[j0],
                                   "stop0": c[j0] - side * 2 * atr[j0], "t_in": entra_ms}
                elif prev_close is not None and candles[idx[-1]].t + step > entra_ms and len(idx) > n1:
                    j0 = next((j for j in idx if candles[j].t + step == entra_ms), None)
                    if j0 is not None:
                        r1 = c[idx[n1 - 1]] / prev_close - 1
                        side = 1 if r1 > 0 else -1 if r1 < 0 else 0
                        if side and not math.isnan(atr[j0]):
                            st = c[j0] - side * 2 * atr[j0]
                            abierta = {"lado": side, "entrada": c[j0], "stop": st, "stop0": st, "t_in": entra_ms}
                            for j in idx:
                                if candles[j].t + step <= entra_ms:
                                    continue
                                px = _stop_hit(abierta, candles[j])
                                if px is not None:
                                    trades.append(_trade(abierta, candles[j].t + step, px, "stop", cost_pct, None)); abierta = None; break
                break
            if prev_close is not None and len(idx) > n1 + n2:
                r1 = c[idx[n1 - 1]] / prev_close - 1
                j0 = idx[-n2 - 1]           # entra al cierre de esta vela
                side = 1 if r1 > 0 else -1 if r1 < 0 else 0
                if side and not math.isnan(atr[j0]):
                    st = c[j0] - side * 2 * atr[j0]
                    pos = {"lado": side, "entrada": c[j0], "stop": st, "stop0": st, "t_in": candles[j0].t + step}
                    for j in idx[-n2:]:
                        px = _stop_hit(pos, candles[j])
                        if px is not None:
                            trades.append(_trade(pos, candles[j].t + step, px, "stop", cost_pct, None)); pos = None; break
                    if pos:
                        trades.append(_trade(pos, candles[idx[-1]].t + step, c[idx[-1]], "cierre de sesión", cost_pct, None))
                        pos = None
            prev_close = c[idx[-1]]
    return trades, abierta


# ---------------------------------------------------------------- métricas

def stats(trades):
    rs = [x["r"] for x in trades]
    wins, loss = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    pf = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else (9.99 if wins else 0.0)
    return {"operaciones": len(rs), "aciertos_pct": round(100 * len(wins) / len(rs), 1) if rs else 0.0,
            "profit_factor": round(min(pf, 9.99), 3), "resultado_r": round(sum(rs), 2),
            "media_r": round(sum(rs) / len(rs), 3) if rs else 0.0, "max_caida_r": round(dd, 2)}


def por_bloque(trades, anios=1):
    g: dict = {}
    for x in trades:
        y = datetime.fromtimestamp(x["t_in"] / 1000, timezone.utc).year
        g.setdefault(y - (y % anios) if anios > 1 else y, []).append(x)
    return [{"anio": y, **stats(v)} for y, v in sorted(g.items())]


def _meses(t_ms, n):
    d = datetime.fromtimestamp(t_ms / 1000, timezone.utc)
    m = d.month - 1 + n
    return int(datetime(d.year + m // 12, m % 12 + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def combos(kind):
    g = ESTRATEGIAS[kind]["rejilla"]
    for vals in itertools.product(*g.values()):
        yield dict(zip(g, vals))


def walk_forward(candles, kind, cost_pct, perfil):
    """Elige la variante con la ventana de entrenamiento y la usa en el período siguiente. Devuelve
    (operaciones fuera de muestra, ventanas)."""
    hz = HORIZONTES[ESTRATEGIAS[kind]["horizonte"]]
    sims = [(cb, simulate(candles, kind, cost_pct, perfil, cb)[0]) for cb in combos(kind)]
    default = ESTRATEGIAS[kind]["defaults"]
    start = _meses(candles[0].t, 0)
    test0 = _meses(start, hz["entreno_meses"] + 1)
    end = candles[-1].t
    oos, ventanas = [], []
    while test0 < end:
        test1 = _meses(test0, hz["prueba_meses"])
        tr0 = _meses(test0, -hz["entreno_meses"])
        best, best_score = None, -math.inf
        for cb, tr in sims:
            sel = [x for x in tr if tr0 <= x["t_in"] < test0]
            if len(sel) < max(5, hz["min_ops"] // 4):
                continue
            score = sum(x["r"] for x in sel)
            if score > best_score or (score == best_score and cb == default):
                best, best_score = cb, score
        if best is None:
            best = default
        tr = next(v for cb, v in sims if cb == best)
        got = [x for x in tr if test0 <= x["t_in"] < test1]
        oos += got
        ventanas.append({"desde": datetime.fromtimestamp(test0 / 1000, timezone.utc).strftime("%Y-%m"),
                         "parametros": best, **stats(got)})
        test0 = test1
    return oos, ventanas


def _anual_pct(r_total, anios, riesgo_pct=0.5):
    return round(r_total / anios * riesgo_pct, 2) if anios > 0 else 0.0


def evaluar(candles, kind, cost_pct, perfil):
    """Prueba completa de una estrategia en un activo. Devuelve métricas, veredicto y si se adopta."""
    e = ESTRATEGIAS[kind]
    hz = HORIZONTES[e["horizonte"]]
    anios = (candles[-1].t - candles[0].t) / (365.25 * DAY_MS)
    clasico, _ = simulate(candles, kind, cost_pct, perfil)
    st = stats(clasico)
    pub = int(datetime(e["publicada"] + 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    post = stats([x for x in clasico if x["t_in"] >= pub])
    oos, ventanas = walk_forward(candles, kind, cost_pct, perfil)
    # Referencia: lo mismo sin swap (como sería con un ETF o un futuro, que no cobran financiamiento nocturno).
    sin_swap = stats(simulate(candles, kind, cost_pct, perfil, sin_swap=True)[0]) if e["tf"] == "1d" else None
    so = stats(oos)
    anios_oos = (candles[-1].t - _meses(candles[0].t, hz["entreno_meses"] + 1)) / (365.25 * DAY_MS)
    bloque = 3 if e["horizonte"] == "largo" else 1
    bloques = por_bloque(oos, bloque)
    pos_b = sum(1 for b in bloques if b["resultado_r"] > 0)
    pruebas = {
        "fuera_de_muestra": so["operaciones"] >= hz["min_ops"] and so["profit_factor"] >= hz["min_pf"] and so["resultado_r"] > 0,
        "clasica": st["operaciones"] >= hz["min_ops"] and st["profit_factor"] >= 1.1,
        "anios": bool(bloques) and pos_b >= math.ceil(len(bloques) / 2),
    }
    adoptada = all(pruebas.values())
    txt_b = "bloques de 3 años" if bloque == 3 else "años"
    fallas = {
        "fuera_de_muestra": f"fuera de muestra {so['operaciones']} operaciones, profit factor {so['profit_factor']:.2f}, "
                            f"{so['resultado_r']:+.1f} R (se exige ≥ {hz['min_ops']} y ≥ {hz['min_pf']})",
        "clasica": f"con los parámetros del estudio da profit factor {st['profit_factor']:.2f} en {st['operaciones']} operaciones",
        "anios": f"solo {pos_b} de {len(bloques)} {txt_b} en positivo",
    }
    if adoptada:
        veredicto = (f"Sirve: fuera de muestra {so['operaciones']} operaciones, profit factor {so['profit_factor']:.2f}, "
                     f"{so['resultado_r']:+.1f} R (≈ {_anual_pct(so['resultado_r'], anios_oos):+.1f}% al año con 0,5% de riesgo); "
                     f"{pos_b}/{len(bloques)} {txt_b} positivos.")
    else:
        veredicto = "No sirve: " + "; ".join(fallas[k] for k, ok in pruebas.items() if not ok) + "."
    return {
        "estrategia": kind, "nombre": e["nombre"], "horizonte": e["horizonte"], "fuente": e["fuente"],
        "descripcion": e["descripcion"], "parametros_clasicos": e["defaults"],
        "anios": round(anios, 1), "clasica": st, "despues_de_publicada": {"desde": e["publicada"] + 1, **post},
        "fuera_de_muestra": so, "clasica_sin_swap": sin_swap, "anios_fuera_de_muestra": round(anios_oos, 1),
        "anual_pct_oos": _anual_pct(so["resultado_r"], anios_oos),
        "parametros_vivo": ventanas[-1]["parametros"] if ventanas else e["defaults"],
        "por_bloque": bloques, "ventanas": ventanas, "pruebas": pruebas, "adoptada": adoptada, "veredicto": veredicto,
        "oos": [[x["t_in"], x["t_out"], round(x["r"], 3)] for x in oos],
        "ultimos": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in x.items()} for x in clasico[-5:]],
    }


def cartera(activos: dict, riesgo_pct: float = 0.5) -> dict:
    """Resultado de cada estrategia operada en TODOS los activos a la vez (fuera de muestra), como un fondo de
    tendencia: no se eligen los activos que ganaron. Cada operación arriesga `riesgo_pct` del capital.
    Mide también cuántas posiciones llegan a estar abiertas juntas (el comité hoy permite 2)."""
    out = {}
    for kind, e in ESTRATEGIAS.items():
        trades, ids = [], []
        for aid, v in activos.items():
            r = (v.get("estrategias") or {}).get(kind) or {}
            if r.get("oos"):
                ids.append(aid)
                trades += [(t0, t1, rr, aid) for t0, t1, rr in r["oos"]]
        if not trades:
            continue
        trades.sort(key=lambda x: x[1])
        eq = peak = dd = 0.0
        for x in trades:
            eq += x[2]
            peak = max(peak, eq)
            dd = min(dd, eq - peak)
        ev = sorted([(x[0], 1) for x in trades] + [(x[1], -1) for x in trades])
        cur = mx = 0
        for _, d in ev:
            cur += d
            mx = max(mx, cur)
        t0, t1 = min(x[0] for x in trades), max(x[1] for x in trades)
        anios = max((t1 - t0) / (365.25 * DAY_MS), 0.1)
        años: dict = {}
        for x in trades:
            y = datetime.fromtimestamp(x[1] / 1000, timezone.utc).year
            años[y] = años.get(y, 0.0) + x[2]
        st = stats([{"r": x[2]} for x in trades])
        pos = sum(1 for v in años.values() if v > 0)
        anual = st["resultado_r"] / anios * riesgo_pct
        out[kind] = {"activos": ids, "horizonte": e["horizonte"], **st, "anios": round(anios, 1),
                     "anual_pct": round(anual, 2), "max_caida_pct": round(dd * riesgo_pct, 1),
                     "anios_positivos": pos, "anios_total": len(años),
                     "por_anio": {str(k): round(v, 1) for k, v in sorted(años.items())},
                     "max_posiciones_juntas": mx,
                     "texto": (f"{len(ids)} activos, {st['operaciones']} operaciones, PF {st['profit_factor']:.2f}, "
                               f"{st['resultado_r']:+.0f} R ≈ {anual:+.1f}% al año con {riesgo_pct}% por operación, "
                               f"peor caída {dd * riesgo_pct:.1f}%, {pos}/{len(años)} años positivos, "
                               f"hasta {mx} posiciones juntas")}
    return out


def comprar_y_mantener(candles):
    """Referencia: comprar y no tocar (sin swap, como un ETF). Rentabilidad anual compuesta y peor caída."""
    if len(candles) < 2:
        return {}
    anios = (candles[-1].t - candles[0].t) / (365.25 * DAY_MS)
    cagr = (candles[-1].c / candles[0].c) ** (1 / anios) - 1 if anios > 0 else 0
    peak, dd = candles[0].c, 0.0
    for k in candles:
        peak = max(peak, k.c)
        dd = min(dd, k.c / peak - 1)
    return {"anual_pct": round(100 * cagr, 2), "max_caida_pct": round(100 * dd, 1),
            "desde": datetime.fromtimestamp(candles[0].t / 1000, timezone.utc).strftime("%Y-%m-%d")}


# ---------------------------------------------------------------- en vivo

def en_vivo(candles, kind, cost_pct, perfil, params=None, ahora_ms=None):
    """Qué pasó en la última vela cerrada: entrada, salida, mantener o nada."""
    if not candles:
        return {"evento": "nada"}
    trades, pos = simulate(candles, kind, cost_pct, perfil, params, ahora_ms=ahora_ms)
    step = DAY_MS if ESTRATEGIAS[kind]["tf"] == "1d" else 900_000
    last_close = candles[-1].t + step
    if pos and pos["t_in"] == last_close:
        return {"evento": "entrada", "lado": pos["lado"], "entrada": pos["entrada"], "stop": pos["stop"], "t_in": pos["t_in"]}
    if trades and trades[-1]["t_out"] >= last_close - (step if step == DAY_MS else 0):
        x = trades[-1]
        return {"evento": "salida", "lado": x["lado"], "motivo": x["motivo"], "salida": x["salida"], "t_in": x["t_in"]}
    if pos:
        return {"evento": "mantener", "lado": pos["lado"], "entrada": pos["entrada"], "stop": pos["stop"], "t_in": pos["t_in"]}
    return {"evento": "nada"}


def seguir(log, activo, kind, candles, cost_pct, perfil, params=None, ahora_ms=None):
    """Cierra en el registro las operaciones que la simulación ya cerró (mismas reglas que el backtest)."""
    abiertas = [s for s in log if s["activo"] == activo and s["estrategia"] == kind and s["estado"] == "abierta"]
    if not abiertas or not candles:
        return
    trades, _ = simulate(candles, kind, cost_pct, perfil, params, ahora_ms=ahora_ms)
    por_entrada = {x["t_in"]: x for x in trades}
    for s in abiertas:
        x = por_entrada.get(s["fecha_ms"])
        if x:
            s.update(estado="cerrada", salida=x["salida"], salida_ms=x["t_out"], motivo_salida=x["motivo"], r=x["r"])
            s.pop("precio_actual", None); s.pop("r_abierta", None)
            continue
        after = [k for k in candles if k.t >= s["fecha_ms"]]
        hit = next((k for k in after if (s["lado"] == 1 and k.l <= s["stop"]) or (s["lado"] == -1 and k.h >= s["stop"])), None)
        if hit:
            risk = abs(s["entrada"] - s["stop"]) or 1e-12
            r = ((s["stop"] - s["entrada"]) * s["lado"] - s["entrada"] * cost_pct * DESLIZ / 100) / risk
            s.update(estado="cerrada", salida=s["stop"], salida_ms=hit.t, motivo_salida="stop", r=r)
            continue
        px = candles[-1].c
        s["precio_actual"] = px
        s["r_abierta"] = ((px - s["entrada"]) * s["lado"]) / (abs(s["entrada"] - s["stop"]) or 1e-12)


def adoptadas(horiz: dict, activo: str) -> list[tuple[str, dict]]:
    """(estrategia, resultado) de las que pasaron las pruebas en este activo."""
    est = (((horiz or {}).get("activos") or {}).get(activo) or {}).get("estrategias") or {}
    return [(k, r) for k, r in est.items() if isinstance(r, dict) and r.get("adoptada") and k in ESTRATEGIAS]


# ---------------------------------------------------------------- asignación de largo plazo (ETF, sin apalancamiento)

def _curva_mensual(candles, filtro: int | None, coste_pct: float):
    """Retornos mensuales de estar 100% invertido (filtro None) o solo cuando el cierre de fin de mes supera
    la media de `filtro` días (si no, en efectivo, sin interés). Cada cambio paga el spread."""
    t, c = [k.t for k in candles], [k.c for k in candles]
    fin = _fin_de_mes(t)
    media = ta.sma(c, filtro) if filtro else None
    idx = [i for i in range(len(c)) if fin[i]]
    out, dentro = [], None
    for a, b in zip(idx, idx[1:]):
        quiere = True if not filtro else (not math.isnan(media[a]) and c[a] > media[a])
        r = c[b] / c[a] - 1 if quiere else 0.0
        if dentro is not None and quiere != dentro:
            r -= coste_pct / 100
        dentro = quiere
        mes = datetime.fromtimestamp(t[b] / 1000, timezone.utc).strftime("%Y-%m")
        out.append((mes, r))
    return out


def _resumen(rets):
    if not rets:
        return {}
    eq = peak = 1.0
    dd = 0.0
    for _, r in rets:
        eq *= 1 + r
        peak = max(peak, eq)
        dd = min(dd, eq / peak - 1)
    anios = len(rets) / 12
    anual: dict = {}
    for m, r in rets:
        anual[m[:4]] = anual.get(m[:4], 1.0) * (1 + r)
    return {"anual_pct": round(100 * (eq ** (1 / anios) - 1), 2), "max_caida_pct": round(100 * dd, 1),
            "anios": round(anios, 1), "peor_anio_pct": round(100 * (min(anual.values()) - 1), 1),
            "desde": rets[0][0]}


def asignacion(series: dict, costes: dict, cartera: list[str], carteras: dict | None = None) -> dict:
    """Largo plazo con ETF (sin swap): comprar y mantener contra el filtro de 10 meses de Faber, por activo y
    para carteras de partes iguales rebalanceadas cada mes."""
    out = {"activos": {}, "cartera": {}, "carteras": {}}
    curvas = {}
    for aid, cs in series.items():
        bh = _curva_mensual(cs, None, 0)
        fb = _curva_mensual(cs, 210, costes.get(aid, 0.05))
        curvas[aid] = (dict(bh), dict(fb))
        out["activos"][aid] = {"comprar_y_mantener": _resumen(bh), "filtro_10_meses": _resumen(fb)}
    ids = [a for a in cartera if a in curvas]
    if ids:
        meses = sorted(set.intersection(*[set(curvas[a][0]) for a in ids]))
        for j, nombre in ((0, "comprar_y_mantener"), (1, "filtro_10_meses")):
            out["cartera"][nombre] = _resumen([(m, sum(curvas[a][j][m] for a in ids) / len(ids)) for m in meses])
        out["cartera"]["activos"] = ids
    for nombre_c, ids_c in (carteras or {}).items():
        ids_c = [a for a in ids_c if a in curvas]
        if not ids_c:
            continue
        meses = sorted(set.intersection(*[set(curvas[a][0]) for a in ids_c]))
        out["carteras"][nombre_c] = {"activos": ids_c, **{
            nombre: _resumen([(m, sum(curvas[a][j][m] for a in ids_c) / len(ids_c)) for m in meses])
            for j, nombre in ((0, "comprar_y_mantener"), (1, "filtro_10_meses"))}}
    return out


def simular_mesa(activos: dict, grupos: list[list[str]], max_pos: int = 2, riesgo_pct: float = 0.5) -> dict:
    """Cartera de la mesa con las reglas del comité: solo las estrategias adoptadas, fuera de muestra, como máximo
    `max_pos` posiciones a la vez y nunca dos del mismo grupo (ni del mismo activo)."""
    grupo = {a: i for i, g in enumerate(grupos) for a in g}
    tr = sorted((t0, t1, r, aid) for aid, v in activos.items() for k, e in (v.get("estrategias") or {}).items()
                if isinstance(e, dict) and e.get("adoptada") for t0, t1, r in (e.get("oos") or []))
    if not tr:
        return {}
    abiertas, tomadas = [], []
    for t in tr:
        abiertas = [o for o in abiertas if o[1] > t[0]]
        g = grupo.get(t[3], t[3])
        if len(abiertas) >= max_pos or any(grupo.get(o[3], o[3]) == g for o in abiertas):
            continue
        abiertas.append(t)
        tomadas.append(t)
    tomadas.sort(key=lambda x: x[1])
    eq = peak = dd = 0.0
    anual: dict = {}
    for t in tomadas:
        eq += t[2] * riesgo_pct / 100
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
        y = datetime.fromtimestamp(t[1] / 1000, timezone.utc).year
        anual[y] = anual.get(y, 0.0) + t[2] * riesgo_pct
    anios = (max(t[1] for t in tomadas) - min(t[0] for t in tomadas)) / (365.25 * DAY_MS)
    st = stats([{"r": t[2]} for t in tomadas])
    return {"operaciones": len(tomadas), "profit_factor": st["profit_factor"], "riesgo_pct": riesgo_pct,
            "anual_pct": round(100 * eq / anios, 2), "max_caida_pct": round(100 * dd, 1),
            "anios_positivos": sum(1 for v in anual.values() if v > 0), "anios": len(anual),
            "peor_anio_pct": round(min(anual.values()), 1), "desde": str(min(anual)),
            "activos": sorted({t[3] for t in tomadas})}
