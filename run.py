"""Valtaris Group SpA · una pasada de la mesa de análisis.

Uso:
  python run.py                    analiza, guarda docs/data y avisa por Telegram si hay señal nueva
  python run.py --sin-avisos       analiza y guarda, sin Telegram
  python run.py --demo             velas y mercado simulados (para probar sin internet)
  python run.py --prueba-telegram  solo envía un mensaje de prueba
  python run.py --reporte diario   envía ya el plan del día ("semanal": balance de la semana y revisión del jefe;
                                   "revision": solo la revisión del jefe)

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

from valtaris import (backtest, calendario, comite, cot, data, estrategias, horizontes, jefe, markets, mesas, news, notify, registro,
                      reporte, revision, risk, sesiones, store)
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


def get_backtests(cfg: dict, now_ms: int, demo: bool, ses: dict | None = None) -> dict:
    """Backtest de 90 días por activo (cada 20 h). Con las mismas velas, el analista de sesiones mide los horarios."""
    cache = store.read(OUT / "backtest.json", {})
    for a in cfg["activos"]:
        old = cache.get(a["id"])
        if (old and now_ms - old.get("calculado_ms", 0) < BACKTEST_EVERY_H * 3_600_000 and not demo
                and (ses is None or a["id"] in ses)):
            continue
        try:
            k = demo_candles("15m", 8000, now_ms, False, 2000) if demo else data.history(a, "15m", BACKTEST_DAYS)
            res = backtest.run(k, a.get("coste_pct", 0.1), (a.get("parametros") or {}).get("bollinger"))
            cache[a["id"]] = {**res, "calculado_ms": now_ms}
            print(f"backtest {a['id']}: {res['veredicto']}")
            if ses is not None:
                try:
                    ses[a["id"]] = {**sesiones.analizar(k, a.get("coste_pct", 0.1), (a.get("parametros") or {}).get("bollinger"), now_ms),
                                    "calculado_ms": now_ms}
                except Exception as e:
                    print(f"[error] sesiones {a['id']}: {e}", file=sys.stderr)
        except Exception as e:
            print(f"[error] backtest {a['id']}: {e}", file=sys.stderr)
            if not old:
                cache[a["id"]] = {"validada": False, "veredicto": f"No se pudo calcular el backtest ({type(e).__name__}).", "calculado_ms": 0}
    return cache


def analyze_asset(asset: dict, account: dict, now_ms: int, demo: bool, macro: dict | None = None,
                  headlines: list | None = None, validation: dict | None = None, sentiment: dict | None = None, candles_out: dict | None = None,
                  ctx_out: dict | None = None) -> dict:
    tf, ctx = asset.get("temporalidad", "15m"), asset.get("contexto", "1h")
    if demo:
        src, candles = "Demo", {tf: demo_candles(tf, 500, now_ms, True), ctx: demo_candles(ctx, 300, now_ms, False)}
    else:
        src, candles = data.load(asset, {tf: 500, ctx: 400})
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
    if ctx_out is not None:
        ctx_out[asset["id"]] = candles[ctx]   # 1 h: comité (correlaciones) y estrategias nuevas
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


def apply_long(validation: dict | None, long_eval: dict | None, asset_id: str) -> dict | None:
    """Regla de Pato (14-12-2026): si el backtest de 5 años dice que la estrategia pierde en este activo,
    sus señales salen como solo observación aunque los últimos 90 días hayan sido buenos.
    Mesas (15-12-2026): solo operan estrategias que PASARON la prueba de 5 años en ese activo. Si la evaluación
    larga no tiene resultado para el activo (error o sin datos), también queda en solo observación."""
    lv = ((long_eval or {}).get("activos") or {}).get(asset_id) or {}
    if lv.get("validada_larga") is True and "error" not in lv:
        return validation
    validation = validation or {}
    if "error" in lv or "validada_larga" not in lv:
        return {**(validation or {}), "validada": False, "bloqueada_por_backtest_largo": True,
                "veredicto": "Sin resultado de la prueba de 5 años en este activo: solo observación hasta que la pase."}
    t = lv.get("total") or {}
    pf = t.get("profit_factor")
    return {**validation, "validada": False, "bloqueada_por_backtest_largo": True,
            "veredicto": (f"No validada en {lv.get('anios', 5):g} años: {t.get('operaciones', 0)} operaciones, profit factor "
                          f"{pf:.2f}, {t.get('resultado_r', 0):+.0f} R. Solo observación aunque los últimos 90 días "
                          f"{'hayan sido buenos' if validation.get('validada') else 'tampoco pasan'}.")
            if pf is not None else "No validada en el backtest de años. Solo observación."}


def apply_reversion_off(validation: dict | None, asset: dict) -> dict | None:
    """Activos sumados por las estrategias por perfil (reversion = false en config.toml): la reversión Bollinger
    no está aprobada ahí, así que sus señales salen siempre como solo observación."""
    if asset.get("reversion", True):
        return validation
    return {**(validation or {}), "validada": False, "veredicto": "La reversión Bollinger no está aprobada en este activo: "
            "aquí solo operan las estrategias por perfil que pasaron su prueba fuera de muestra. Solo observación."}


def apply_review(validation: dict | None, rev: dict | None, asset_id: str) -> dict | None:
    """Si la revisión semanal apagó la reversión en este activo, sus señales salen como solo observación."""
    if validation and validation.get("validada") and revision.apagada(rev, asset_id, "reversion"):
        return {**validation, "validada": False, "apagada_por_revision": True,
                "veredicto": "Apagada por la revisión semanal del jefe: en la demo no rindió lo que prometía el backtest. "
                             "Se sigue midiendo y vuelve sola si se recupera."}
    return validation


def live_strategies(asset: dict, res: dict, k1h: list, adopted: dict, account: dict, log: list,
                    rev: dict | None = None) -> list[dict]:
    """Señales de las estrategias nuevas que pasaron las pruebas en este activo (ver valtaris/estrategias.py)."""
    out = []
    # Solo las que pasaron también el walk-forward por etapas (estrategias.operable); las demás quedan en observación.
    lab = adopted.get(asset["id"]) or {}
    kinds = [k for k, e in lab.items() if estrategias.operable(e)]
    veto = next((o for o in res["agentes"] if o["kind"] == "filtro" and o["rec"] == "VETO"), None)
    for kind in kinds:
        cost = asset.get("coste_pct", 0.1)
        params = lab[kind].get("parametros_vivo")
        estrategias.seguir(log, asset["id"], kind, k1h, cost, params)
        ev = estrategias.en_vivo(k1h, kind, cost, params)
        name = estrategias.ESTRATEGIAS[kind]["nombre"]
        e = {"estrategia": kind, "nombre": name, "evento": ev["evento"], "vela_ms": k1h[-1].t + 3_600_000 if k1h else 0}
        if ev["evento"] == "entrada":
            d = "COMPRAR" if ev["lado"] == 1 else "VENDER"
            e.update(decision=d, entry=ev["entrada"], sl=ev["stop"], tp=None, direction=ev["lado"], confianza="media")
            if revision.apagada(rev, asset["id"], kind):
                e.update(decision="NO OPERAR", observacion=d,
                         why=f"{name}: señal de {d.lower()}, pero la revisión semanal apagó esta estrategia en {asset['id']} "
                             "(no rindió en la demo). Solo observación.")
            elif veto:
                e.update(decision="NO OPERAR", observacion=d, why=f"{name}: señal de {d.lower()}, pero {veto['name']} la vetó: {veto['why']}")
            elif account.get("capital_usd", 0) > 0:
                sz = risk.size(ev["entrada"], ev["stop"], account, asset)
                if sz["lotes"] < asset.get("lote_min", 0.01):
                    e.update(decision="NO OPERAR", observacion=d,
                             why=f"{name}: señal de {d.lower()}, pero el tamaño correcto queda bajo el lote mínimo de XTB.")
                else:
                    e["size"] = sz
            e.setdefault("why", f"{name}: {ESTR_TXT[kind]} Stop {store_n(ev['stop'])}. Sin take profit fijo: la salida la da la regla.")
        elif ev["evento"] == "salida":
            e.update(decision="CERRAR", why=f"{name}: {ev['motivo']}. Si tienes la posición abierta en XTB, ciérrala.")
        elif ev["evento"] == "mantener":
            e.update(decision="MANTENER", entry=ev["entrada"], sl=ev["stop"], direction=ev["lado"],
                     why=f"{name}: posición {'compradora' if ev['lado'] == 1 else 'vendedora'} abierta desde {store_n(ev['entrada'])}.")
        else:
            e.update(decision="NADA", why=f"{name}: sin señal.")
        out.append(e)
    return out


def live_horizontes(asset: dict, res: dict, k15: list, diarias: list, horiz: dict, account: dict, log: list,
                    rev: dict | None, now_ms: int) -> list[dict]:
    """Señales de las estrategias por perfil (intradía, mediano y largo plazo) que pasaron sus pruebas
    fuera de muestra en este activo (ver valtaris/horizontes.py y docs/data/horizontes.json)."""
    out = []
    veto = next((o for o in res["agentes"] if o["kind"] == "filtro" and o["rec"] == "VETO"), None)
    cost, perfil = asset.get("coste_pct", 0.1), asset.get("perfil", "indice")
    for kind, r in horizontes.adoptadas(horiz, asset["id"]):
        e0 = horizontes.ESTRATEGIAS[kind]
        diario = e0["tf"] == "1d"
        velas = diarias if diario else k15
        if not velas:
            continue
        params = r.get("parametros_vivo")
        horizontes.seguir(log, asset["id"], kind, velas, cost, perfil, params, now_ms)
        ev = horizontes.en_vivo(velas, kind, cost, perfil, params, now_ms)
        hz = horizontes.HORIZONTES[e0["horizonte"]]["nombre"].lower()
        name = f"{e0['nombre']} ({hz})"
        step = horizontes.DAY_MS if diario else 900_000
        e = {"estrategia": kind, "nombre": name, "horizonte": e0["horizonte"], "evento": ev["evento"],
             "vela_ms": velas[-1].t + step}
        if ev["evento"] == "entrada":
            d = "COMPRAR" if ev["lado"] == 1 else "VENDER"
            e.update(decision=d, entry=ev["entrada"], sl=ev["stop"], tp=None, direction=ev["lado"], confianza="media")
            if revision.apagada(rev, asset["id"], kind):
                e.update(decision="NO OPERAR", observacion=d,
                         why=f"{name}: señal de {d.lower()}, pero la revisión semanal la apagó en {asset['id']}. Solo observación.")
            elif veto and not diario:
                e.update(decision="NO OPERAR", observacion=d, why=f"{name}: señal de {d.lower()}, pero {veto['name']} la vetó: {veto['why']}")
            elif account.get("capital_usd", 0) > 0:
                sz = risk.size(ev["entrada"], ev["stop"], account, asset)
                if sz["lotes"] < asset.get("lote_min", 0.01):
                    e.update(decision="NO OPERAR", observacion=d,
                             why=f"{name}: señal de {d.lower()}, pero el tamaño correcto queda bajo el lote mínimo de XTB.")
                else:
                    e["size"] = sz
            e.setdefault("why", f"{name}: {e0['descripcion']} Stop {store_n(ev['stop'])}. Sin take profit fijo: la salida la da la regla.")
        elif ev["evento"] == "salida":
            e.update(decision="CERRAR", why=f"{name}: {ev['motivo']}. Si tienes la posición abierta en XTB, ciérrala.")
        elif ev["evento"] == "mantener":
            e.update(decision="MANTENER", entry=ev["entrada"], sl=ev["stop"], direction=ev["lado"],
                     why=f"{name}: posición {'compradora' if ev['lado'] == 1 else 'vendedora'} abierta desde {store_n(ev['entrada'])}"
                         f" con stop en {store_n(ev['stop'])}.")
        else:
            e.update(decision="NADA", why=f"{name}: sin señal.")
        out.append(e)
    return out


def velas_diarias(guardadas: dict, asset_id: str, k1h: list) -> list:
    """Velas diarias guardadas por el trabajo diario (Dukascopy/Binance) y, encima, los días que faltan
    armados con las velas de 1 h de esta pasada (solo días UTC ya cerrados)."""
    rows = (guardadas.get("activos") or {}).get(asset_id) or []
    out = [data.Candle(int(r[0]), r[1], r[2], r[3], r[4], int(r[0]) + horizontes.DAY_MS - 1) for r in rows]
    # Solo se completan con las velas de 1 h si vienen de la misma fuente (Binance). CNBC usa futuros, que cotizan
    # distinto que el contado de Dukascopy: mezclarlos inventaría saltos de precio y señales falsas.
    if out and k1h and guardadas.get("fuentes", {}).get(asset_id) == "Binance":
        last = out[-1].t
        now = int(time.time() * 1000)
        extra = [k for k in horizontes.resample_dia(k1h) if k.t > last and k.ct < now]
        # Solo si el día está completo (la fuente de 1 h tiene velas hasta el final del día).
        out += [k for k in extra if any(x.t >= k.t + horizontes.DAY_MS - 3 * 3_600_000 for x in k1h)]
    return out


ESTR_TXT = {"ruptura": "la vela de 1 h rompió el rango de las últimas 20 horas a favor de la tendencia.",
            "tendencia": "retroceso a la EMA 20 terminado dentro de una tendencia con fuerza (ADX)."}


def store_n(x):
    from valtaris.agents.base import n
    return n(x) if isinstance(x, (int, float)) else "-"


def strategy_message(asset: dict, e: dict, panel_url: str | None, usdclp: float | None = None) -> str:
    if e["decision"] in ("COMPRAR", "VENDER"):
        lines = notify.orden(asset["activo_xtb"], asset.get("nombre", asset["activo_xtb"]), e["decision"], e["entry"], e["sl"], None,
                             e.get("size"), usdclp, "no tiene fijo: la estrategia sale por regla y te aviso CERRAR")
        lines.insert(1, f"Estrategia: {e['nombre']}" + ("" if e.get("horizonte") else " (velas de 1 h)"))
        lines.append("Anótala en la bitácora del panel (Mesa).")
    else:
        lines = [f"{e['decision']} {asset['activo_xtb']} · {e['nombre']}" + ("" if e.get("horizonte") else " (1 h)")]
    lines.append(e["why"])
    if panel_url:
        lines.append(panel_url + "mesa.html")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-avisos", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--prueba-telegram", action="store_true")
    ap.add_argument("--reporte", choices=["diario", "semanal", "revision"], help="envía ese reporte ahora, aunque no sea la hora")
    args = ap.parse_args()
    if args.prueba_telegram:
        ok = notify.telegram("Valtaris: prueba de avisos OK. Desde ahora te escribo cuando haya COMPRAR, VENDER o CERRAR.")
        print("Telegram:", "enviado" if ok else "NO enviado (revisa TELEGRAM_TOKEN y TELEGRAM_CHAT_ID)")
        return 0 if ok else 1

    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    for err in mesas.validar(cfg):
        print(f"[aviso] mesas: {err}", file=sys.stderr)
    account = dict(cfg["cuenta"])
    if os.environ.get("VALTARIS_CAPITAL"):
        account["capital"] = float(os.environ["VALTARIS_CAPITAL"])
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    panel_url = os.environ.get("PANEL_URL") or (
        f"https://{repo.split('/')[0]}.github.io/{repo.split('/')[1]}/" if "/" in repo else None)
    send = not args.sin_avisos and not args.demo

    now_ms = int(time.time() * 1000)
    mercado = demo_market(cfg.get("mercado", {})) if args.demo else markets.snapshot(cfg.get("mercado", {}))
    usdclp = ((mercado.get("macro") or {}).get("usdclp") or {}).get("precio") or 950.0
    if "capital_usd" not in account:
        cap = float(account.get("capital", 0))
        account["capital_usd"] = cap / usdclp if account.get("moneda", "USD") == "CLP" else cap
    ses = store.read(OUT / "sesiones.json", {})
    tests = get_backtests(cfg, now_ms, args.demo, ses)
    sentiment = store.read(OUT / "cot.json", {})
    if not args.demo:
        sentiment = cot.snapshot(cfg["activos"], sentiment, now_ms)
    cal = calendario.snapshot(store.read(OUT / "calendario.json", {}), now_ms, args.demo)
    adopted = (store.read(OUT / "estrategias.json", {}) or {}).get("activos", {})
    signals = store.read(OUT / "senales.json", [])
    estr_log = store.read(OUT / "senales_estrategias.json", [])
    state = store.read(OUT / "estado.json", {})
    rev = store.read(OUT / "revision.json", {})
    long_eval = store.read(OUT / "evaluacion.json", {})
    history = store.read(OUT / "historial.json", [])
    horiz = store.read(OUT / "horizontes.json", {})
    diarias = store.read(OUT / "velas_diarias.json", {})
    horiz_log = store.read(OUT / "senales_horizontes.json", [])
    results, errors, velas, velas_1h = [], [], {}, {}
    by_id = {a["id"]: a for a in cfg["activos"]}

    # 1) Cada mesa analiza su activo.
    for asset in cfg["activos"]:
        heads = []
        if not args.demo and asset.get("noticias"):
            try:
                heads = news.headlines(asset["noticias"])
            except Exception as e:
                print(f"[aviso] noticias {asset['id']}: {type(e).__name__}", file=sys.stderr)
        try:
            res = analyze_asset(asset, account, now_ms, args.demo, mercado.get("macro"), heads,
                                apply_reversion_off(apply_review(apply_long(tests.get(asset["id"]), long_eval, asset["id"]), rev, asset["id"]), asset), sentiment.get(asset["id"]), velas, velas_1h)
            res["estrategias"] = live_strategies(asset, res, velas_1h.get(asset["id"]) or [], adopted, account, estr_log, rev)
            if horizontes.adoptadas(horiz, asset["id"]):
                res["estrategias"] += live_horizontes(
                    asset, res, velas.get(asset["id"]) or [], velas_diarias(diarias, asset["id"], velas_1h.get(asset["id"]) or []),
                    horiz, account, horiz_log, rev, now_ms)
        except Exception as e:
            errors.append({"id": asset["id"], "error": str(e)[:200]})
            print(f"[error] {asset['id']}: {e}", file=sys.stderr)
            continue
        res["sesiones"] = (ses.get(asset["id"]) or {}).get("texto")
        # Registro de la demo: primero se siguen las señales abiertas hasta su salida real.
        registro.update(signals, res["id"], velas[res["id"]], ((asset.get("parametros") or {}).get("bollinger") or {}).get("bb_len", 20))
        results.append(res)

    # 2) El comité de riesgo mira la cartera completa y puede frenar entradas nuevas.
    abiertas = [s for s in signals + estr_log + horiz_log if s.get("estado") == "abierta"]
    com = comite.evaluar(results, abiertas, cal["eventos"], velas_1h, account, cfg.get("comite"), signals + estr_log + horiz_log, now_ms)
    for b in com["bloqueos"]:
        print(f"comité: {b['activo']} ({b['origen']}) {b['decision']} bloqueada · {b['motivo']}")

    # 3) Cada mesa revisa sus mercados (solo estrategias que pasaron 5 años en su activo) y reporta al jefe general.
    desks = mesas.resumen(cfg, results, horiz, adopted, long_eval, rev)

    def firmado(asset_id: str, txt: str) -> str:
        f = mesas.firma(desks, asset_id)
        return f"{f}\n{txt}" if f else txt

    # 4) Se anotan las señales y se avisa.
    for res in results:
        asset = by_id[res["id"]]
        principal = next(o for o in res["agentes"] if o["kind"] == "principal")
        registro.record(signals, res, principal, asset.get("coste_pct", 0.1))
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
            if send:
                notify.telegram(firmado(res["id"], notify.message(asset, res, panel_url, usdclp)))
            state[res["id"]] = key
        for e in res.get("estrategias", []):
            if e.get("evento") == "entrada":
                estrategias.registrar(horiz_log if e["estrategia"] in horizontes.ESTRATEGIAS else estr_log, res["id"], e["estrategia"],
                                      {"evento": "entrada", "lado": e["direction"], "entrada": e["entry"], "stop": e["sl"],
                                       "t_in": e["vela_ms"]}, e["decision"] in ("COMPRAR", "VENDER"), asset.get("coste_pct", 0.1))
            skey, k2 = f"{res['id']}:{e['estrategia']}", f"{e['decision']}@{e['vela_ms']}"
            if e["decision"] in ALERT_DECISIONS and state.get(skey) != k2:
                history.append(store.clean({
                    "fecha": datetime.fromtimestamp(e["vela_ms"] / 1000, timezone.utc).isoformat(), "activo": res["id"],
                    "estrategia": e["estrategia"], "decision": e["decision"], "precio": res["precio_fuente"], "entry": e.get("entry"),
                    "sl": e.get("sl"), "lotes": (e.get("size") or {}).get("lotes"), "confianza": e.get("confianza"), "motivo": e["why"]}))
                if send:
                    notify.telegram(firmado(res["id"], strategy_message(asset, e, panel_url, usdclp)))
                state[skey] = k2

    # 5) Calendario: aviso una hora antes de cada dato fuerte (una sola vez por dato).
    avisados = state.get("_calendario", [])
    for ev in calendario.proximos(cal["eventos"], now_ms, 60):
        if ev["clave"] not in avisados:
            if send:
                notify.telegram(calendario.aviso(ev, now_ms))
            avisados.append(ev["clave"])
    state["_calendario"] = avisados[-60:]

    ultimo = store.clean({
        "generado_ms": now_ms, "usdclp": usdclp,
        "cuenta": {k: v for k, v in account.items() if k not in ("capital_usd", "capital")},
        "jefe": jefe.resumen(results, mercado, desks), "mesas": desks, "mercado": mercado, "activos": results, "errores": errors,
        "comite": {k: com[k] for k in ("estado", "texto", "bloqueos")}})
    signals = signals[-registro.MAX_SENALES:]
    forward = store.clean({"generado_ms": now_ms, **registro.stats(signals, account["riesgo_pct"], tests)})
    estr_log = estr_log[-registro.MAX_SENALES:]

    # 6) Reportes del jefe de mesa: plan del día a las 8:00 y balance del viernes (hora de Chile).
    pendientes = [args.reporte] if args.reporte else reporte.toca(state, now_ms, cfg.get("reportes"))
    for tipo in pendientes:
        textos = []
        if tipo == "diario":
            textos.append(reporte.diario(ultimo, com, cal, ses, forward, {"activos": adopted}, panel_url, now_ms))
        if tipo == "semanal":
            textos.append(reporte.semanal(signals, estr_log, account["riesgo_pct"], cal, {"activos": adopted}, panel_url, now_ms))
        if tipo in ("semanal", "revision"):
            # Revisión del jefe: backtest vs demo, y apaga o reactiva estrategias (lo aplica desde la próxima pasada).
            lab = store.read(OUT / "estrategias.json", {}) or {}
            r = revision.revisar(signals, estr_log, tests, lab, [a["id"] for a in cfg["activos"]], rev,
                                 account["riesgo_pct"], now_ms)
            rev = revision.guardar(r, rev)
            store.write(OUT / "revision.json", store.clean(rev))
            textos.append(revision.texto(r, panel_url))
        ok = True
        for txt in textos:
            ok = (notify.telegram(txt) if send else (print(txt) or False)) and ok
        print(f"reporte {tipo}: {'enviado' if ok else 'no enviado'}")
        if ok and not args.reporte:
            state[f"_reporte_{tipo}"] = datetime.fromtimestamp(now_ms / 1000, reporte.CL).date().isoformat()

    store.write(OUT / "ultimo.json", ultimo)
    store.write(OUT / "historial.json", history[-store.MAX_HISTORY:])
    store.write(OUT / "estado.json", state)
    store.write(OUT / "backtest.json", store.clean(tests))
    store.write(OUT / "sesiones.json", store.clean(ses))
    store.write(OUT / "cot.json", store.clean(sentiment))
    store.write(OUT / "calendario.json", store.clean(cal))
    store.write(OUT / "comite.json", store.clean(com))
    store.write(OUT / "senales.json", store.clean(signals))
    store.write(OUT / "senales_estrategias.json", store.clean(estr_log))
    if horiz_log or (OUT / "senales_horizontes.json").exists():
        store.write(OUT / "senales_horizontes.json", store.clean(horiz_log[-registro.MAX_SENALES:]))
    store.write(OUT / "forward.json", forward)
    return 1 if errors and not results else 0


if __name__ == "__main__":
    sys.exit(main())
