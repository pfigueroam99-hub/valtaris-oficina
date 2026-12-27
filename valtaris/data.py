"""Descarga de velas públicas, sin claves. Prueba varias fuentes en orden.

GitHub Actions corre en EE. UU., donde api.binance.com responde 451, por eso
primero se usa el espejo público data-api.binance.vision y luego Coinbase.
"""
from __future__ import annotations

import json
import math
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

TF_SECONDS = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}


@dataclass
class Candle:
    t: int      # apertura, ms
    o: float
    h: float
    l: float
    c: float
    ct: int     # cierre, ms


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _binance(host: str, symbol: str, tf: str, limit: int) -> list[Candle]:
    rows = _get(f"https://{host}/api/v3/klines?symbol={symbol}&interval={tf}&limit={limit}")
    return [Candle(r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), r[6]) for r in rows]


def _coinbase(product: str, tf: str, limit: int) -> list[Candle]:
    g = TF_SECONDS[tf]
    rows = _get(f"https://api.exchange.coinbase.com/products/{product}/candles?granularity={g}")
    rows = sorted(rows, key=lambda r: r[0])[-limit:]
    # Coinbase: [time, low, high, open, close, volume]
    return [Candle(r[0] * 1000, float(r[3]), float(r[2]), float(r[1]), float(r[4]), (r[0] + g) * 1000 - 1) for r in rows]


CNBC_BARS = "https://ts-api.cnbc.com/harmony/app/bars/{sym}/{iv}/{start}/{end}/adjusted/EST5EDT.json"


def _cnbc_raw(symbol: str, iv: str, days: float) -> list[Candle]:
    """Velas de CNBC (gratis, sin clave). iv: 5M o 1H. Devuelve velas con hora de apertura en ms."""
    import datetime as dt
    # CNBC corta las velas desde el minuto de la consulta: pedidas a las 14:31, las de 1 h van de :31 a :31. Con la
    # consulta redondeada a la hora, todas las pasadas ven las mismas velas (en punto), igual que el backtest.
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
    fmt = "%Y%m%d%H%M%S"
    url = CNBC_BARS.format(sym=urllib.parse.quote(symbol), iv=iv,
                           start=(now - dt.timedelta(hours=math.ceil(days * 24))).strftime(fmt), end=(now + dt.timedelta(hours=1)).strftime(fmt))
    bars = _get(url)["barData"]["priceBars"]
    step = {"5M": 300_000, "1H": 3_600_000}[iv]
    out = []
    for b in bars:
        t = int(b["tradeTimeinMills"])
        out.append(Candle(t, float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"]), t + step - 1))
    return out


def resample(candles: list[Candle], minutes: int) -> list[Candle]:
    """Agrupa velas cortas en velas de `minutes` minutos (alineadas a la hora UTC)."""
    ms = minutes * 60_000
    out: list[Candle] = []
    for k in candles:
        t0 = k.t - k.t % ms
        if out and out[-1].t == t0:
            o = out[-1]
            out[-1] = Candle(o.t, o.o, max(o.h, k.h), min(o.l, k.l), k.c, t0 + ms - 1)
        else:
            out.append(Candle(t0, k.o, k.h, k.l, k.c, t0 + ms - 1))
    return out


def _cnbc(symbol: str, tf: str, limit: int) -> list[Candle]:
    if tf == "1h":
        velas = _cnbc_raw(symbol, "1H", max(limit / 20, 10))
        fuera = sum(1 for k in velas if k.t % 3_600_000)
        if fuera > len(velas) * 0.05:   # mejor sin datos que con velas corridas: darían señales falsas
            raise RuntimeError(f"velas de 1 h de {symbol} fuera de la hora en punto ({fuera} de {len(velas)})")
        return [k for k in velas if k.t % 3_600_000 == 0][-limit:]
    minutes = TF_SECONDS[tf] // 60
    # Los mercados de futuros cierran fines de semana: pide días de sobra.
    days = max(limit * minutes / 1440 * 1.6, 4)
    return resample(_cnbc_raw(symbol, "5M", days), minutes)[-limit:]


def sources(asset: dict):
    if asset.get("binance"):
        yield "Binance", lambda tf, n: _binance("data-api.binance.vision", asset["binance"], tf, n)
        yield "Binance", lambda tf, n: _binance("api.binance.com", asset["binance"], tf, n)
    if asset.get("cnbc"):
        yield "CNBC", lambda tf, n: _cnbc(asset["cnbc"], tf, n)
    if asset.get("coinbase"):
        yield "Coinbase", lambda tf, n: _coinbase(asset["coinbase"], tf, n)


def closed_only(candles: list[Candle], now_ms: int | None = None) -> list[Candle]:
    """Quita la vela que todavía se está formando: las señales solo valen al cierre."""
    now_ms = now_ms or int(time.time() * 1000)
    return [k for k in candles if k.ct < now_ms]


def history(asset: dict, tf: str, days: int) -> list[Candle]:
    """Historial largo para el backtest (unos 90 días)."""
    n = int(days * 86400 / TF_SECONDS[tf])
    if asset.get("cnbc"):
        return closed_only(_cnbc(asset["cnbc"], tf, n))
    if asset.get("binance"):
        out: list[Candle] = []
        end = None
        while len(out) < n:
            url = f"https://data-api.binance.vision/api/v3/klines?symbol={asset['binance']}&interval={tf}&limit=1000"
            if end:
                url += f"&endTime={end}"
            rows = _get(url)
            if not rows:
                break
            chunk = [Candle(r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), r[6]) for r in rows]
            out = chunk + out
            end = chunk[0].t - 1
        return closed_only(out[-n:])
    raise RuntimeError("Sin fuente de historial")


def load(asset: dict, timeframes: dict[str, int]) -> tuple[str, dict[str, list[Candle]]]:
    """Devuelve (nombre_fuente, {temporalidad: velas_cerradas}). Usa la misma fuente para todo."""
    errors = []
    for name, fetch in sources(asset):
        try:
            out = {tf: closed_only(fetch(tf, n)) for tf, n in timeframes.items()}
            if all(len(v) > 50 for v in out.values()):
                return name, out
            errors.append(f"{name}: pocas velas")
        except Exception as e:  # red caída, 451, JSON raro…
            errors.append(f"{name}: {e}")
    raise RuntimeError("Ninguna fuente respondió para " + asset["id"] + " · " + " | ".join(errors))
