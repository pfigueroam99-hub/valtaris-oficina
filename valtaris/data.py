"""Descarga de velas públicas, sin claves. Prueba varias fuentes en orden.

GitHub Actions corre en EE. UU., donde api.binance.com responde 451, por eso
primero se usa el espejo público data-api.binance.vision y luego Coinbase.
"""
from __future__ import annotations

import json
import time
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
    req = urllib.request.Request(url, headers={"User-Agent": "valtaris-oficina/1.0"})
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


def sources(asset: dict):
    if asset.get("binance"):
        yield "Binance", lambda tf, n: _binance("data-api.binance.vision", asset["binance"], tf, n)
        yield "Binance", lambda tf, n: _binance("api.binance.com", asset["binance"], tf, n)
    if asset.get("coinbase"):
        yield "Coinbase", lambda tf, n: _coinbase(asset["coinbase"], tf, n)


def closed_only(candles: list[Candle], now_ms: int | None = None) -> list[Candle]:
    """Quita la vela que todavía se está formando: las señales solo valen al cierre."""
    now_ms = now_ms or int(time.time() * 1000)
    return [k for k in candles if k.ct < now_ms]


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
