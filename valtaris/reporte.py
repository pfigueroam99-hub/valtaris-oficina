"""Reportes del jefe de mesa por Telegram: plan del día (8:00 de Chile, lunes a viernes) y balance de la semana
(viernes 18:00 de Chile). Plantillas fijas, sin IA. Se envían una sola vez: la fecha queda en estado.json."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import calendario

CL = ZoneInfo("America/Santiago")
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def toca(state: dict, now_ms: int, cfg: dict | None = None) -> list[str]:
    """Qué reportes corresponde enviar ahora (y no se enviaron todavía)."""
    c = {"hora_diario": 8, "hora_semanal": 18, **(cfg or {})}
    now = datetime.fromtimestamp(now_ms / 1000, CL)
    out = []
    hoy = now.date().isoformat()
    # Ventana de 3 horas: si GitHub se atrasa, igual sale; si se cae toda la mañana, no llega un "plan" a las 15:00.
    if now.weekday() < 5 and c["hora_diario"] <= now.hour < c["hora_diario"] + 3 and state.get("_reporte_diario") != hoy:
        out.append("diario")
    if now.weekday() == 4 and c["hora_semanal"] <= now.hour < c["hora_semanal"] + 4 and state.get("_reporte_semanal") != hoy:
        out.append("semanal")
    return out


def _pct(x) -> str:
    return "s/d" if x is None else f"{x:+.1f}%".replace(".", ",")


def _r(x) -> str:
    return f"{x:+.1f} R".replace(".", ",")


def diario(ultimo: dict, comite: dict, cal: dict, sesiones: dict, forward: dict, estrategias: dict, panel_url: str | None,
           now_ms: int) -> str:
    now = datetime.fromtimestamp(now_ms / 1000, CL)
    j = ultimo.get("jefe") or {}
    activos = ultimo.get("activos") or []
    validados = [a for a in activos if (a.get("backtest") or {}).get("validada")]
    L = [f"☀️ Valtaris · plan del {DIAS[now.weekday()]} {now:%d-%m}", "", j.get("contexto", "")]
    L += ["", "🎯 Qué opera la mesa hoy"]
    if validados:
        for a in validados:
            s = (sesiones.get(a["id"]) or {})
            mejor = next((x for x in s.get("sesiones", []) if x["id"] in s.get("conviene", [])), None)
            hora = f" · mejor horario {mejor['chile']}" if mejor else ""
            L.append(f"• {a['activo_xtb']}: reversión Bollinger validada{hora}. Ahora: {a['consenso']['decision'].lower()}.")
    else:
        L.append("• Ningún activo tiene la reversión validada en los últimos 90 días: hoy solo observación.")
    adopt = [(aid, k) for aid, v in (estrategias.get("activos") or {}).items() for k, e in v.items()
             if isinstance(e, dict) and e.get("adoptada") and (e.get("pruebas") or {}).get("walk_forward") is True]
    if adopt:
        L.append("• Estrategias nuevas activas: " + ", ".join(f"{k} en {aid}" for aid, k in adopt) + ".")
    for x in (j.get("acciones") or []):
        if x["tipo"] in ("COMPRAR", "VENDER", "MANTENER"):
            L.append(f"• {x['texto']}")
    if j.get("mesas"):
        L += ["", "🏢 Reporte de las mesas", j.get("equipo", "")] + [f"• {t}" for t in j["mesas"]]
    ev = calendario.del_dia(cal.get("eventos", []), now.date())
    L += ["", "📅 Datos de hoy (hora Chile)"]
    if ev:
        for e in ev[:8]:
            L.append(f"• {calendario.hora_chile(e['ms'])} {e['nombre']} ({e['pais']}, impacto {e['impacto']}) → {', '.join(e['activos'])}")
        L.append("  La mesa no abre entradas en esos activos 30 min antes y después de los de impacto alto.")
    else:
        L.append("• Sin datos fuertes en el calendario.")
    L += ["", "🛡️ Comité de riesgo", comite.get("texto", "")]
    altas = comite.get("correlaciones_altas") or []
    if altas:
        L.append("Se mueven juntos: " + ", ".join(f"{c['a']}–{c['b']} ({c['rho']:+.2f})".replace(".", ",") for c in altas[:3]) +
                 ". No abras los dos a la vez.")
    sem = (forward.get("por_semana") or [{}])[0] if forward.get("por_semana") else {}
    v = forward.get("validadas") or {}
    if v.get("operaciones"):
        L.append(f"Demo acumulada (señales operables): {v['operaciones']} operaciones, {_r(v['resultado_r'])} ({_pct(v.get('cuenta_pct'))} de la cuenta).")
    L += ["", "Regla de la casa: stop puesto antes de confirmar y anota cada orden en la bitácora del panel."]
    if panel_url:
        L.append(panel_url + "mesa.html")
    return "\n".join(x for x in L if x is not None)


def _semana(log: list[dict], now_ms: int) -> list[dict]:
    now = datetime.fromtimestamp(now_ms / 1000, CL)
    ini = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return [s for s in log if s.get("estado") == "cerrada" and s.get("r") is not None
            and datetime.fromtimestamp(s["salida_ms"] / 1000, CL) >= ini]


def semanal(senales: list[dict], senales_estr: list[dict], riesgo_pct: float, cal: dict, estrategias: dict,
            panel_url: str | None, now_ms: int) -> str:
    now = datetime.fromtimestamp(now_ms / 1000, CL)
    todas = _semana(senales, now_ms) + _semana(senales_estr, now_ms)
    op = [s for s in todas if s.get("validada")]
    obs = [s for s in todas if not s.get("validada")]
    L = [f"📊 Valtaris · balance de la semana (al {now:%d-%m})", ""]
    if op:
        rs = [s["r"] for s in op]
        gan = [r for r in rs if r > 0]
        pf = sum(gan) / -sum(r for r in rs if r <= 0) if any(r <= 0 for r in rs) and sum(r for r in rs if r <= 0) < 0 else None
        L.append(f"Señales operables: {len(rs)} cerradas, {len(gan)} ganadas, {_r(sum(rs))} = {_pct(sum(rs) * riesgo_pct)} de la cuenta"
                 + (f", profit factor {pf:.2f}".replace(".", ",") if pf else "") + ".")
        por: dict[str, list] = {}
        for s in op:
            por.setdefault(s["activo"] + (f" ({s['estrategia']})" if s.get("estrategia") else ""), []).append(s["r"])
        for k, v in sorted(por.items(), key=lambda kv: -sum(kv[1])):
            L.append(f"• {k}: {len(v)} op., {_r(sum(v))}")
        mejor, peor = max(op, key=lambda s: s["r"]), min(op, key=lambda s: s["r"])
        L.append(f"Mejor: {mejor['activo']} {_r(mejor['r'])}. Peor: {peor['activo']} {_r(peor['r'])}.")
    else:
        L.append("Esta semana no se cerró ninguna señal operable.")
    if obs:
        L.append(f"Señales de observación (no operables): {len(obs)}, {_r(sum(s['r'] for s in obs))}. Sirven para ver si un activo merece validarse.")
    abiertas = [s for s in senales + senales_estr if s.get("estado") == "abierta" and s.get("validada")]
    if abiertas:
        L.append(f"Quedan {len(abiertas)} abiertas para el fin de semana: " + ", ".join(s["activo"] for s in abiertas) +
                 ". Ojo con el hueco del lunes (el stop puede saltar más lejos).")
    adopt = [(aid, e["nombre"]) for aid, v in (estrategias.get("activos") or {}).items() for e in v.values()
             if isinstance(e, dict) and e.get("adoptada") and (e.get("pruebas") or {}).get("walk_forward") is True]
    L += ["", "🧪 Laboratorio de estrategias: " + (", ".join(f"{n} en {a}" for a, n in adopt) + " adoptadas."
                                                  if adopt else "ninguna estrategia nueva pasó las pruebas todavía.")]
    prox = [e for e in cal.get("eventos", []) if e["impacto"] == "alto" and 0 < e["ms"] - now_ms <= 10 * 86_400_000]
    if prox:
        L += ["", "📅 Próximos datos fuertes:"]
        for e in prox[:6]:
            d = datetime.fromtimestamp(e["ms"] / 1000, CL)
            L.append(f"• {DIAS[d.weekday()]} {d:%d-%m %H:%M}: {e['nombre']} ({e['pais']})")
    L += ["", "Compara con tu bitácora: si tu resultado real se aleja de la demo, revisa entradas tarde o stops movidos."]
    if panel_url:
        L.append(panel_url + "mesa.html")
    return "\n".join(L)
