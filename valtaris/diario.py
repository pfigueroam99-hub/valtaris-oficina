"""Historial diario largo (hasta 20 años) para las estrategias de mediano y largo plazo.

Fuentes gratis y sin clave, en este orden:
  - Binance (espejo data-api.binance.vision) para cripto: velas diarias desde 2017.
  - Dukascopy: un archivo de velas diarias por año ({año}/BID_candles_day_1.bi5); si no está,
    velas de 1 hora por mes ({año}/{mes-1}/BID_candles_hour_1.bi5) que se juntan por día.
  - Yahoo Finance (gráfico diario) como último recurso.
Se guarda en datos/diario/<ID>_1d.csv.gz y la próxima vez solo se baja lo nuevo.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import lzma
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path

from .data import Candle
from .historia import _get, scale_for

DAY_MS = 86_400_000
DUKA_DAY = "https://datafeed.dukascopy.com/datafeed/{sym}/{y}/BID_candles_day_1.bi5"
DUKA_HOUR = "https://datafeed.dukascopy.com/datafeed/{sym}/{y}/{m:02d}/BID_candles_hour_1.bi5"
YAHOO = {"ORO": "GC=F", "PLATA": "SI=F", "BRENT": "BZ=F", "WTI": "CL=F", "USDCLP": "CLP=X", "BTC": "BTC-USD", "SP500": "^GSPC"}


def _bi5(raw: bytes, base_ms: int) -> list[tuple]:
    if not raw:
        return []
    data = lzma.decompress(raw)
    out = []
    for i in range(0, len(data) - 23, 24):
        t, o, c, lo, hi, _v = struct.unpack(">5if", data[i:i + 24])
        out.append((base_ms + t * 1000, o, hi, lo, c))
    return out


def _to_day(rows: list[tuple]) -> list[tuple]:
    d: dict[int, list] = {}
    for t, o, h, l, c in rows:
        if o == h == l == c:       # relleno plano (fin de semana o sin operaciones)
            continue
        t0 = t - t % DAY_MS
        if t0 in d:
            x = d[t0]
            x[2], x[3], x[4] = max(x[2], h), min(x[3], l), c
        else:
            d[t0] = [t0, o, h, l, c]
    return [tuple(d[k]) for k in sorted(d)]


def dukascopy_diario(sym: str, y0: int, y1: int, ref: float) -> list[Candle]:
    rows: list[tuple] = []
    for y in range(y0, y1 + 1):
        base = int(datetime(y, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        got = []
        try:
            got = _bi5(_get(DUKA_DAY.format(sym=sym, y=y)), base)
        except Exception as e:
            print(f"[aviso] Dukascopy día {sym} {y}: {e}", file=sys.stderr)
        last_month = 12 if y < datetime.now(timezone.utc).year else datetime.now(timezone.utc).month
        if len(got) < 150 * (last_month / 12):   # año incompleto o sin archivo diario: por horas
            got = []
            for m in range(1, last_month + 1):
                mb = int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)
                try:
                    got += _bi5(_get(DUKA_HOUR.format(sym=sym, y=y, m=m - 1)), mb)
                except Exception as e:
                    print(f"[aviso] Dukascopy hora {sym} {y}-{m}: {e}", file=sys.stderr)
        rows += _to_day(got)
    if not rows:
        return []
    div = scale_for(rows[-1][4], ref)
    return [Candle(t, o / div, h / div, l / div, c / div, t + DAY_MS - 1) for t, o, h, l, c in rows]


def actualizar(asset: dict, cached: list[Candle], ref: float) -> list[Candle]:
    """Velas diarias desde la última guardada: meses completos por hora y el mes en curso con los archivos
    de 1 minuto por día (Dukascopy no publica el archivo por hora del mes que no ha terminado)."""
    from datetime import date, timedelta
    from .historia import dukascopy as duka_15m
    from .horizontes import resample_dia
    desde = datetime.fromtimestamp(cached[-1].t / 1000, timezone.utc).date() - timedelta(3)
    if asset.get("binance"):
        return binance_diario(asset["binance"], int(datetime(desde.year, desde.month, desde.day, tzinfo=timezone.utc).timestamp() * 1000))
    if not asset.get("dukascopy"):
        raise RuntimeError("sin fuente para actualizar")
    hoy = datetime.now(timezone.utc).date()
    return resample_dia(duka_15m(asset["dukascopy"], desde, hoy, ref))


def binance_diario(symbol: str, since_ms: int) -> list[Candle]:
    out, t = [], since_ms
    while True:
        rows = json.loads(_get(f"https://data-api.binance.vision/api/v3/klines?symbol={symbol}&interval=1d&limit=1000&startTime={t}"))
        if not rows:
            break
        out += [Candle(r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), r[0] + DAY_MS - 1) for r in rows]
        if len(rows) < 1000:
            break
        t = rows[-1][0] + DAY_MS
    return out


def yahoo_diario(sym: str, since_ms: int) -> list[Candle]:
    import urllib.parse
    now = int(datetime.now(timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
           f"?period1={since_ms // 1000}&period2={now}&interval=1d")
    j = json.loads(_get(url))["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    out = []
    for i, ts in enumerate(j["timestamp"]):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        t0 = ts * 1000 - (ts * 1000) % DAY_MS
        out.append(Candle(t0, o, h, l, c, t0 + DAY_MS - 1))
    return out


def load(asset: dict, years: float, folder: Path, ref: float | None) -> tuple[str, list[Candle]]:
    path = folder / f"{asset['id']}_1d.csv.gz"
    now = datetime.now(timezone.utc)
    since = int(now.timestamp() * 1000 - years * 365.25 * DAY_MS)
    cached = _read(path)
    if cached and cached[0].t <= since + 30 * DAY_MS:
        if now.timestamp() * 1000 - cached[-1].t < 2 * DAY_MS:
            return "caché", [k for k in cached if k.t >= since]
        try:   # solo lo nuevo
            nuevo = actualizar(asset, cached, ref or cached[-1].c)
            merged = {k.t: k for k in cached}
            merged.update({k.t: k for k in nuevo})
            out = [merged[t] for t in sorted(merged) if t >= since and merged[t].ct < now.timestamp() * 1000]
            _write(path, out)
            return "caché + nuevo", out
        except Exception as e:
            print(f"[aviso] diario {asset['id']}: no se pudo actualizar ({e}); bajo todo de nuevo", file=sys.stderr)
    src, out, errs = "", [], []
    tries = []
    if asset.get("binance"):
        tries.append(("Binance", lambda: binance_diario(asset["binance"], since)))
    if asset.get("dukascopy") and ref:
        y0 = datetime.fromtimestamp(since / 1000, timezone.utc).year
        tries.append(("Dukascopy", lambda: dukascopy_diario(asset["dukascopy"], y0, now.year, ref)))
    if asset["id"] in YAHOO:
        tries.append(("Yahoo", lambda: yahoo_diario(YAHOO[asset["id"]], since)))
    for name, fn in tries:
        try:
            out = fn()
            if len(out) > 500:
                src = name
                break
            errs.append(f"{name}: {len(out)} velas")
        except Exception as e:
            errs.append(f"{name}: {e}")
    if not out:
        raise RuntimeError("sin historial diario: " + " | ".join(errs))
    now_ms = int(now.timestamp() * 1000)
    out = [k for k in out if k.t >= since and k.ct < now_ms]
    if out and src == "Dukascopy" and now_ms - out[-1].t > 2 * DAY_MS:
        # El archivo por hora del mes en curso todavía no existe: los últimos días salen de los archivos por minuto.
        try:
            merged = {k.t: k for k in out}
            merged.update({k.t: k for k in actualizar(asset, out, ref)})
            out = [merged[t] for t in sorted(merged) if merged[t].ct < now_ms]
        except Exception as e:
            print(f"[aviso] diario {asset['id']}: no se pudieron completar los últimos días ({e})", file=sys.stderr)
    _write(path, out)
    print(f"diario {asset['id']}: {len(out)} velas desde {src} ({' | '.join(errs) or 'ok'})", file=sys.stderr)
    return src, out


def _read(path: Path) -> list[Candle]:
    if not path.exists():
        return []
    with gzip.open(path, "rt") as f:
        return [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), int(r[0]) + DAY_MS - 1) for r in csv.reader(f)]


def _write(path: Path, candles: list[Candle]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    for k in candles:
        w.writerow([k.t, f"{k.o:.8g}", f"{k.h:.8g}", f"{k.l:.8g}", f"{k.c:.8g}"])
    with gzip.open(path, "wt") as f:
        f.write(buf.getvalue())
