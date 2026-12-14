"""Revisión semanal del jefe de mesa (viernes, hora de Chile): lo que prometía el backtest contra lo que pasó.

Para cada estrategia en cada activo (reversión Bollinger de 15 m y, si fueron adoptadas, tendencia y ruptura de 1 h):
  - Esperado: el backtest de 90 días (reversión) o el laboratorio de 5 años (tendencia y ruptura).
  - Real: las señales que la demo siguió solas hasta su salida (docs/data/senales*.json), con las mismas reglas.
  - Se compara: operaciones, % de aciertos, profit factor, R promedio y la desviación contra lo esperado.

Veredicto (reglas fijas, sin IA):
  - "falta muestra": menos de MIN_OPS operaciones cerradas. Se sigue midiendo, no se cambia nada.
  - "apagar": con muestra suficiente, profit factor < PF_APAGAR, o el R promedio quedó más de 2 errores estándar bajo
    lo esperado y el resultado total es negativo. La estrategia pasa a SOLO OBSERVACIÓN en ese activo: sigue anotándose
    en la demo, pero no pide órdenes. Es reversible: si en una revisión siguiente vuelve a rendir, se reactiva.
  - "vigilar": rinde menos de lo esperado, pero todavía no para apagarla.
  - "mantener": rinde como se esperaba o mejor.

Tu bitácora real (lo que ejecutaste en XTB) se guarda solo en tu teléfono, así que esa comparación la hace el panel
(página Mesa → Revisión semanal), junto a esta.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .reporte import CL, _pct, _r

MIN_OPS = 10            # operaciones cerradas para opinar
PF_APAGAR = 0.8         # bajo esto se apaga
PF_REACTIVAR = 1.1      # una apagada vuelve si recupera esto (y no queda bajo lo esperado)
MAX_HISTORIAL = 26      # medio año de revisiones

NOMBRES = {"reversion": "Reversión Bollinger (15 m)", "tendencia": "Tendencia (1 h)", "ruptura": "Ruptura (1 h)"}


def _n(x, fmt: str) -> str:
    return "s/d" if x is None else format(x, fmt).replace(".", ",")


def bonito(clave: str) -> str:
    activo, kind = clave.split(":", 1)
    return f"{activo} ({ {'reversion': 'reversión'}.get(kind, kind)})"


def _clave(activo: str, kind: str) -> str:
    return f"{activo}:{kind}"


def _met(rs: list[float]) -> dict:
    n = len(rs)
    wins, loss = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    pf = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else None
    media = sum(rs) / n if n else None
    sd = math.sqrt(sum((r - media) ** 2 for r in rs) / (n - 1)) if n > 1 else None
    return {"operaciones": n, "ganadas": len(wins), "aciertos_pct": 100 * len(wins) / n if n else None,
            "profit_factor": pf, "media_r": media, "resultado_r": sum(rs), "desv_r": sd}


def _pf(m: dict) -> float | None:
    if not m.get("operaciones"):
        return None
    if m.get("profit_factor") is not None:
        return m["profit_factor"]
    return 9.99 if (m.get("resultado_r") or 0) > 0 else 0.0


def _esperado(activo: str, kind: str, backtest: dict, lab: dict) -> dict | None:
    if kind == "reversion":
        b = backtest.get(activo) or {}
        if b.get("media_r") is None:
            return None
        return {"fuente": "backtest 90 días", "operaciones": b.get("operaciones"), "aciertos_pct": b.get("aciertos_pct"),
                "profit_factor": b.get("profit_factor"), "media_r": b.get("media_r")}
    e = ((lab.get("activos") or {}).get(activo) or {}).get(kind) or {}
    t = e.get("total") or {}
    if t.get("media_r") is None:
        return None
    return {"fuente": "laboratorio 5 años", "operaciones": t.get("operaciones"), "aciertos_pct": t.get("aciertos_pct"),
            "profit_factor": t.get("profit_factor"), "media_r": t.get("media_r")}


def _veredicto(real: dict, esp: dict | None, estaba_apagada: bool) -> tuple[str, str]:
    n = real["operaciones"]
    if n < MIN_OPS:
        if estaba_apagada:
            return "apagar", f"Sigue apagada: {n} operaciones desde que se mide, faltan {MIN_OPS} para volver a juzgarla."
        return "falta muestra", f"Solo {n} de {MIN_OPS} operaciones cerradas: todavía no se puede juzgar."
    pf, media = _pf(real), real["media_r"]
    se = (real["desv_r"] or 0) / math.sqrt(n)
    bajo = esp is not None and esp.get("media_r") is not None and media < esp["media_r"] - 2 * se
    txt_pf = f"profit factor {_n(pf, '.2f')}"
    txt_esp = (f", se esperaba {_n(esp['media_r'], '+.2f')} R por operación y dio {_n(media, '+.2f')} R"
               if esp and esp.get("media_r") is not None else "")
    if pf < PF_APAGAR or (bajo and real["resultado_r"] < 0):
        return "apagar", f"No rinde: {txt_pf}{txt_esp}. Pasa a solo observación hasta que se recupere."
    if estaba_apagada and (pf < PF_REACTIVAR or bajo):
        return "apagar", f"Sigue apagada: {txt_pf}{txt_esp}. Vuelve con profit factor ≥ {_n(PF_REACTIVAR, '.1f')}."
    if bajo or pf < 1.0:
        return "vigilar", f"Rinde menos de lo esperado ({txt_pf}{txt_esp}). Se mantiene, pero se mira la próxima semana."
    if estaba_apagada:
        return "mantener", f"Se recuperó ({txt_pf}{txt_esp}): vuelve a pedir órdenes."
    return "mantener", f"Rinde como se esperaba ({txt_pf}{txt_esp})."


def revisar(senales: list[dict], senales_estr: list[dict], backtest: dict, lab: dict, activos: list[str],
            anterior: dict | None, riesgo_pct: float, now_ms: int) -> dict:
    """Arma la revisión de la semana. `anterior` es el revision.json previo (para saber qué estaba apagado)."""
    apagadas_antes = set((anterior or {}).get("apagadas") or [])
    now = datetime.fromtimestamp(now_ms / 1000, CL)
    ini_sem = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    ini_ms = int(ini_sem.timestamp() * 1000)

    grupos: dict[str, list[dict]] = {}
    for s in senales:
        grupos.setdefault(_clave(s["activo"], "reversion"), []).append(s)
    for s in senales_estr:
        grupos.setdefault(_clave(s["activo"], s.get("estrategia", "?")), []).append(s)
    # Toda estrategia en uso aparece, aunque todavía no tenga señales: reversión en cada activo y las adoptadas.
    for a in activos:
        grupos.setdefault(_clave(a, "reversion"), [])
        for kind, e in ((lab.get("activos") or {}).get(a) or {}).items():
            if isinstance(e, dict) and e.get("adoptada"):
                grupos.setdefault(_clave(a, kind), [])
    for k in apagadas_antes:
        grupos.setdefault(k, [])

    filas = []
    for clave, rows in grupos.items():
        activo, kind = clave.split(":", 1)
        cerradas = [s for s in rows if s.get("estado") == "cerrada" and s.get("r") is not None]
        real = _met([s["r"] for s in cerradas])
        semana = _met([s["r"] for s in cerradas if (s.get("salida_ms") or 0) >= ini_ms])
        esp = _esperado(activo, kind, backtest, lab)
        ver, motivo = _veredicto(real, esp, clave in apagadas_antes)
        dev = real["media_r"] - esp["media_r"] if esp and esp.get("media_r") is not None and real["media_r"] is not None else None
        filas.append({"clave": clave, "activo": activo, "estrategia": kind, "nombre": NOMBRES.get(kind, kind),
                      "real": real, "semana": semana, "esperado": esp, "desviacion_r": dev,
                      "abiertas": sum(1 for s in rows if s.get("estado") == "abierta"),
                      "veredicto": ver, "motivo": motivo})
    orden = {"apagar": 0, "vigilar": 1, "mantener": 2, "falta muestra": 3}
    filas.sort(key=lambda f: (orden[f["veredicto"]], -f["real"]["operaciones"], f["clave"]))

    todas = [s["r"] for rows in grupos.values() for s in rows
             if s.get("estado") == "cerrada" and s.get("r") is not None and s.get("validada")]
    sem = [s["r"] for rows in grupos.values() for s in rows if s.get("estado") == "cerrada" and s.get("r") is not None
           and s.get("validada") and (s.get("salida_ms") or 0) >= ini_ms]
    apagadas = sorted(f["clave"] for f in filas if f["veredicto"] == "apagar")
    return {
        "generado_ms": now_ms, "semana_desde": ini_sem.date().isoformat(), "riesgo_pct": riesgo_pct,
        "reglas": {"min_operaciones": MIN_OPS, "pf_apagar": PF_APAGAR, "pf_reactivar": PF_REACTIVAR},
        "cartera": {"total": _met(todas), "semana": _met(sem)},
        "filas": filas, "apagadas": apagadas,
        "nuevas_apagadas": sorted(set(apagadas) - apagadas_antes),
        "reactivadas": sorted(apagadas_antes - set(apagadas)),
    }


def guardar(rev: dict, anterior: dict | None) -> dict:
    """revision.json: la revisión actual, la lista de apagadas (la lee run.py) y un historial corto."""
    hist = list((anterior or {}).get("historial") or [])
    hist.insert(0, {"generado_ms": rev["generado_ms"], "semana_desde": rev["semana_desde"], "cartera": rev["cartera"],
                    "apagadas": rev["apagadas"]})
    return {**rev, "historial": hist[:MAX_HISTORIAL]}


def apagada(rev: dict | None, activo: str, kind: str) -> bool:
    return _clave(activo, kind) in set((rev or {}).get("apagadas") or [])


def texto(rev: dict, panel_url: str | None) -> str:
    """Mensaje de Telegram, en simple."""
    now = datetime.fromtimestamp(rev["generado_ms"] / 1000, CL)
    rp = rev.get("riesgo_pct") or 0.5
    L = [f"🧑‍💼 Valtaris · revisión semanal del jefe ({now:%d-%m})", "",
         "Comparo lo que prometía el backtest con lo que hicieron las señales de verdad en la demo."]
    c, s = rev["cartera"]["total"], rev["cartera"]["semana"]
    if c["operaciones"]:
        L.append(f"Señales operables desde el inicio: {c['operaciones']} cerradas, {_n(c['aciertos_pct'], '.0f')}% de aciertos, "
                 f"profit factor {_n(_pf(c), '.2f')}, {_r(c['resultado_r'])} ({_pct(c['resultado_r'] * rp)} de la cuenta).")
        L.append(f"Esta semana: {s['operaciones']} cerradas, {_r(s['resultado_r'])}.")
    else:
        L.append("Todavía no se cerró ninguna señal operable: la revisión de verdad empieza con 20 o 30 operaciones.")
    icon = {"apagar": "🔴", "vigilar": "🟡", "mantener": "🟢", "falta muestra": "⚪"}
    con_datos = [f for f in rev["filas"] if f["real"]["operaciones"] or f["veredicto"] == "apagar"]
    if con_datos:
        L += ["", "Por estrategia (real vs esperado):"]
        for f in con_datos[:12]:
            r, e = f["real"], f["esperado"] or {}
            linea = f"{icon[f['veredicto']]} {f['activo']} · {f['nombre']}: {r['operaciones']} op."
            if r["operaciones"]:
                linea += f", {_n(r['aciertos_pct'], '.0f')}% aciertos, {_n(r['media_r'], '+.2f')} R por operación"
                if e.get("media_r") is not None:
                    linea += f" (esperado {_n(e['media_r'], '+.2f')})"
            L.append(linea)
            L.append(f"   {f['motivo']}")
    sin = [f for f in rev["filas"] if not f["real"]["operaciones"] and f["veredicto"] != "apagar"]
    if sin:
        L.append("⚪ Sin operaciones cerradas todavía: " + ", ".join(bonito(f['clave']) for f in sin[:10]) + ".")
    L.append("")
    if rev["nuevas_apagadas"]:
        L.append("🔴 Apago desde ahora (solo observación, no pido órdenes): " + ", ".join(map(bonito, rev["nuevas_apagadas"])) + ".")
    if rev["reactivadas"]:
        L.append("🟢 Vuelven a operar: " + ", ".join(map(bonito, rev["reactivadas"])) + ".")
    if not rev["nuevas_apagadas"] and not rev["reactivadas"]:
        L.append("Sin cambios: no apago ni reactivo nada esta semana.")
    L += ["", "Tu parte: abre la página Mesa → Revisión semanal. Ahí se suma tu bitácora de XTB y ves si ejecutas igual que la demo."]
    if panel_url:
        L.append(panel_url + "mesa.html#revision")
    return "\n".join(L)
