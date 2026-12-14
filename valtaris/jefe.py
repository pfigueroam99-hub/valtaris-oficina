"""Jefe de traders: resume en lenguaje simple lo que dicen todas las mesas. Plantillas fijas, sin IA."""
from __future__ import annotations

from .agents.base import n


def _pct(q: dict | None) -> str:
    v = (q or {}).get("cambio_pct")
    return "s/d" if v is None else f"{v:+.2f}%".replace(".", ",")


def resumen(activos: list[dict], mercado: dict) -> dict:
    macro = mercado.get("macro", {})
    acciones, foco = [], []
    for a in activos:
        c = a["consenso"]
        d = c["decision"]
        if d in ("COMPRAR", "VENDER"):
            acciones.append({"activo": a["id"], "texto": f"{d} {a['activo_xtb']} en {n(c['entry'])}, stop {n(c['sl'])}, "
                                                         f"take profit {n(c['tp'])} (confianza {c['confianza']}).", "tipo": d})
        elif d == "CERRAR":
            acciones.append({"activo": a["id"], "texto": f"CERRAR la posición de {a['activo_xtb']}.", "tipo": d})
        elif d == "MANTENER":
            acciones.append({"activo": a["id"], "texto": f"MANTENER {a['activo_xtb']}: stop {n(c['sl'])}, salida en la media {n(c['tp'])}.", "tipo": d})
        elif c.get("observacion"):
            acciones.append({"activo": a["id"], "texto": f"Observación en {a['activo_xtb']}: señal técnica de {c['observacion'].lower()} "
                                                         f"en {n(c['entry'])} (stop {n(c['sl'])}, TP {n(c['tp'])}), sin validar. No operar.", "tipo": "OBS"})
        fund = next((o for o in a["agentes"] if o["agent"] == "fundamental"), None)
        tec = next((o for o in a["agentes"] if o["agent"] == "tendencia"), None)
        bias = {1: "alcista", -1: "bajista"}.get((fund or {}).get("direction"), "neutral")
        tend = {1: "alcista", -1: "bajista"}.get((tec or {}).get("direction"), "lateral")
        foco.append(f"{a['nombre']}: {n(a['precio_fuente'])} ({_pct(macro.get(a.get('macro_id') or ''))} en el día), "
                    f"tendencia {tend}, sesgo fundamental {bias}. Decisión: {d.lower()}.")
    vix = (macro.get("vix") or {}).get("precio")
    tono = ("con nervios en el mercado" if vix and vix >= 22 else "con el mercado tranquilo" if vix and vix <= 15 else "con volatilidad normal")
    dxy, clp = macro.get("dxy"), macro.get("usdclp")
    contexto = (f"Arrancamos {tono} (VIX {n(vix) if vix else 's/d'}). El dólar global (DXY) va {_pct(dxy)} y el dólar en Chile "
                f"cotiza {n((clp or {}).get('precio') or 0)} pesos ({_pct(clp)}). S&P 500 {_pct(macro.get('spx'))}, "
                f"tasa 10 años EE. UU. {n((macro.get('us10y') or {}).get('precio') or 0)}%.")
    hay = [x for x in acciones if x["tipo"] in ("COMPRAR", "VENDER")]
    titular = (f"Hay {len(hay)} operación{'es' if len(hay) != 1 else ''} lista{'s' if len(hay) != 1 else ''} para ejecutar"
               if hay else "Hoy, por ahora, la mesa no tiene entradas validadas: paciencia")
    cierre = ("Regla de la casa: stop puesto antes de confirmar, máximo 2 posiciones (nunca dos que se muevan juntos), fuera del mercado si el día va −3% y anota todo en la bitácora."
              if hay else "Seguimos vigilando cada 15 minutos. Si aparece una señal validada, llega por Telegram.")
    return {"titular": titular, "contexto": contexto, "foco": foco, "acciones": acciones, "cierre": cierre}
