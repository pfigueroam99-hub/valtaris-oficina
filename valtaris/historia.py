"""Historial largo de velas de 15 m (2 a 5 años) para el backtest largo y el walk-forward.

Fuentes gratis y sin clave:
  - HistData.com: velas de 1 minuto en un archivo por año (oro, plata, Brent, WTI, S&P 500). Es la más rápida:
    unas 6 descargas por activo para 5 años. Horario EST fijo (UTC−5, sin cambio de hora).
  - Dukascopy (banco suizo): velas de 1 minuto por día para oro, plata, petróleo, S&P 500 y divisas.
    Archivo por día comprimido con LZMA; cada vela son 24 bytes (hora, apertura, cierre, mínimo, máximo, volumen).
  - Binance (espejo data-api.binance.vision) para cripto.

Lo descargado se guarda en datos/historia/<ID>_15m.csv.gz y la próxima vez solo se baja lo nuevo.
GitHub Actions guarda esa carpeta en su caché, así que no se sube al repositorio.
"""
from __future__ import annotations

import csv
import gzip
import io
import lzma
import math
import re
import struct
import urllib.parse
import zipfile
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .data import Candle, resample

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
DUKA = "https://datafeed.dukascopy.com/datafeed/{sym}/{y}/{m:02d}/{d:02d}/BID_candles_min_1.bi5"
DAY_MS = 86_400_000


def _get(url: str, tries: int = 6) -> bytes:
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return b""
            if i == tries - 1:
                raise
        except Exception:
            if i == tries - 1:
                raise
        time.sleep(2 ** i)   # 1, 2, 4, 8, 16 s: Dukascopy corta (503) si se le pide muy rápido
    return b""


def dukascopy_day(sym: str, day: date) -> list[tuple]:
    """Velas de 1 minuto de un día, en enteros sin escalar: (t_ms, o, h, l, c)."""
    raw = _get(DUKA.format(sym=sym, y=day.year, m=day.month - 1, d=day.day))   # el mes empieza en 0
    if not raw:
        return []
    data = lzma.decompress(raw)
    base = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)
    out = []
    for i in range(0, len(data) - 23, 24):
        t, o, c, lo, hi, _v = struct.unpack(">5if", data[i:i + 24])
        out.append((base + t * 1000, o, hi, lo, c))
    return out


def scale_for(raw_price: float, ref_price: float) -> float:
    """Dukascopy guarda precios como enteros (oro ×1000, divisas ×100000…). Elige la potencia de 10
    que deja el precio más cerca del precio de referencia actual."""
    best, err = 1.0, math.inf
    for k in range(0, 7):
        e = abs(math.log10(raw_price / 10 ** k) - math.log10(ref_price))
        if e < err:
            best, err = 10.0 ** k, e
    return best


MAX_FALLIDOS = 0.03   # si falla más del 3% de los días de un tramo, se corta (los datos quedarían con huecos)


def dukascopy(sym: str, start: date, end: date, ref_price: float, workers: int = 4) -> list[Candle]:
    days = [start + timedelta(d) for d in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() != 5]          # el sábado no hay mercado

    def one(d):
        try:
            return dukascopy_day(sym, d)
        except Exception:
            return None

    with ThreadPoolExecutor(workers) as ex:
        chunks = list(ex.map(one, days))
    for i, ch in enumerate(chunks):          # segundo intento, de a uno y con calma, para los días que fallaron
        if ch is None:
            time.sleep(3)
            chunks[i] = one(days[i])
    failed = sum(1 for ch in chunks if ch is None)
    if days and failed > max(3, MAX_FALLIDOS * len(days)):
        raise RuntimeError(f"Dukascopy no respondió {failed} de {len(days)} días")
    rows = [r for ch in chunks if ch for r in ch]
    if not rows:
        return []
    div = scale_for(rows[-1][4], ref_price)
    one = [Candle(t, o / div, h / div, l / div, c / div, t + 59_999) for t, o, h, l, c in rows]
    # Dukascopy rellena minutos sin operaciones con velas planas: se quitan para no inventar movimiento.
    one = [k for k in one if not (k.o == k.h == k.l == k.c)] or one
    return resample(one, 15)


