"""Calendario económico: datos que mueven el mercado (Fed, empleo de EE. UU., inventarios de petróleo, IPC de Chile).

Fuentes:
  1. Calendario semanal público de ForexFactory (JSON gratis, sin clave): todos los datos de EE. UU.,
     Europa, China, etc., con su impacto (alto, medio, bajo). Se baja como mucho cada 6 horas.
  2. Reglas fijas como respaldo y para lo que ese calendario no trae: reuniones de la Fed (fechas oficiales),
     empleo de EE. UU. (primer viernes), inventarios de crudo de la EIA (miércoles) e IPC de Chile (INE, día 8).

Para qué sirve en la mesa:
  - El comité de riesgo NO deja abrir entradas nuevas en un activo desde 30 minutos antes hasta 30 minutos
    después de un dato de impacto alto que lo afecta (la reversión a la media se rompe con las noticias).
  - Telegram avisa una hora antes de cada dato de impacto alto.
  - El reporte de las 8:00 lista los datos del día en hora de Chile.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
NY, CL = ZoneInfo("America/New_York"), ZoneInfo("America/Santiago")
REFRESCO_MS = 6 * 3_600_000

# Fechas oficiales de las reuniones de la Fed (día de la decisión, 14:00 de Nueva York).
# Fuente: federalreserve.gov, calendario revisado del 12-11-2026. Actualizar cada año.
FOMC = ["2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
        "2027-10-27", "2027-11-17", "2028-01-26"]

# Qué activos mueve cada moneda o tema. Los de impacto alto de EE. UU. mueven a casi todo.
AFECTA = {
    "USD": ["ORO", "PLATA", "SP500", "NASDAQ", "USDJPY", "USDCLP", "BTC", "BRENT", "WTI"],
    "JPY": ["USDJPY"],
    "CLP": ["USDCLP"],
    "CNY": ["ORO", "PLATA", "BRENT", "WTI", "USDCLP"],   # China: demanda de materias primas y cobre (peso chileno)
    "PETROLEO": ["BRENT", "WTI"],
}
# Datos de impacto medio que igual son clave para algún activo.
TITULOS_CLAVE = {"crude oil inventories": "PETROLEO", "opec": "PETROLEO"}


def _get(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return json.loads(r.read())


def _ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def _evento(nombre: str, pais: str, cuando: datetime, impacto: str, fuente: str, tema: str | None = None, **kw) -> dict:
    activos = AFECTA.get(tema or pais, [])
    return {"nombre": nombre, "pais": pais, "ms": _ms(cuando), "impacto": impacto, "activos": activos, "fuente": fuente,
            "clave": f"{pais}:{nombre}@{_ms(cuando)}", **{k: v for k, v in kw.items() if v not in (None, "")}}


def forexfactory(raw: list[dict]) -> list[dict]:
    """Convierte el JSON de ForexFactory en eventos de la mesa (impacto alto, o medio si es un dato clave)."""
    out = []
    for e in raw:
        try:
            cuando = datetime.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        titulo, pais, imp = e.get("title", ""), e.get("country", ""), (e.get("impact") or "").lower()
        tema = next((t for k, t in TITULOS_CLAVE.items() if k in titulo.lower()), None)
        if imp == "high" and pais in AFECTA:
            out.append(_evento(titulo, pais, cuando, "alto", "ForexFactory", tema if tema else None,
                               pronostico=e.get("forecast"), anterior=e.get("previous")))
        elif tema:
            out.append(_evento(titulo, pais, cuando, "alto" if imp == "high" else "medio", "ForexFactory", tema,
                               pronostico=e.get("forecast"), anterior=e.get("previous")))
    return out


def _primer_viernes(y: int, m: int) -> date:
    d = date(y, m, 1)
    return d + timedelta((4 - d.weekday()) % 7)


def _habil(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(1)
    return d


def reglas(desde: date, dias: int = 14) -> list[dict]:
    """Eventos que se pueden calcular sin internet. Sirven de respaldo y para Chile."""
    out, hasta = [], desde + timedelta(dias)
    for s in FOMC:
        d = date.fromisoformat(s)
        if desde <= d <= hasta:
            out.append(_evento("Decisión de tasas de la Fed (FOMC)", "USD", datetime.combine(d, dtime(14, 0), NY), "alto", "Reglas"))
    meses = {(desde.year, desde.month), (hasta.year, hasta.month)}
    for y, m in sorted(meses):
        nfp = _primer_viernes(y, m)
        if desde <= nfp <= hasta:
            out.append(_evento("Empleo de EE. UU. (nóminas no agrícolas)", "USD", datetime.combine(nfp, dtime(8, 30), NY), "alto", "Reglas"))
        ipc = _habil(date(y, m, 8))   # el INE publica el IPC el día 8 (o el hábil siguiente) a las 8:00
        if desde <= ipc <= hasta:
            out.append(_evento("IPC de Chile (INE)", "CLP", datetime.combine(ipc, dtime(8, 0), CL), "alto", "Reglas"))
    d = desde
    while d <= hasta:
        if d.weekday() == 2:   # miércoles 10:30 de Nueva York
            out.append(_evento("Inventarios de crudo de EE. UU. (EIA)", "USD", datetime.combine(d, dtime(10, 30), NY), "medio",
                               "Reglas", "PETROLEO"))
        d += timedelta(1)
    return out


def _mezclar(ff: list[dict], fijos: list[dict]) -> list[dict]:
    """ForexFactory manda; de las reglas solo se agregan los eventos que no estén ya (misma hora ±2 h y mismo tema)."""
    out = list(ff)
    for e in fijos:
        dup = any(abs(x["ms"] - e["ms"]) <= 7_200_000 and set(x["activos"]) & set(e["activos"]) and
                  (x["pais"] == e["pais"]) and _parecido(x["nombre"], e["nombre"]) for x in ff)
        if not dup:
            out.append(e)
    return sorted(out, key=lambda x: x["ms"])


def _parecido(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    pares = [("fomc", "fed"), ("federal funds", "fed"), ("non-farm", "empleo"), ("crude", "crudo"), ("cpi", "ipc")]
    return any((x in a and y in b) or (x in b and y in a) for x, y in pares) or a == b


def snapshot(cache: dict, now_ms: int, demo: bool = False) -> dict:
    """Devuelve {"generado_ms", "fuente", "eventos": [...]} con 14 días de eventos. Usa la caché si es reciente."""
    hoy = datetime.fromtimestamp(now_ms / 1000, CL).date()
    ff, fuente = cache.get("_ff", []), cache.get("fuente", "Reglas")
    if not demo and now_ms - cache.get("ff_ms", 0) >= REFRESCO_MS:
        try:
            ff = forexfactory(_get(FF_URL))
            fuente, cache["ff_ms"] = "ForexFactory + reglas", now_ms
        except Exception as e:
            print(f"[aviso] calendario ForexFactory: {type(e).__name__}; se usan las reglas fijas")
            fuente = "Reglas (ForexFactory no respondió)" if not ff else fuente
    eventos = _mezclar(ff, reglas(hoy - timedelta(1), 14))
    eventos = [e for e in eventos if e["ms"] >= now_ms - 86_400_000]
    return {"generado_ms": now_ms, "fuente": fuente, "ff_ms": cache.get("ff_ms", 0), "_ff": ff, "eventos": eventos}


def bloqueo(eventos: list[dict], activo: str, now_ms: int, minutos: int = 30) -> dict | None:
    """Evento de impacto alto que afecta al activo y está a menos de `minutos` (antes o después)."""
    for e in eventos:
        if e["impacto"] == "alto" and activo in e["activos"] and abs(e["ms"] - now_ms) <= minutos * 60_000:
            return e
    return None


def proximos(eventos: list[dict], now_ms: int, minutos: int) -> list[dict]:
    return [e for e in eventos if e["impacto"] == "alto" and 0 < e["ms"] - now_ms <= minutos * 60_000]


def hora_chile(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, CL).strftime("%H:%M")


def del_dia(eventos: list[dict], dia: date) -> list[dict]:
    return [e for e in eventos if datetime.fromtimestamp(e["ms"] / 1000, CL).date() == dia]


def aviso(e: dict, now_ms: int) -> str:
    mins = max(1, round((e["ms"] - now_ms) / 60_000))
    extra = []
    if e.get("pronostico"):
        extra.append(f"esperado {e['pronostico']}")
    if e.get("anterior"):
        extra.append(f"anterior {e['anterior']}")
    return (f"📅 En {mins} min ({hora_chile(e['ms'])} hora Chile): {e['nombre']} ({e['pais']})"
            + (f" · {', '.join(extra)}" if extra else "") +
            f"\nMueve: {', '.join(e['activos'])}. La mesa no abre entradas nuevas en esos activos 30 min antes y después."
            "\nSi tienes una posición abierta en ellos, revisa que el stop esté puesto.")
