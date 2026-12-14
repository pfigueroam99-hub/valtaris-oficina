"""Valtaris · evaluación larga de la estrategia (backtest de años, walk-forward y modelo predictivo).

Uso:
  python evaluar.py              baja/actualiza el historial y escribe docs/data/evaluacion.json
  python evaluar.py --anios 3    cuántos años mirar (por defecto, el valor de config.toml)
  python evaluar.py --demo       velas simuladas, sin internet (para probar)

GitHub Actions lo corre cada domingo (ver .github/workflows/evaluar.yml). Tarda unos minutos.
"""
from __future__ import annotations

import argparse
import random
import sys
import time
import tomllib
from pathlib import Path

from valtaris import data, evaluacion, historia, store

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data" / "evaluacion.json"
CACHE = ROOT / "datos" / "historia"


def demo_candles(n: int, seed: int) -> list[data.Candle]:
    rnd, p, out = random.Random(seed), 100.0, []
    t0 = int(time.time() * 1000) // 900_000 * 900_000 - n * 900_000
    for i in range(n):
        o = p
        p = max(1.0, p + (100 - p) * 0.01 + rnd.gauss(0, 0.25))   # algo de vuelta a la media
        out.append(data.Candle(t0 + i * 900_000, o, max(o, p) + abs(rnd.gauss(0, 0.1)), min(o, p) - abs(rnd.gauss(0, 0.1)), p,
                               t0 + (i + 1) * 900_000 - 1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anios", type=float)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--solo", help="ids de activos separados por coma")
    ap.add_argument("--max-minutos", type=float, default=0, help="tiempo máximo; lo que falte se baja en la próxima corrida")
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    years = args.anios or cfg.get("evaluacion", {}).get("anios", 5)
    only = set(args.solo.split(",")) if args.solo else None
    deadline = time.time() + args.max_minutos * 60 if args.max_minutos else None
    out = store.read(OUT, {})   # se parte del resultado anterior: si un activo falla hoy, se conserva el último bueno
    out.setdefault("activos", {})
    out["anios_pedidos"] = years
    out["reglas"] = {"rejilla": evaluacion.GRID, "entrenamiento_meses": evaluacion.TRAIN_MESES,
                     "prueba_meses": evaluacion.TEST_MESES, "min_operaciones": evaluacion.MIN_OPS_OOS,
                     "min_profit_factor": evaluacion.MIN_PF_OOS}
    # Primero los activos de descarga rápida (HistData, Binance); los que solo tienen Dukascopy, al final,
    # para que su descarga lenta no deje sin tiempo a los demás.
    for a in sorted(cfg["activos"], key=lambda x: bool(x.get("dukascopy")) and not x.get("histdata")):
        if only and a["id"] not in only:
            continue
        t = time.time()
        try:
            if args.demo:
                src, candles = "Demo", demo_candles(int(years * 365 * 96 * 5 / 7), hash(a["id"]) % 1000)
            else:
                ref = None
                try:
                    ref = data.load(a, {"15m": 60})[1]["15m"][-1].c
                except Exception as e:
                    print(f"[aviso] precio de referencia {a['id']}: {e}", file=sys.stderr)
                src, candles = historia.load(a, years, CACHE, ref, deadline)
            if len(candles) < 96 * 200:
                raise RuntimeError(f"historial muy corto ({len(candles)} velas)")
            res = evaluacion.evaluate_asset(candles, a.get("coste_pct", 0.1), (a.get("parametros") or {}).get("bollinger"))
            out["activos"][a["id"]] = {"nombre": a.get("nombre", a["id"]), "fuente": src, **res}   # sin "aviso" viejo
            print(f"{a['id']}: {res['veredicto']} · modelo: {res['modelo']['veredicto']} ({time.time() - t:.0f} s)")
        except Exception as e:
            print(f"[error] {a['id']}: {e}", file=sys.stderr)
            old = out["activos"].get(a["id"]) or {}
            if "error" in old or not old:
                out["activos"][a["id"]] = {"nombre": a.get("nombre", a["id"]), "error": str(e)[:300]}
            else:
                old["aviso"] = f"No se pudo actualizar hoy ({str(e)[:200]}). Se muestra el último cálculo."
        out["generado_ms"] = int(time.time() * 1000)
        store.write(OUT, store.clean(out))       # se guarda tras cada activo por si la corrida se corta
    ok = [k for k, v in out["activos"].items() if "error" not in v]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
