"""Mesas por tipo de activo: cada mesa tiene su jefe y un especialista con nombre por mercado.

Cómo se organiza (decisión de Pato, 15-12-2026):
  - Cada mesa vigila solo sus mercados, en cada pasada de run.py (cada 15 minutos, todo el día).
  - Un especialista solo puede dar señales operables con las estrategias que pasaron la prueba de 5 años
    (walk-forward, fuera de muestra) EN SU ACTIVO. Si ninguna pasó, el activo queda en "solo observación".
  - Cada mesa propone activos nuevos de su sector (los "candidatos", que vienen de la canasta de config.toml).
    Se prueban con la misma prueba; si pasan, la mesa lo propone y Pato decide si se suma a [[activos]].
  - El riesgo no cambia: 0,5% por operación, límite de pérdida diaria y el comité de la cartera (correlaciones)
    siguen mandando sobre todas las mesas. El jefe general consolida lo que dicen los jefes de mesa.

Todo es determinista (plantillas fijas, sin IA).
"""
from __future__ import annotations

from . import estrategias, horizontes, revision

SEÑAL = {"COMPRAR", "VENDER", "CERRAR", "MANTENER"}


def validar(cfg: dict) -> list[str]:
    """Errores de configuración: cada activo y cada candidato debe estar en una sola mesa y tener especialista."""
    errs = []
    activos = {a["id"] for a in cfg.get("activos", [])}
    canasta = {c["id"] for c in cfg.get("canasta", [])}
    vistos: dict[str, str] = {}
    for m in cfg.get("mesas", []):
        for campo in ("id", "nombre", "jefe"):
            if not m.get(campo):
                errs.append(f"mesa sin '{campo}': {m}")
        esp = m.get("especialistas") or {}
        for aid in list(m.get("activos", [])) + list(m.get("candidatos", [])):
            if aid in vistos:
                errs.append(f"{aid} está en dos mesas ({vistos[aid]} y {m.get('id')})")
            vistos[aid] = m.get("id", "?")
            if not esp.get(aid):
                errs.append(f"{aid} no tiene especialista en la mesa {m.get('id')}")
        for aid in m.get("activos", []):
            if aid not in activos:
                errs.append(f"{aid} (mesa {m.get('id')}) no está en [[activos]]")
        for aid in m.get("candidatos", []):
            if aid not in canasta:
                errs.append(f"candidato {aid} (mesa {m.get('id')}) no está en [[canasta]]")
    for aid in activos - set(vistos):
        errs.append(f"{aid} no está asignado a ninguna mesa")
    return errs


def aprobadas(asset: dict, horiz: dict, lab: dict, long_eval: dict, rev: dict | None = None) -> list[dict]:
    """Estrategias que pasaron la prueba de años en este activo. Cada una: nombre, origen y si está activa."""
    aid, out = asset["id"], []
    for kind, r in horizontes.adoptadas(horiz, aid):
        e = horizontes.ESTRATEGIAS[kind]
        hz = horizontes.HORIZONTES[e["horizonte"]]["nombre"].lower()
        out.append({"estrategia": kind, "nombre": f"{e['nombre']} ({hz})", "apagada": revision.apagada(rev, aid, kind)})
    for kind, r in ((lab or {}).get(aid) or {}).items():
        if isinstance(r, dict) and r.get("adoptada") and kind in estrategias.ESTRATEGIAS:
            out.append({"estrategia": kind, "nombre": f"{estrategias.ESTRATEGIAS[kind]['nombre']} (1 h)",
                        "apagada": revision.apagada(rev, aid, kind)})
    lv = ((long_eval or {}).get("activos") or {}).get(aid) or {}
    if lv.get("validada_larga") and asset.get("reversion", True):
        out.append({"estrategia": "reversion", "nombre": "Reversión a la media (Bollinger, 15 min)",
                    "apagada": revision.apagada(rev, aid, "reversion")})
    return out