def binance(symbol: str, start_ms: int, end_ms: int) -> list[Candle]:
    import json
    out, t = [], start_ms
    while t < end_ms:
        rows = json.loads(_get(f"https://data-api.binance.vision/api/v3/klines?symbol={symbol}&interval=15m&limit=1000&startTime={t}"))
        if not rows:
            break
        out += [Candle(r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), r[6]) for r in rows]
        t = rows[-1][0] + 900_000
    return out


# ---------- HistData.com ----------
HD_PAGE = "https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair}/{period}"
HD_GET = "https://www.histdata.com/get.php"
EST_MS = 5 * 3_600_000


def _post(url: str, form: dict, referer: str) -> bytes:
    body = urllib.parse.urlencode(form).encode()
    headers = {**UA, "Referer": referer, "Content-Type": "application/x-www-form-urlencoded"}
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=120) as r:
                return r.read()
        except Exception:
            if i == 3:
                raise
            time.sleep(3 * 2 ** i)
    return b""


def histdata_file(pair: str, year: int, month: int | None = None) -> list[Candle]:
    """Un año (o un mes, para el año en curso) de velas de 1 minuto, pasadas a UTC."""
    period = f"{year}/{month}" if month else f"{year}"
    page = HD_PAGE.format(pair=pair.lower(), period=period)
    html = _get(page).decode("utf-8", "replace")
    tk = re.search(r'id="tk"\s+value="([^"]+)"', html) or re.search(r'name="tk"[^>]*value="([^"]+)"', html)
    if not tk:
        raise RuntimeError(f"HistData no tiene {pair} {period}")
    form = {"tk": tk.group(1), "date": str(year), "datemonth": f"{year}{month:02d}" if month else str(year),
            "platform": "ASCII", "timeframe": "M1", "fxpair": pair.upper()}
    raw = _post(HD_GET, form, page)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        text = z.read(name).decode("utf-8", "replace")
    out = []
    for line in text.splitlines():   # 20230102 180000;1825.38;1826.03;1825.38;1825.98;0
        p = line.strip().split(";")
        if len(p) < 5:
            continue
        try:
            t = int(datetime.strptime(p[0], "%Y%m%d %H%M%S").replace(tzinfo=timezone.utc).timestamp() * 1000) + EST_MS
            o, h, l, c = (float(x) for x in p[1:5])
        except ValueError:
            continue
        out.append(Candle(t, o, h, l, c, t + 59_999))
    return out


def _months(candles: list[Candle]) -> dict[tuple[int, int], int]:
    days: dict[tuple[int, int], set] = {}
    for k in candles:
        d = datetime.fromtimestamp(k.t / 1000, timezone.utc)
        days.setdefault((d.year, d.month), set()).add(d.day)
    return {m: len(v) for m, v in days.items()}


def _load_histdata(asset: dict, path: Path, cached: list[Candle], want_from: int, now: datetime,
                   ref_price: float | None, deadline: float | None) -> list[Candle]:
    pair, have = asset["histdata"], _months(cached)
    merged = {k.t: k for k in cached}
    start = datetime.fromtimestamp(want_from / 1000, timezone.utc)
    for y in range(start.year, now.year + 1):
        if y < now.year:
            full = [m for m in range(1, 13) if have.get((y, m), 0) >= 15 or (y == start.year and m < start.month)]
            if len(full) == 12:
                continue
            jobs = [(y, None)]
        else:
            jobs = [(y, m) for m in range(1, now.month) if have.get((y, m), 0) < 15]
        for yy, mm in jobs:
            if deadline and time.time() > deadline:
                raise RuntimeError(f"descarga a medias (falta {yy}): se acabó el tiempo, la próxima corrida sigue")
            try:
                one = histdata_file(pair, yy, mm)
            except Exception as e:
                if mm:   # el mes recién terminado a veces aún no está publicado
                    print(f"[aviso] HistData {pair} {yy}-{mm}: {e}", file=sys.stderr)
                    continue
                # Algunos años no están en un solo archivo: se prueba mes a mes.
                print(f"[aviso] HistData {pair} {yy} completo: {e}. Pruebo por mes.", file=sys.stderr)
                one, ok = [], 0
                for m in range(1, 13):
                    try:
                        one += histdata_file(pair, yy, m)
                        ok += 1
                    except Exception:
                        pass
                if not ok:
                    raise
            if not one:
                continue
            merged.update({k.t: k for k in resample(one, 15)})
            _write(path, [merged[t] for t in sorted(merged)])
    # Lo más reciente (el mes en curso) no está en HistData: se completa con Dukascopy, si se puede.
    if asset.get("dukascopy") and merged:
        last = max(merged)
        try:
            tail = dukascopy(asset["dukascopy"], datetime.fromtimestamp(last / 1000, timezone.utc).date(), now.date(),
                             ref_price or merged[last].c)
            merged.update({k.t: k for k in tail if k.t > last - DAY_MS})
        except Exception as e:
            print(f"[aviso] Dukascopy (días recientes) {asset['id']}: {e}", file=sys.stderr)
    return [merged[t] for t in sorted(merged) if t >= want_from]


