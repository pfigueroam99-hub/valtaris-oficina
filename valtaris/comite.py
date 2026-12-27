"""Comité de riesgo de la cartera: mira todas las mesas juntas antes de dejar pasar una entrada.

Cada analista ve su activo; el comité ve la cartera completa. Reglas (config.toml → [comite]):
  1. Noticias: sin entradas nuevas en un activo 30 min antes y después de un dato de impacto alto que lo mueve.
  2. Correlación: oro y plata (o Brent y WTI) se mueven juntos. Si ya hay una posición en el grupo, no se abre
     otra en el mismo grupo: sería apostar dos veces a lo mismo. Además de los grupos fijos, se mide la correlación
     real de las últimas semanas (retornos de 1 h) y se agrupan los pares que pasen el umbral.
  3. Cartera: máximo de posiciones abiertas a la vez y riesgo abierto total (suma del riesgo hasta el stop).
  4. Topes de pérdida de la cartera: si la demo (señales operables) ya perdió el tope diario o semanal,
     no se abren más entradas hasta el día o la semana siguiente.

La "cartera" que mira el servidor es la de las señales operables del registro (lo que harías si sigues a la mesa).
Tus posiciones reales están en tu bitácora, en tu teléfono: el panel aplica ahí las mismas reglas.
Todo es determinista: mismas entradas, misma respuesta.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import calendario

CL = ZoneInfo("America/Santiago")
DEFAULTS = {"posiciones_max": 2, "riesgo_abierto_max_pct": 1.0, "perdida_diaria_max_pct": 3.0, "perdida_semanal_max_pct": 6.0,
            "minutos_noticias": 30, "correlacion_umbral": 0.7, "grupos": [["ORO", "PLATA"], ["BRENT", "WTI"]]}


def _es(x: float, signo: bool = False) -> str:
    return (f"{x:+.1f}" if signo else f"{x:.1f}").replace(".", ",").replace(",0", "") if not signo else f"{x:+.1f}".replace(".", ",")


def correlaciones(velas: dict[str, list], min_obs: int = 60) -> dict:
    """Correlación de los retornos de 1 h entre cada par de activos (solo horas que ambos tienen)."""
    rets = {}
    for k, cs in velas.items():
        r = {}
        for a, b in zip(cs, cs[1:]):
            if a.c > 0 and b.c > 0 and b.t - a.t <= 3_600_000 * 3:
                r[b.t - b.t % 3_600_000] = math.log(b.c / a.c)   # alineado a la hora: fuentes distintas, mismo reloj
        rets[k] = r
    ids = sorted(rets)
    out = {}
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            ts = sorted(set(rets[a]) & set(rets[b]))[-24 * 30:]
            if len(ts) < min_obs:
                continue
            x, y = [rets[a][t] for t in ts], [rets[b][t] for t in ts]
            mx, my = sum(x) / len(x), sum(y) / len(y)
            sx = math.sqrt(sum((v - mx) ** 2 for v in x))
            sy = math.sqrt(sum((v - my) ** 2 for v in y))
            if sx and sy:
                out[f"{a}|{b}"] = {"a": a, "b": b, "rho": sum((u - mx) * (v - my) for u, v in zip(x, y)) / (sx * sy), "horas": len(ts)}
    return out


def grupos(cfg: dict, corr: dict) -> list[set]:
    """Une los grupos fijos con los pares de correlación alta (en valor absoluto) en grupos conexos."""
    gs = [set(g) for g in cfg["grupos"]]
    gs += [{c["a"], c["b"]} for c in corr.values() if abs(c["rho"]) >= cfg["correlacion_umbral"]]
    merged: list[set] = []
    for g in gs:
        hit = [m for m in merged if m & g]
        for m in hit:
            g |= m
            merged.remove(m)
        merged.append(g)
    return merged


def _grupo_de(activo: str, gs: list[set]) -> set:
    return next((g for g in gs if activo in g), {activo})


def resultado_cartera(log: list[dict], riesgo_pct: float, now_ms: int) -> dict:
    """Resultado de las señales operables cerradas hoy y esta semana (hora de Chile), en % de la cuenta."""
    now = datetime.fromtimestamp(now_ms / 1000, CL)
    dia0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    sem0 = dia0 - timedelta(days=now.weekday())
    hoy = sem = 0.0
    for s in log:
        if s.get("estado") != "cerrada" or not s.get("validada") or s.get("r") is None:
            continue
        t = datetime.fromtimestamp(s["salida_ms"] / 1000, CL)
        if t >= sem0:
            sem += s["r"] * riesgo_pct
            if t >= dia0:
                hoy += s["r"] * riesgo_pct
    return {"hoy_pct": hoy, "semana_pct": sem}


def evaluar(results: list[dict], abiertas: list[dict], eventos: list[dict], velas_1h: dict, cuenta: dict, cfg: dict | None,
            log_cerradas: list[dict], now_ms: int) -> dict:
    """Aplica las reglas a las entradas nuevas de esta pasada (modifica su consenso si se bloquean) y arma el informe."""
    c = {**DEFAULTS, **(cfg or {})}
    riesgo = cuenta.get("riesgo_pct", 0.5)
    corr = correlaciones(velas_1h)
    gs = grupos(c, corr)
    pnl = resultado_cartera(log_cerradas, riesgo, now_ms)
    libro = [{"activo": s["activo"], "lado": s["lado"], "origen": s.get("estrategia", "bollinger"), "riesgo_pct": riesgo}
             for s in abiertas if s.get("validada")]
    # Una vela de 1 h (o diaria) se ve en varias pasadas: la entrada que ya se aprobó no compite consigo misma.
    aprobadas = {(s["activo"], s.get("estrategia"), s.get("fecha_ms")) for s in abiertas if s.get("validada")}
    bloqueos = []

    def motivo(activo: str) -> str | None:
        ev = calendario.bloqueo(eventos, activo, now_ms, c["minutos_noticias"])
        if ev:
            return (f"{ev['nombre']} ({ev['pais']}) a las {calendario.hora_chile(ev['ms'])} hora Chile: "
                    f"sin entradas nuevas {c['minutos_noticias']} min antes y después de un dato de impacto alto.")
        if pnl["hoy_pct"] <= -c["perdida_diaria_max_pct"]:
            return f"La cartera ya pierde {_es(pnl['hoy_pct'])}% hoy (tope −{_es(c['perdida_diaria_max_pct'])}%). Se vuelve mañana."
        if pnl["semana_pct"] <= -c["perdida_semanal_max_pct"]:
            return f"La cartera ya pierde {_es(pnl['semana_pct'])}% esta semana (tope −{_es(c['perdida_semanal_max_pct'])}%). Se vuelve el lunes."
        if len(libro) >= c["posiciones_max"]:
            return f"Ya hay {len(libro)} posiciones abiertas en la cartera (máximo {c['posiciones_max']})."
        if (len(libro) + 1) * riesgo > c["riesgo_abierto_max_pct"] + 1e-9:
            return f"El riesgo abierto pasaría de {_es(c['riesgo_abierto_max_pct'])}% de la cuenta."
        g = _grupo_de(activo, gs)
        same = [p for p in libro if p["activo"] in g]
        if same:
            otro = same[0]["activo"]
            return (f"Ya hay una posición en {otro}, que se mueve junto con {activo} (mismo grupo de correlación): "
                    "sería arriesgar dos veces lo mismo.")
        return None

    # Entradas nuevas de esta pasada: primero las de mayor confianza.
    orden = {"alta": 0, "media": 1, "baja": 2, None: 3}
    candidatas = []
    for res in results:
        if res["consenso"]["decision"] in ("COMPRAR", "VENDER"):
            candidatas.append((res, res["consenso"], "bollinger"))
        for e in res.get("estrategias", []):
            if e["decision"] in ("COMPRAR", "VENDER"):
                candidatas.append((res, e, e["estrategia"]))
    candidatas.sort(key=lambda x: orden.get(x[1].get("confianza"), 3))
    for res, cons, origen in candidatas:
        if (res["id"], origen, cons.get("vela_ms")) in aprobadas:
            continue
        m = motivo(res["id"])
        if m:
            bloqueos.append({"activo": res["id"], "origen": origen, "decision": cons["decision"], "motivo": m})
            cons["comite"] = m
            cons["observacion"] = cons["decision"]
            cons["why"] = f"Comité de riesgo: {m} (Había señal de {cons['decision'].lower()}.)"
            cons["decision"] = "NO OPERAR"
            cons.pop("size", None)
        else:
            libro.append({"activo": res["id"], "lado": cons.get("direction") or (1 if cons["decision"] == "COMPRAR" else -1),
                          "origen": origen, "riesgo_pct": riesgo, "nueva": True})

    expo: dict[str, dict] = {}
    for p in libro:
        e = expo.setdefault(p["activo"], {"activo": p["activo"], "posiciones": 0, "riesgo_pct": 0.0, "lado": 0})
        e["posiciones"] += 1
        e["riesgo_pct"] += p["riesgo_pct"]
        e["lado"] += p["lado"]
    riesgo_total = sum(p["riesgo_pct"] for p in libro)
    altas = sorted((v for v in corr.values() if abs(v["rho"]) >= c["correlacion_umbral"]), key=lambda v: -abs(v["rho"]))
    proximos = [e for e in eventos if e["impacto"] == "alto" and 0 <= e["ms"] - now_ms <= 24 * 3_600_000]
    estado = "rojo" if bloqueos and any("tope" in b["motivo"] for b in bloqueos) else (
        "amarillo" if bloqueos or riesgo_total >= c["riesgo_abierto_max_pct"] or proximos else "verde")
    texto = (f"Cartera: {len(libro)} de {c['posiciones_max']} posiciones, riesgo abierto {_es(riesgo_total)}% de "
             f"{_es(c['riesgo_abierto_max_pct'])}%. Resultado de la demo: hoy {_es(pnl['hoy_pct'], True)}%, semana "
             f"{_es(pnl['semana_pct'], True)}% (topes −{_es(c['perdida_diaria_max_pct'])}% y −{_es(c['perdida_semanal_max_pct'])}%).")
    if proximos:
        texto += f" Próximo dato fuerte: {proximos[0]['nombre']} a las {calendario.hora_chile(proximos[0]['ms'])}."
    return {"generado_ms": now_ms, "reglas": {k: c[k] for k in DEFAULTS if k != "grupos"},
            "grupos": [sorted(g) for g in gs if len(g) > 1], "correlaciones": sorted(corr.values(), key=lambda v: -abs(v["rho"])),
            "correlaciones_altas": altas, "posiciones": libro, "exposicion": sorted(expo.values(), key=lambda e: -e["riesgo_pct"]),
            "riesgo_abierto_pct": riesgo_total, "resultado": pnl, "bloqueos": bloqueos, "estado": estado, "texto": texto}
