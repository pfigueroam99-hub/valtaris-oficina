"""Valtaris · laboratorio de estrategias: prueba la seguidora de tendencia y la de ruptura en cada activo.

Uso:
  python probar_estrategias.py              usa/actualiza el historial (datos/historia) y escribe docs/data/estrategias.json
  python probar_estrategias.py --anios 3    cuántos años mirar (por defecto, [evaluacion] anios de config.toml)
  python probar_estrategias.py --demo       velas simuladas, sin internet

Una estrategia se adopta en un activo solo si pasa las 4 pruebas de valtaris/estrategias.py.
Las adoptadas empiezan a dar señales en vivo en la siguiente pasada de run.py.
GitHub Actions lo corre cada domingo (ver .github/workflows/estrategias.yml).
"""
from __future__ import annotations

import argparse
import sys
import time
import tomllib
from pathlib import Path

from valtaris import data, estrategias, historia, store

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data" / "estrategias.json"
CACHE = ROOT / "datos" / "historia"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anios", type=float)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--solo", help="ids de activos separados por coma")
    ap.add_argument("--max-minutos", type=float, default=0, help="tiempo máximo de descarga; lo que falte se baja en la próxima corrida")
    ap.add_argument("--salida", help="archivo de resultados (por defecto docs/data/estrategias.json)")
    ap.add_argument("--unir", nargs="*", help="une archivos parciales (uno por activo) en docs/data/estrategias.json")
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    if args.unir is not None:
        return unir(args.unir, cfg)
    out_path = Path(args.salida) if args.salida else OUT
    deadline = time.time() + args.max_minutos * 60 if args.max_minutos else None
    years = args.anios or cfg.get("evaluacion", {}).get("anios", 5)
    only = set(args.solo.split(",")) if args.solo else None
    out = store.read(OUT, {}) if only and not args.salida else {}
    out.setdefault("activos", {})
    for a in cfg["activos"]:
        if only and a["id"] not in only:
            continue
        t = time.time()
        try:
            if args.demo:
                import evaluar
                src, candles = "Demo", evaluar.demo_candles(int(years * 365 * 96 * 5 / 7), hash(a["id"]) % 1000)
            else:
                ref = None
                try:
                    ref = data.load(a, {"15m": 60})[1]["15m"][-1].c
                except Exception as e:
                    print(f"[aviso] precio de referencia {a['id']}: {e}", file=sys.stderr)
                try:
                    src, candles = historia.load(a, years, CACHE, ref, deadline)
                except Exception as e:
                    # Si la fuente falla al actualizar (Dukascopy a veces responde 503), se usa lo que ya está guardado.
                    candles = historia._read(CACHE / f"{a['id']}_15m.csv.gz")
                    if len(candles) < 96 * 200:
                        raise
                    src = "caché (sin actualizar)"
                    print(f"[aviso] {a['id']}: no se pudo actualizar ({e}); se usan {len(candles)} velas guardadas", file=sys.stderr)
            if len(candles) < 96 * 200:
                raise RuntimeError(f"historial muy corto ({len(candles)} velas)")
            row = {"nombre": a.get("nombre", a["id"]), "fuente": src}
            for kind in estrategias.ESTRATEGIAS:
                res = estrategias.evaluar(candles, kind, a.get("coste_pct", 0.1), ((a.get("parametros") or {}).get(kind)),
                                          a.get("min_pf_estrategias"))
                row[kind] = res
                print(f"{a['id']} · {kind}: {res['veredicto']}")
            out["activos"][a["id"]] = row
            print(f"{a['id']}: listo en {time.time() - t:.0f} s")
        except Exception as e:
            print(f"[error] {a['id']}: {e}", file=sys.stderr)
            out["activos"][a["id"]] = {"nombre": a.get("nombre", a["id"]), "error": str(e)[:300]}
    out["generado_ms"] = int(time.time() * 1000)
    out["anios_pedidos"] = years
    out["reglas"] = reglas()
    store.write(out_path, store.clean(out))
    return 0 if any("error" not in v for v in out["activos"].values()) else 1


def reglas() -> dict:
    return {"min_operaciones": estrategias.MIN_OPS, "min_profit_factor": estrategias.MIN_PF,
                     "fuera_de_muestra_pct": int(estrategias.OOS_FRAC * 100), "min_pf_fuera_de_muestra": estrategias.MIN_PF_OOS,
                     "estrategias": {k: {"nombre": v["nombre"], "descripcion": v["descripcion"]} for k, v in estrategias.ESTRATEGIAS.items()}}


def unir(files: list[str], cfg: dict) -> int:
    """Junta los resultados parciales (uno por activo, de las máquinas en paralelo). Si un activo falló esta vez
    pero tenía un resultado anterior bueno, se conserva el anterior y se anota el error."""
    prev = store.read(OUT, {}).get("activos", {})
    out = {"activos": {}, "anios_pedidos": None}
    for f in files:
        part = store.read(Path(f), {})
        out["anios_pedidos"] = out["anios_pedidos"] or part.get("anios_pedidos")
        for k, v in (part.get("activos") or {}).items():
            if "error" in v and k in prev and "error" not in prev[k]:
                v = {**prev[k], "aviso": "no se pudo actualizar esta semana: " + v["error"][:200]}
            out["activos"][k] = v
    for k, v in prev.items():
        out["activos"].setdefault(k, v)
    orden = [a["id"] for a in cfg["activos"]]
    out["activos"] = {k: out["activos"][k] for k in sorted(out["activos"], key=lambda x: orden.index(x) if x in orden else 99)}
    out["generado_ms"] = int(time.time() * 1000)
    out["reglas"] = reglas()
    store.write(OUT, store.clean(out))
    print("adoptadas:", [(k, e) for k, v in out["activos"].items() for e in ("ruptura", "tendencia")
                         if isinstance(v.get(e), dict) and v[e].get("adoptada")])
    return 0


if __name__ == "__main__":
    sys.exit(main())
