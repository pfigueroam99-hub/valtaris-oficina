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
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    years = args.anios or cfg.get("evaluacion", {}).get("anios", 5)
    only = set(args.solo.split(",")) if args.solo else None
    out = store.read(OUT, {}) if only else {}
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
                    src, candles = historia.load(a, years, CACHE, ref)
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
                res = estrategias.evaluar(candles, kind, a.get("coste_pct", 0.1), ((a.get("parametros") or {}).get(kind)))
                row[kind] = res
                print(f"{a['id']} · {kind}: {res['veredicto']}")
            out["activos"][a["id"]] = row
            print(f"{a['id']}: listo en {time.time() - t:.0f} s")
        except Exception as e:
            print(f"[error] {a['id']}: {e}", file=sys.stderr)
            out["activos"][a["id"]] = {"nombre": a.get("nombre", a["id"]), "error": str(e)[:300]}
    out["generado_ms"] = int(time.time() * 1000)
    out["anios_pedidos"] = years
    out["reglas"] = {"min_operaciones": estrategias.MIN_OPS, "min_profit_factor": estrategias.MIN_PF,
                     "fuera_de_muestra_pct": int(estrategias.OOS_FRAC * 100), "min_pf_fuera_de_muestra": estrategias.MIN_PF_OOS,
                     "estrategias": {k: {"nombre": v["nombre"], "descripcion": v["descripcion"]} for k, v in estrategias.ESTRATEGIAS.items()}}
    store.write(OUT, store.clean(out))
    return 0 if any("error" not in v for v in out["activos"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