def _candidato(cid: str, horiz: dict) -> dict:
    row = ((horiz or {}).get("activos") or {}).get(cid) or {}
    est = {k: r for k, r in (row.get("estrategias") or {}).items() if isinstance(r, dict)}
    ok = [horizontes.ESTRATEGIAS[k]["nombre"] for k, r in est.items() if r.get("adoptada") and k in horizontes.ESTRATEGIAS]
    if ok:
        return {"estado": "aprobado", "texto": f"Pasó la prueba de 5 años con {', '.join(ok)}. "
                                               "La mesa propone sumarlo: falta tu OK para operarlo."}
    if est:
        return {"estado": "no_paso", "texto": "Probado: ninguna estrategia pasó la prueba de años. Se vuelve a probar cada domingo."}
    return {"estado": "en_prueba", "texto": "Todavía sin resultado de la prueba de 5 años (corre los domingos)."}


def _lectura(res: dict | None) -> tuple[str, str]:
    """(decisión, texto corto) de lo que dice ahora el especialista de un activo."""
    if not res:
        return "SIN DATOS", "Sin datos en esta pasada."
    for e in res.get("estrategias") or []:
        if e.get("decision") in SEÑAL:
            return e["decision"], e.get("why", "")
    c = res.get("consenso") or {}
    if c.get("decision") in SEÑAL:
        return c["decision"], c.get("why", "")
    if c.get("observacion"):
        return "OBSERVACION", f"Señal técnica de {c['observacion'].lower()} sin validar: no se opera."
    return "NADA", "Sin señal: vigilando."


def resumen(cfg: dict, results: list[dict], horiz: dict, lab: dict, long_eval: dict, rev: dict | None = None) -> list[dict]:
    """Estado de cada mesa para el panel y para el jefe general."""
    by_res = {r["id"]: r for r in results}
    by_cfg = {a["id"]: a for a in cfg.get("activos", [])}
    nombres = {c["id"]: c.get("nombre", c["id"]) for c in cfg.get("canasta", [])}
    out = []
    for m in cfg.get("mesas", []):
        esp = m.get("especialistas") or {}
        activos = []
        for aid in m.get("activos", []):
            asset = by_cfg.get(aid, {"id": aid})
            apr = aprobadas(asset, horiz, lab, long_eval, rev)
            vivas = [a for a in apr if not a["apagada"]]
            dec, txt = _lectura(by_res.get(aid))
            activos.append({"id": aid, "nombre": asset.get("nombre", aid), "especialista": esp.get(aid, "—"),
                            "estado": "operativo" if vivas else "observacion", "aprobadas": apr,
                            "decision": dec, "texto": txt})
        cands = [{"id": c, "nombre": nombres.get(c, c), "especialista": esp.get(c, "—"), **_candidato(c, horiz)}
                 for c in m.get("candidatos", [])]
        out.append({"id": m["id"], "nombre": m["nombre"], "jefe": m["jefe"], "sector": m.get("sector", ""),
                    "activos": activos, "candidatos": cands, "texto": texto_jefe(m, activos, cands)})
    return out


def texto_jefe(m: dict, activos: list[dict], cands: list[dict]) -> str:
    """Lo que el jefe de mesa le reporta al jefe general."""
    partes = []
    for a in activos:
        if a["estado"] == "operativo":
            est = ", ".join(x["nombre"] for x in a["aprobadas"] if not x["apagada"])
            partes.append(f"{a['nombre']} operativo con {est}")
        else:
            partes.append(f"{a['nombre']} solo en observación (ninguna estrategia pasó la prueba de 5 años)")
    señales = [f"{a['nombre']}: {a['decision'].lower()}" for a in activos if a["decision"] in SEÑAL]
    txt = f"{m['nombre']} ({m['jefe']}): " + ("; ".join(partes) + ". " if partes else "aún sin mercados operativos. ")
    txt += ("Ahora: " + ", ".join(señales) + "." if señales else "Sin señales ahora.")
    ok = [c["nombre"] for c in cands if c["estado"] == "aprobado"]
    if ok:
        txt += f" Propone sumar: {', '.join(ok)} (pasó la prueba)."
    return txt


def firma(mesas: list[dict], asset_id: str) -> str | None:
    """Encabezado para los avisos de Telegram: qué mesa y qué especialista lo envía."""
    for m in mesas:
        for a in m["activos"]:
            if a["id"] == asset_id:
                return f"{m['nombre']} · {a['especialista']} (jefe de mesa: {m['jefe']})"
    return None
