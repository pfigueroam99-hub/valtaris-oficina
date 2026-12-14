"""Valtaris Group SpA · una pasada de la mesa de análisis.

Uso:
  python run.py                    analiza, guarda docs/data y avisa por Telegram si hay señal nueva
  python run.py --sin-avisos       analiza y guarda, sin Telegram
  python run.py --demo             velas y mercado simulados (para probar sin internet)
  python run.py --prueba-telegram  solo envía un mensaje de prueba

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

from valtaris import backtest, cot, data, jefe, markets, news, notify, registro, store
from valtaris.agents import Market, build
from valtaris.consensus import decide
from valtaris.risk import evaluate

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data"
ALERT_DECISIONS = {"COMPRAR", "VENDER", "CERRAR"}
BACKTEST_DAYS, BACKTEST_EVERY_H = 90, 20


def demo_candles(tf: str, n: int, now_ms: int, spike: bool, base: float = 3000.0) -> list[data.Candle]:
    ms = data.TF_SECONDS[tf] * 1000
    t0 = (now_ms // ms) * ms - n * ms
    p, out = base, []
    rnd = random.Random(tf + str(base))
    for i in range(n):
        o = p
        p = base * (1 + (rnd.random() - 0.5) * 0.004)
        if spike and i == n - 1:
            p = o * 0.985
        out.append(data.Candle(t0 + i * ms, o, max(o, p) * 1.001, min(o, p) * 0.999, p, t0 + (i + 1) * ms - 1))
    return out


def demo_market(cfg: dict) -> dict:
    rnd = random.Random(7)
    out = {"errores": []}
    for g, rows in cfg.items():
        out[g] = [{**r, "precio": round(rnd.uniform(1, 5000), 2), "cambio_pct": round(rnd.uniform(-2, 2), 2)} for r in rows]
    out["chile"] = {"dolar": {"nombre": "Dólar observado", "valor": 950.0, "unidad": "Pesos", "fecha": "2026-01-01"}}
    out["macro"] = {r["id"]: r for rows in out.values() if isinstance(rows, list) for r in rows if isinstance(r, dict) and r.get("id")}
    return out


def get_backtests(cfg: dict, now_ms: int, demo: bool) -> dict:
    cache = store.read(OUT / "backtest.json", {})
    for a in cfg["activos"]:
        old = cache.get(a["id"])
        if old and now_ms - old.get("calculado_ms", 0) < BACKTEST_EVERY_H * 3_600_000 and not demo:
            continue
        try:
            k = demo_candles("15m", 8000, now_ms, False, 2000) if demo else data.history(a, "15m", BACKTEST_DAYS)
            res = backtest.run(k, a.get("coste_pct", 0.1), (a.get("parametros") or {}).get("bollinger"))
            cache[a["id"]] = {**res, "calculado_ms": now_ms}
            print(f"backtest {a['id']}: {res['veredicto']}")
        except Exception as e:
            print(f"[error] backtest {a['id']}: {e}", file=sys.stderr)
            if not old:
                cache[a["id"]] = {"validada": False, "veredicto": f"No se pudo calcular el backtest ({type(e).__name__}).", "calculado_ms": 0}
    return cache


def analyze_asset(asset: dict, account: dict, now_ms: int, demo: bool, macro: dict | None = None,
                  headlines: list | None = None, validation: dict | None = None, sentiment: dict | None = None, candles_out: dict | None = None) -> dict:
    tf, ctx = asset.get("temporalidad", "15m"), asset.get("contexto", "1h")
    if demo:
        src, candles = "Demo", {tf: demo_candles(tf, 500, now_ms, True), ctx: demo_candles(ctx, 300, now_ms, False)}
    else:
        src, candles = data.load(asset, {tf: 500, ctx: 300})
    m = Market(asset=asset, candles=candles, tf=tf, ctx_tf=ctx, now_ms=now_ms, macro=macro or {}, news=headlines or [],
               sentiment=sentiment or {})
    agents = build(asset["agentes"], asset.get("parametros"))
    ops = [a.analyze(m) for a in agents]
    principal = next((o for o in ops if o.kind == "principal"), None)
    if principal is None:
        raise ValueError(f"{asset['id']}: hace falta un agente principal (por ejemplo 'bollinger').")
    others = [o for o in ops if o is not principal]
    risk = evaluate(principal, [o for o in others if o.kind == "filtro"], account, asset)
    last = m.main[-1]
    if candles_out is not None:
        candles_out[asset["id"]] = m.main   # para el registro de la demo
    return {
        "id": asset["id"], "nombre": asset.get("nombre", asset["id"]), "activo_xtb": asset.get("activo_xtb", asset["id"]),
        "perfil": asset.get("perfil"), "tradingview": asset.get("tradingview"), "binance": asset.get("binance"), "cnbc": asset.get("cnbc"),
        "macro_id": asset.get("macro_id"), "moneda_precio": asset.get("moneda_precio", "USD"),
        "unidades_por_lote": asset.get("unidades_por_lote", 1), "lote_min": asset.get("lote_min", 0.01),
        "fuente": src, "temporalidad": tf, "precio_fuente": last.c, "vela_cerrada_ms": last.ct + 1,
        "consenso": decide(principal, others, risk, validation),
        "agentes": [o.to_dict() for o in ops] + [risk.to_dict()],
        "backtest": validation, "noticias": headlines or [],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-avisos", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--prueba-telegram", action="store_true")
    args = ap.parse_args()
    if args.prueba_telegram:
        ok = notify.telegram("Valtaris: prueba de avisos OK. Desde ahora te escribo cuando haya COMPRAR, VENDER o CERRAR.")
        print("Telegram:", "enviado" if ok else "NO enviado (revisa TELEGRAM_TOKEN y TELEGRAM_CHAT_ID)")
        return 0 if ok else 1

    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    account = dict(cfg["cuenta"])
    if os.environ.get("VALTARIS_CAPITAL"):
        account["capital"] = float(os.environ["VALTARIS_CAPITAL"])
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    panel_url = os.environ.get("PANEL_URL") or (
        f"https://{repo.split('/')[0]}.github.io/{repo.split('/')[1]}/" if "/" in repo else None)

    now_ms = int(time.time() * 1000)
    mercado = demo_market(cfg.get("mercado", {})) if args.demo else markets.snapshot(cfg.get("mercado", {}))
    usdclp = ((mercado.get("macro") or {}).get("usdclp") or {}).get("precio") or 950.0
    if "capital_usd" not in account:
        cap = float(account.get("capital", 0))
        account["capital_usd"] = cap / usdclp if account.get("moneda", "USD") == "CLP" else cap
    tests = get_backtests(cfg, now_ms, args.demo)
    sentiment = store.read(OUT / "cot.json", {})
    if not args.demo:
        sentiment = cot.snapshot(cfg["activos"], sentiment, now_ms)
    signals = store.read(OUT / "senales.json", [])
    state = store.read(OUT / "estado.json", {})
    history = store.read(OUT / "historial.json", [])
    results, errors, velas = [], [], {}

    for asset in cfg["activos"]:
        heads = []
        if not args.demo and asset.get("noticias"):
            try:
                heads = news.headlines(asset["noticias"])
            except Exception as e:
                print(f"[aviso] noticias {asset['id']}: {type(e).__name__}", file=sys.stderr)
        try:
            res = analyze_asset(asset, account, now_ms, args.demo, mercado.get("macro"), heads, tests.get(asset["id"]),
                                sentiment.get(asset["id"]), velas)
        except Exception as e:
            errors.append({"id": asset["id"], "error": str(e)[:200]})
            print(f"[error] {asset['id']}: {e}", file=sys.stderr)
            continue
        results.append(res)
        # Registro de la demo: anota la señal nueva y sigue las abiertas hasta su salida real.
        principal = next(o for o in res["agentes"] if o["kind"] == "principal")
        registro.record(signals, res, principal, asset.get("coste_pct", 0.1))
        registro.update(signals, res["id"], velas[res["id"]], ((asset.get("parametros") or {}).get("bollinger") or {}).get("bb_len", 20))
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
        "generado_ms": now_ms, "usdclp": usdclp,
        "cuenta": {k: v for k, v in account.items() if k not in ("capital_usd", "capital")},
        "jefe": jefe.resumen(results, mercado), "mercado": mercado, "activos": results, "errores": errors}))
    store.write(OUT / "historial.json", history[-store.MAX_HISTORY:])
    store.write(OUT / "estado.json", state)
    store.write(OUT / "backtest.json", store.clean(tests))
    store.write(OUT / "cot.json", store.clean(sentiment))
    signals = signals[-registro.MAX_SENALES:]
    store.write(OUT / "senales.json", store.clean(signals))
    store.write(OUT / "forward.json", store.clean({"generado_ms": now_ms, **registro.stats(signals, account["riesgo_pct"], tests)}))
    return 1 if errors and not results else 0


if __name__ == "__main__":
    sys.exit(main())
