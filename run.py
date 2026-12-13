"""Valtaris · una pasada de análisis para todos los activos de config.toml.

Uso:
  python run.py              analiza, guarda docs/data y avisa por Telegram si hay señal nueva
  python run.py --sin-avisos analiza y guarda, sin Telegram
  python run.py --demo       usa velas simuladas (para probar sin internet)

GitHub Actions lo ejecuta cada 15 minutos (ver .github/workflows/analizar.yml).
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from valtaris import data, notify, store
from valtaris.agents import Market, build
from valtaris.consensus import decide
from valtaris.risk import evaluate

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data"
ALERT_DECISIONS = {"COMPRAR", "VENDER", "CERRAR"}


def demo_candles(tf: str, n: int, now_ms: int, spike: bool) -> list[data.Candle]:
    ms = data.TF_SECONDS[tf] * 1000
    t0 = (now_ms // ms) * ms - n * ms
    p, out = 3000.0, []
    rnd = random.Random(tf)
    for i in range(n):
        o = p
        p = 3000 * (1 + (rnd.random() - 0.5) * 0.004)
        if spike and i == n - 1:
            p = o * 0.985
        out.append(data.Candle(t0 + i * ms, o, max(o, p) * 1.001, min(o, p) * 0.999, p, t0 + (i + 1) * ms - 1))
    return out


def analyze_asset(asset: dict, account: dict, now_ms: int, demo: bool) -> dict:
    tf, ctx = asset.get("temporalidad", "15m"), asset.get("contexto", "1h")
    if demo:
        src, candles = "Demo", {tf: demo_candles(tf, 500, now_ms, True), ctx: demo_candles(ctx, 300, now_ms, False)}
    else:
        src, candles = data.load(asset, {tf: 500, ctx: 300})
    m = Market(asset=asset, candles=candles, tf=tf, ctx_tf=ctx, now_ms=now_ms)
    agents = build(asset["agentes"], asset.get("parametros"))
    ops = [a.analyze(m) for a in agents]
    principal = next((o for o in ops if o.kind == "principal"), None)
    if principal is None:
        raise ValueError(f"{asset['id']}: hace falta un agente principal (por ejemplo 'bollinger').")
    others = [o for o in ops if o is not principal]
    risk = evaluate(principal, [o for o in others if o.kind == "filtro"], account, asset)
    last = m.main[-1]
    return {
        "id": asset["id"], "nombre": asset.get("nombre", asset["id"]), "activo_xtb": asset.get("activo_xtb", asset["id"]),
        "tradingview": asset.get("tradingview"), "binance": asset.get("binance"),
        "unidades_por_lote": asset.get("unidades_por_lote", 1), "lote_min": asset.get("lote_min", 0.01),
        "fuente": src, "temporalidad": tf, "precio_fuente": last.c, "vela_cerrada_ms": last.ct + 1,
        "consenso": decide(principal, others, risk),
        "agentes": [o.to_dict() for o in ops] + [risk.to_dict()],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-avisos", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--prueba-telegram", action="store_true", help="envía un mensaje de prueba y termina")
    args = ap.parse_args()
    if args.prueba_telegram:
        ok = notify.telegram("Valtaris: prueba de avisos OK. Desde ahora te escribo cuando haya COMPRAR, VENDER o CERRAR.")
        print("Telegram:", "enviado" if ok else "NO enviado (revisa TELEGRAM_TOKEN y TELEGRAM_CHAT_ID)")
        return 0 if ok else 1

    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    account = dict(cfg["cuenta"])
    if os.environ.get("VALTARIS_CAPITAL"):
        account["capital_usd"] = float(os.environ["VALTARIS_CAPITAL"])
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    panel_url = os.environ.get("PANEL_URL") or (
        f"https://{repo.split('/')[0]}.github.io/{repo.split('/')[1]}/" if "/" in repo else None)

    now_ms = int(time.time() * 1000)
    state = store.read(OUT / "estado.json", {})
    history = store.read(OUT / "historial.json", [])
    results, errors = [], []

    for asset in cfg["activos"]:
        try:
            res = analyze_asset(asset, account, now_ms, args.demo)
        except Exception as e:
            errors.append({"id": asset["id"], "error": str(e)})
            print(f"[error] {asset['id']}: {e}", file=sys.stderr)
            continue
        results.append(res)
        c = res["consenso"]
        print(f"{res['id']}: {c['decision']} · {res['precio_fuente']:,.2f} ({res['fuente']})")

        # Un aviso por vela y decisión: si GitHub repite la ejecución no se duplica.
        key = f"{c['decision']}@{res['vela_cerrada_ms']}"
        if c["decision"] in ALERT_DECISIONS and state.get(res["id"]) != key:
            history.append(store.clean({
                "fecha": datetime.fromtimestamp(res["vela_cerrada_ms"] / 1000, timezone.utc).isoformat(),
                "activo": res["id"], "decision": c["decision"], "precio": res["precio_fuente"],
                "entry": c.get("entry"), "sl": c.get("sl"), "tp": c.get("tp"),
                "lotes": (c.get("size") or {}).get("lotes"), "confianza": c.get("confianza"), "motivo": c["why"]}))
            if not args.sin_avisos and not args.demo:
                notify.telegram(notify.message(asset, res, panel_url))
            state[res["id"]] = key

    store.write(OUT / "ultimo.json", store.clean({
        "generado_ms": now_ms, "cuenta": {k: v for k, v in account.items() if k != "capital_usd"},
        "activos": results, "errores": errors}))
    store.write(OUT / "historial.json", history[-store.MAX_HISTORY:])
    store.write(OUT / "estado.json", state)
    return 1 if errors and not results else 0


if __name__ == "__main__":
    sys.exit(main())
