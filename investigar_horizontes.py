"""Valtaris · estrategias por perfil (intradía, mediano y largo plazo), probadas con años de historia.

Uso:
  python investigar_horizontes.py                 todos los activos; escribe docs/data/horizontes.json
  python investigar_horizontes.py --solo ORO,SP500
  python investigar_horizontes.py --demo          velas simuladas, sin internet (para probar el código)

Las estrategias y las pruebas están en valtaris/horizontes.py. Solo se marcan "adoptada" las que ganan
fuera de muestra con los costos de XTB. GitHub Actions lo corre cada domingo (.github/workflows/horizontes.yml).
"""
from __future__ import annotations

import argparse
import random
import sys
import time
import tomllib
from pathlib import Path

from valtaris import data, diario, historia, horizontes, renta, store
from valtaris.data import Candle

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data" / "horizontes.json"
CACHE_15M = ROOT / "datos" / "historia"
CACHE_1D = ROOT / "datos" / "diario"


def demo(n: int, step: int, seed: int) -> list[Candle]:
    rnd = random.Random(seed)
    t0 = int(time.time() * 1000) - n * step
    t0 -= t0 % step
    px, out, drift = 100.0, [], 0.0
    for i in range(n):
        if i % 500 == 0:
            drift = rnd.gauss(0, 0.0004)
        o = px
        px *= 1 + drift + rnd.gauss(0, 0.01 if step >= 86_400_000 else 0.002)
        h, l = max(o, px) * (1 + abs(rnd.gauss(0, 0.002))), min(o, px) * (1 - abs(rnd.gauss(0, 0.002)))
        out.append(Candle(t0 + i * step, o, h, l, px, t0 + (i + 1) * step - 1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--anios-diario", type=float, default=20)
    ap.add_argument("--anios-intradia", type=float, default=5)
    ap.add_argument("--max-minutos", type=float, default=0)
    ap.add_argument("--salida")
    ap.add_argument("--unir", nargs="*")
    ap.add_argument("--destino", help="con --unir: archivo de salida (por defecto docs/data/horizontes.json)")
    ap.add_argument("--canasta", action="store_true", help="incluye la canasta de diversificación de config.toml")
    ap.add_argument("--asignacion", action="store_true", help="largo plazo con ETF: comprar y mantener vs filtro de 10 meses")
    ap.add_argument("--velas", action="store_true", help="solo actualiza docs/data/velas_diarias.json (para la mesa en vivo)")
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    if args.unir is not None:
        return unir(args.unir, cfg, Path(args.destino) if args.destino else OUT)
    if args.velas:
        return velas(cfg)
    if args.asignacion:
        return asignacion(cfg)
    only = set(args.solo.split(",")) if args.solo else None
    deadline = time.time() + args.max_minutos * 60 if args.max_minutos else None
    out = {"activos": {}}
    canasta = [{**c, "canasta": True} for c in cfg.get("canasta", [])]
    for a in cfg["activos"] + canasta:
        if only and a["id"] not in only:
            continue
        if not only and a.get("canasta") and not args.canasta:
            continue
        perfil, cost = a.get("perfil", "indice"), a.get("coste_pct", 0.1)
        row = {"nombre": a.get("nombre", a["id"]), "perfil": perfil, "coste_pct": cost, "estrategias": {},
               "canasta": bool(a.get("canasta"))}
        ref = a.get("ref")
        if not args.demo and not ref:
            try:
                ref = data.load(a, {"15m": 60})[1]["15m"][-1].c
            except Exception as e:
                print(f"[aviso] precio de referencia {a['id']}: {e}", file=sys.stderr)
        # ---- diario (mediano y largo plazo)
        try:
            if args.demo:
                src, d1 = "Demo", demo(5200, 86_400_000, hash(a["id"]) % 997)
            else:
                src, d1 = diario.load(a, args.anios_diario, CACHE_1D, ref)
            row["diario"] = {"fuente": src, "velas": len(d1), "desde": _f(d1[0].t), "hasta": _f(d1[-1].t)}
            row["comprar_y_mantener"] = horizontes.comprar_y_mantener(d1)
            for kind, e in horizontes.ESTRATEGIAS.items():
                if e["tf"] != "1d":
                    continue
                t = time.time()
                res = horizontes.evaluar(d1, kind, cost, perfil)
                row["estrategias"][kind] = res
                print(f"{a['id']} · {kind}: {res['veredicto']} ({time.time() - t:.0f} s)")
        except Exception as e:
            print(f"[error] diario {a['id']}: {e}", file=sys.stderr)
            row["diario"] = {"error": str(e)[:300]}
        # ---- intradía (15 m): solo los activos que opera la mesa
        if a.get("canasta"):
            out["activos"][a["id"]] = row
            continue
        try:
            if args.demo:
                src, m15 = "Demo", demo(96 * 365 * 3, 900_000, hash(a["id"]) % 991)
            else:
                try:
                    src, m15 = historia.load(a, args.anios_intradia, CACHE_15M, ref, deadline)
                except Exception as e:
                    m15 = historia._read(CACHE_15M / f"{a['id']}_15m.csv.gz")
                    if len(m15) < 96 * 300:
                        raise
                    src = "caché (sin actualizar)"
                    print(f"[aviso] {a['id']}: no se pudo actualizar 15m ({e}); uso {len(m15)} velas guardadas", file=sys.stderr)
            row["intradia"] = {"fuente": src, "velas": len(m15), "desde": _f(m15[0].t), "hasta": _f(m15[-1].t)}
            for kind, e in horizontes.ESTRATEGIAS.items():
                if e["tf"] != "15m":
                    continue
                t = time.time()
                res = horizontes.evaluar(m15, kind, cost, perfil)
                row["estrategias"][kind] = res
                print(f"{a['id']} · {kind}: {res['veredicto']} ({time.time() - t:.0f} s)")
        except Exception as e:
            print(f"[error] intradía {a['id']}: {e}", file=sys.stderr)
            row["intradia"] = {"error": str(e)[:300]}
        out["activos"][a["id"]] = row
    out["generado_ms"] = int(time.time() * 1000)
    out["reglas"] = reglas()
    store.write(Path(args.salida) if args.salida else OUT, store.clean(out))
    return 0


def _f(ms: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def reglas() -> dict:
    return {"horizontes": horizontes.HORIZONTES, "swap_anual_pct": horizontes.SWAP_ANUAL, "deslizamiento": horizontes.DESLIZ,
            "estrategias": {k: {x: v[x] for x in ("nombre", "horizonte", "fuente", "descripcion", "defaults", "rejilla", "publicada")}
                            for k, v in horizontes.ESTRATEGIAS.items()}}


CARTERA_ETF = ["SP500", "NASDAQ", "ORO", "BONO_EEUU"]

# Los tres fondos de Valtaris. Solo usan lo que pasó las pruebas; ver `fondos()`.
FONDOS = {
    "largo": {"nombre": "Fondo largo plazo (núcleo)", "reparto_pct": 50, "cartera": ["SP500", "ORO"],
              "como": "ETF de S&P 500 y de oro en partes iguales, sin apalancamiento. El último día de cada mes: se mantiene cada uno "
                      "si cierra sobre su promedio de 10 meses; si no, ese dinero pasa a efectivo hasta que vuelva a subir."},
    "renta": {"nombre": "Fondo renta y dividendos", "reparto_pct": 25, "peso_acciones": 0.5,
              "como": "Mitad en un ETF de acciones que reparte dividendos (S&P 500 o de dividendos) y mitad en bonos del Tesoro "
                      "de EE. UU. de mediano plazo. Se mantiene siempre y se vuelve a 50/50 cada mes. Paga ingresos "
                      "(dividendos e intereses) que se pueden reinvertir o retirar.",
              "impuestos": "Dividendos de EE. UU.: allá retienen 15% si llenas el formulario W-8BEN (por el convenio Chile–EE. UU., "
                           "vigente desde 2024; sin él, 30%). En Chile se declaran en el Global Complementario y se descuenta lo "
                           "pagado afuera. Los ETF de Irlanda que acumulan (no reparten) evitan esa retención directa. "
                           "Confírmalo con un contador."},
    "mediano": {"nombre": "Fondo mediano plazo (la mesa)", "reparto_pct": 15,
                "como": "Las estrategias diarias aprobadas de la mesa en CFD de XTB, con 0,5% de riesgo por operación, "
                        "stop obligatorio y el comité (máximo 2 posiciones, nunca dos del mismo grupo, topes −3% día y −6% semana)."},
    "riesgoso": {"nombre": "Fondo riesgoso (crecimiento)", "reparto_pct": 10, "cartera": ["NASDAQ", "BTC"],
                 "como": "Nasdaq 100 y Bitcoin en partes iguales, al contado o en ETF (sin apalancamiento ni swap), con el mismo "
                         "filtro de 10 meses. Sube y baja mucho más: es la parte que puede crecer fuerte y también caer a la mitad."},
}


def asignacion(cfg: dict) -> int:
    """Lee el historial diario guardado (caché de Actions) y compara, con ETF y sin apalancamiento, comprar y
    mantener contra el filtro de 10 meses. Escribe docs/data/asignacion.json."""
    series, costes = {}, {}
    for a in cfg["activos"] + cfg.get("canasta", []):
        cs = diario._read(CACHE_1D / f"{a['id']}_1d.csv.gz")
        if len(cs) > 500:
            series[a["id"]], costes[a["id"]] = cs, a.get("coste_pct", 0.05)
    res = horizontes.asignacion(series, costes, CARTERA_ETF, {k: f["cartera"] for k, f in FONDOS.items() if f.get("cartera")})
    res["generado_ms"] = int(time.time() * 1000)
    store.write(ROOT / "docs" / "data" / "asignacion.json", store.clean(res))
    store.write(ROOT / "docs" / "data" / "fondos.json", store.clean(fondos(cfg, res)))
    for k, v in res["activos"].items():
        print(f"{k:9s} comprar {v['comprar_y_mantener']}  filtro {v['filtro_10_meses']}")
    print("CARTERA", res["cartera"])
    return 0


def fondos(cfg: dict, asig: dict) -> dict:
    """Los tres fondos con lo que dicen los datos: rentabilidad anual, peor caída y peor año de cada uno."""
    horiz = store.read(OUT, {})
    out = {"generado_ms": int(time.time() * 1000), "fondos": {}}
    for k, f in FONDOS.items():
        row = {k2: v for k2, v in f.items()}
        if k == "renta":
            try:
                rr = renta.retornos(renta.cargar())
                row["resultado"] = renta.resumen(rr, f["peso_acciones"], "1990-01")
                row["desde_2007"] = renta.resumen(rr, f["peso_acciones"], "2007-01")
            except Exception as e:
                row["resultado"] = {"error": str(e)[:200]}
            row["fuente"] = ("Datos mensuales de R. Shiller (Yale): S&P 500 con dividendos y bono del Tesoro a 10 años. Son promedios "
                             "mensuales: la peor caída real fue algo mayor.")
        elif k == "mediano":
            grupos = cfg.get("comite", {}).get("grupos", [])
            row["resultado"] = horizontes.simular_mesa(horiz.get("activos", {}), grupos, cfg.get("comite", {}).get("posiciones_max", 2))
            row["fuente"] = "Prueba fuera de muestra (walk-forward) con costos de XTB, simulando las reglas del comité."
        else:
            c = (asig.get("carteras") or {}).get(k) or {}
            row["resultado"] = c.get("filtro_10_meses") or {}
            row["sin_filtro"] = c.get("comprar_y_mantener") or {}
            row["fuente"] = ("Regla publicada en 2007 (Faber) y aplicada sin ajustes a datos de Dukascopy y Binance; se compara con "
                             "comprar y mantener.")
        out["fondos"][k] = row
    # Mezcla sugerida (aproximada: promedio ponderado de la rentabilidad anual de cada fondo).
    tot = sum(f["reparto_pct"] for f in out["fondos"].values())
    out["mezcla_anual_pct"] = round(sum(f["reparto_pct"] * (f["resultado"].get("anual_pct") or 0) for f in out["fondos"].values()) / tot, 2)
    out["nota"] = ("Rentabilidades del pasado, no promesas. La peor caída es lo máximo que bajó cada fondo desde un máximo: "
                   "hay que estar preparado para verla de nuevo.")
    return out


def velas(cfg: dict) -> int:
    """Últimas 400 velas diarias de los activos con alguna estrategia diaria adoptada (las lee run.py)."""
    horiz = store.read(OUT, {})
    out = {"activos": {}, "generado_ms": int(time.time() * 1000)}
    for a in cfg["activos"]:
        if not any(horizontes.ESTRATEGIAS[k]["tf"] == "1d" for k, _ in horizontes.adoptadas(horiz, a["id"])):
            continue
        try:
            ref = data.load(a, {"15m": 60})[1]["15m"][-1].c
        except Exception:
            ref = None
        try:
            src, d1 = diario.load(a, 2, CACHE_1D, ref)
            out.setdefault("fuentes", {})[a["id"]] = "Binance" if a.get("binance") else "Dukascopy"
            out["activos"][a["id"]] = [[k.t, round(k.o, 6), round(k.h, 6), round(k.l, 6), round(k.c, 6)] for k in d1[-400:]]
            print(f"{a['id']}: {len(d1)} velas diarias, última {_f(d1[-1].t)}")
        except Exception as e:
            print(f"[error] velas diarias {a['id']}: {e}", file=sys.stderr)
    store.write(ROOT / "docs" / "data" / "velas_diarias.json", out)
    return 0


def unir(files: list[str], cfg: dict, dest: Path = OUT) -> int:
    prev = store.read(dest, {}).get("activos", {})
    out = {"activos": {}}
    for f in files:
        for k, v in (store.read(Path(f), {}).get("activos") or {}).items():
            out["activos"][k] = v
    for k, v in prev.items():
        out["activos"].setdefault(k, v)
    orden = [a["id"] for a in cfg["activos"] + cfg.get("canasta", [])]
    out["activos"] = {k: out["activos"][k] for k in sorted(out["activos"], key=lambda x: orden.index(x) if x in orden else 99)}
    out["generado_ms"] = int(time.time() * 1000)
    out["reglas"] = reglas()
    out["cartera"] = horizontes.cartera(out["activos"])
    store.write(dest, store.clean(out))
    for k, c in out["cartera"].items():
        print(f"CARTERA {k:9s} {c['texto']}")
    for k, v in out["activos"].items():
        for kind, r in (v.get("estrategias") or {}).items():
            print(f"{k:7s} {kind:9s} {'SIRVE' if r.get('adoptada') else 'no   '} {r.get('veredicto', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
