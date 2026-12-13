"""Indicadores técnicos con las mismas fórmulas que TradingView (ta.*).

Todas las funciones reciben listas de floats y devuelven listas del mismo largo,
con NaN donde todavía no hay datos suficientes.
"""
from __future__ import annotations

import math

NAN = float("nan")


def sma(a: list[float], n: int) -> list[float]:
    out = []
    for i in range(len(a)):
        out.append(NAN if i < n - 1 else sum(a[i - n + 1 : i + 1]) / n)
    return out


def stdev(a: list[float], n: int) -> list[float]:
    """Desviación estándar poblacional, igual que ta.stdev de TradingView."""
    out = []
    for i in range(len(a)):
        if i < n - 1:
            out.append(NAN)
            continue
        w = a[i - n + 1 : i + 1]
        m = sum(w) / n
        out.append(math.sqrt(sum((x - m) ** 2 for x in w) / n))
    return out


def ema(a: list[float], n: int) -> list[float]:
    k = 2 / (n + 1)
    out, prev = [], NAN
    for i, x in enumerate(a):
        if i < n - 1:
            out.append(NAN)
            continue
        prev = sum(a[:n]) / n if i == n - 1 else x * k + prev * (1 - k)
        out.append(prev)
    return out


def rma(a: list[float], n: int) -> list[float]:
    """Media de Wilder (ta.rma). Ignora los NaN iniciales."""
    out, prev, count, acc = [], NAN, 0, 0.0
    for x in a:
        if math.isnan(x):
            out.append(NAN)
            continue
        if count < n:
            acc += x
            count += 1
            if count == n:
                prev = acc / n
            out.append(prev if count == n else NAN)
            continue
        prev = (prev * (n - 1) + x) / n
        out.append(prev)
    return out


def true_range(h, l, c):
    return [h[0] - l[0]] + [
        max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))
    ]


def atr(h, l, c, n=14):
    return rma(true_range(h, l, c), n)


def adx(h, l, c, n=14):
    """Devuelve (adx, +DI, -DI) como ta.dmi(n, n)."""
    pdm, mdm = [NAN], [NAN]
    for i in range(1, len(h)):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
    tr = rma([NAN] + true_range(h, l, c)[1:], n)
    p, m = rma(pdm, n), rma(mdm, n)
    pdi = [100 * a / b if b else NAN for a, b in zip(p, tr)]
    mdi = [100 * a / b if b else NAN for a, b in zip(m, tr)]
    dx = []
    for a, b in zip(pdi, mdi):
        s = a + b
        dx.append(NAN if math.isnan(s) else (0.0 if s == 0 else 100 * abs(a - b) / s))
    return rma(dx, n), pdi, mdi


def rsi(c, n=14):
    gains, losses = [NAN], [NAN]
    for i in range(1, len(c)):
        ch = c[i] - c[i - 1]
        gains.append(max(ch, 0.0))
        losses.append(max(-ch, 0.0))
    ag, ad = rma(gains, n), rma(losses, n)
    return [100.0 if d == 0 else 100 - 100 / (1 + g / d) for g, d in zip(ag, ad)]


def macd_hist(c, fast=12, slow=26, signal=9):
    f, s = ema(c, fast), ema(c, slow)
    m = [a - b for a, b in zip(f, s)]
    first = next(i for i, x in enumerate(m) if not math.isnan(x))
    sig = [NAN] * first + ema(m[first:], signal)
    return [a - b for a, b in zip(m, sig)]


def median(a):
    s = sorted(x for x in a if not math.isnan(x))
    return s[len(s) // 2] if s else NAN