# ---------- caché local ----------

def _read(path: Path) -> list[Candle]:
    if not path.exists():
        return []
    with gzip.open(path, "rt") as f:
        return [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), int(r[0]) + 899_999) for r in csv.reader(f)]


def _write(path: Path, candles: list[Candle]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    for k in candles:
        w.writerow([k.t, f"{k.o:.6g}", f"{k.h:.6g}", f"{k.l:.6g}", f"{k.c:.6g}"])
    with gzip.open(path, "wt") as f:
        f.write(buf.getvalue())


def load(asset: dict, years: float, folder: Path, ref_price: float | None = None,
         deadline: float | None = None) -> tuple[str, list[Candle]]:
    """Devuelve (fuente, velas de 15 m cerradas) de los últimos `years` años, usando y actualizando la caché."""
    path = folder / f"{asset['id']}_15m.csv.gz"
    now = datetime.now(timezone.utc)
    want_from = int((now - timedelta(days=365.25 * years)).timestamp() * 1000)
    cached = [k for k in _read(path) if k.t >= want_from]
    # Si la caché empieza tarde, se vuelve a bajar todo; si no, solo desde el último día guardado.
    since = cached[-1].t - DAY_MS if cached and cached[0].t <= want_from + 7 * DAY_MS else want_from
    keep = [k for k in cached if k.t < since] if since != want_from else []
    if asset.get("histdata"):
        src = "HistData"
        keep, new = [], _load_histdata(asset, path, cached, want_from, now, ref_price, deadline)
    elif asset.get("dukascopy"):
        src = "Dukascopy"
        ref = ref_price or (cached[-1].c if cached else None)
        if ref is None:
            raise RuntimeError("no hay precio de referencia para escalar los datos de Dukascopy")
        # Por tramos de 60 días, guardando la caché después de cada uno: si Dukascopy se corta a mitad,
        # la próxima corrida sigue desde donde quedó en vez de empezar de cero.
        new, day, last = [], datetime.fromtimestamp(since / 1000, timezone.utc).date(), now.date()
        while day <= last:
            if deadline and time.time() > deadline:
                raise RuntimeError(f"descarga a medias (llegó a {day}): se acabó el tiempo de esta corrida, "
                                   "la próxima sigue desde aquí")
            to = min(day + timedelta(59), last)
            new += dukascopy(asset["dukascopy"], day, to, ref)
            part = {k.t: k for k in keep}
            part.update({k.t: k for k in new})
            _write(path, [part[t] for t in sorted(part)])
            day = to + timedelta(1)
    elif asset.get("binance"):
        src = "Binance"
        new = binance(asset["binance"], since, int(now.timestamp() * 1000))
    else:
        raise RuntimeError("sin fuente de historial largo (agrega 'histdata', 'dukascopy' o 'binance' en config.toml)")
    merged = {k.t: k for k in keep}
    merged.update({k.t: k for k in new})
    candles = [merged[t] for t in sorted(merged)]
    now_ms = int(now.timestamp() * 1000)
    candles = [k for k in candles if k.ct < now_ms]
    if candles:
        _write(path, candles)
    print(f"historia {asset['id']}: {len(candles)} velas desde {src} ({len(new)} nuevas)", file=sys.stderr)
    return src, candles
