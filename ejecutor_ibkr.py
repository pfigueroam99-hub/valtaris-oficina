"""Valtaris · ejecutor automático en Interactive Brokers (SOLO cuenta de práctica).

Corre en una máquina siempre encendida, junto a IB Gateway (no en GitHub Actions). Cada minuto:
  1. Descarga las decisiones de la mesa (docs/data/ultimo.json): ya pasaron por la estrategia, el comité de riesgo,
     el calendario y la revisión semanal. Aquí no se decide nada nuevo.
  2. Revisa la cuenta en IBKR: que sea de práctica (empieza con DU), patrimonio, resultado del día, posiciones.
  3. Para cada COMPRAR/VENDER nuevo: calcula el tamaño (0,5% de riesgo hasta el stop) y envía entrada + stop
     (+ objetivo si la estrategia lo tiene) en una sola orden bracket. Para cada CERRAR: cierra esa posición.
  4. Anota todo en logs/ejecutor.log y logs/ordenes.csv, y avisa por Telegram si configuraste el bot.

Uso:
  python ejecutor_ibkr.py --simular          sin IBKR: muestra qué haría con las señales de ahora (para probar)
  python ejecutor_ibkr.py --probar-conexion  se conecta a IB Gateway, muestra cuenta, patrimonio y precios, y sale
  python ejecutor_ibkr.py                    funciona solo, cada minuto
  python ejecutor_ibkr.py --cerrar-todo      cancela órdenes y cierra todas las posiciones de la cuenta paper

Configuración: archivo .env junto a este archivo (ver .env.ejemplo) y la sección [ibkr] de config.toml.
Parada de emergencia: crea un archivo llamado PARAR en esta carpeta (no abre nada nuevo; lo abierto sigue con su stop).
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import time
import tomllib
import urllib.request
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

from valtaris import ibkr, notify

ROOT = Path(__file__).parent
LOGS = ROOT / "logs"
ESTADO = LOGS / "ejecutor_estado.json"
CL = ZoneInfo("America/Santiago")
log = logging.getLogger("ejecutor")


def cargar_env(path: Path) -> None:
    """Lee .env (CLAVE=valor por línea) sin librerías extra. Lo que ya esté en el entorno manda."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def preparar_logs() -> None:
    LOGS.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = RotatingFileHandler(LOGS / "ejecutor.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    sh = logging.StreamHandler(sys.stdout)
    for h in (fh, sh):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)


def anotar_orden(o: ibkr.Orden, ids: list[int], precio: float | None, cuenta: str) -> None:
    f = LOGS / "ordenes.csv"
    nuevo = not f.exists()
    with f.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        if nuevo:
            w.writerow(["fecha_chile", "cuenta", "accion", "activo", "estrategia", "lado", "cantidad", "precio_ref", "stop",
                        "objetivo", "ids_ibkr", "clave", "motivo"])
        w.writerow([datetime.now(CL).strftime("%Y-%m-%d %H:%M:%S"), cuenta, o.accion, o.activo, o.origen,
                    "compra" if o.lado == 1 else "venta", o.cantidad, precio, o.stop, o.objetivo, " ".join(map(str, ids)), o.clave,
                    o.motivo])


def descargar(url: str) -> dict:
    req = urllib.request.Request(f"{url}?t={int(time.time())}", headers={"User-Agent": "valtaris-ejecutor", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def reglas_desde(cfg: dict) -> ibkr.Reglas:
    c = cfg.get("ibkr", {})
    r = ibkr.Reglas()
    for k in ("riesgo_pct", "tope_pct", "posiciones_max", "perdida_diaria_max_pct", "max_edad_min", "max_edad_diaria_h",
              "max_desvio_stop"):
        if k in c:
            setattr(r, k, type(getattr(r, k))(c[k]))
    if r.riesgo_pct > 1:
        raise SystemExit("riesgo_pct en [ibkr] supera el 1%: bájalo en config.toml.")
    return r


def aviso(txt: str) -> None:
    if os.environ.get("TELEGRAM_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        notify.telegram(txt)


def pasada(broker, cfg: dict, contratos: dict, reglas: ibkr.Reglas, est: dict, url: str, simular: bool) -> None:
    ultimo = descargar(url)
    now_ms = int(time.time() * 1000)
    if now_ms - (ultimo.get("generado_ms") or 0) > 40 * 60_000:
        log.warning("Las decisiones de la mesa tienen más de 40 min: ¿está corriendo el vigilante en GitHub?")
    cuenta = broker.cuenta()
    if not ibkr.es_paper(cuenta):
        raise SystemExit(f"La cuenta {cuenta} NO es de práctica (las de práctica empiezan con DU). "
                         "Esta versión solo opera en paper: cierra sesión en IB Gateway y entra en modo Paper Trading.")
    patrimonio = broker.patrimonio_usd()
    ref = float(os.environ.get("VALTARIS_CAPITAL_USD") or cfg.get("ibkr", {}).get("capital_referencia_usd") or patrimonio)
    capital = min(patrimonio, ref)      # la cuenta paper trae 1.000.000 USD: se opera como si fuera tu cuenta real
    hoy = datetime.now(CL).date().isoformat()
    if est.get("dia") != hoy:
        est["dia"], est["patrimonio_inicio_dia"] = hoy, patrimonio
    res_dia = 100 * (patrimonio - est.get("patrimonio_inicio_dia", patrimonio)) / capital if capital else 0.0
    posiciones = broker.posiciones(contratos)
    # Precios solo de los activos con una entrada nueva (cada consulta cuesta tiempo).
    candidatos = {s["activo"] for s in ibkr._senales(ultimo) if s["decision"] in ibkr.ENTRADAS}
    precios = {}
    for a in candidatos & contratos.keys():
        try:
            precios[a] = broker.precio(contratos[a])
        except Exception as e:
            log.error(f"precio {a}: {e}")
    hechas = set(est.get("hechas", []))
    parar = (ROOT / "PARAR").exists() or os.environ.get("IBKR_PARAR") == "1"
    origenes = est.setdefault("origenes", {})
    plan = ibkr.planificar(ultimo, contratos, posiciones, precios, capital, res_dia, hechas, reglas, now_ms, parar, origenes,
                           est.setdefault("sin_posicion", {}))
    est["hechas"] = est.get("hechas", []) + sorted(hechas - set(est.get("hechas", [])))
    for act, why in plan.omitidas:
        log.info(f"no se ejecuta {act}: {why}")
    for o in plan.ordenes:
        c = contratos[o.activo]
        try:
            ids = broker.abrir(c, o) if o.accion == "ABRIR" else broker.cerrar(c, o)
        except Exception as e:
            log.error(f"{o.accion} {o.activo} falló: {e}")
            aviso(f"⚠️ IBKR paper: no se pudo {o.accion.lower()} {o.activo}: {e}")
            continue
        if o.accion == "ABRIR":
            origenes[o.activo] = o.origen
        else:
            origenes.pop(o.activo, None)
        anotar_orden(o, ids, precios.get(o.activo), cuenta)
        lado = "COMPRA" if o.lado == 1 else "VENTA"
        txt = (f"🤖 IBKR paper{' (simulado)' if simular else ''}: {o.accion} {o.activo} · {lado} {o.cantidad:g} {c.simbolo}"
               + (f" · stop {o.stop:,.2f}" if o.stop else "") + (f" · objetivo {o.objetivo:,.2f}" if o.objetivo else "")
               + f"\n{o.motivo}")
        log.info(txt.replace("\n", " · "))
        if not simular:
            aviso(txt)
    log.info(f"pasada OK · cuenta {cuenta} · patrimonio {patrimonio:,.0f} USD (se opera con {capital:,.0f}) · hoy {res_dia:+.2f}% · "
             f"posiciones {posiciones or 'ninguna'} · órdenes {len(plan.ordenes)}")


class Simulado:
    """Sin IBKR: precios de la mesa, cuenta de práctica ficticia. Sirve para ver qué haría el ejecutor."""

    def __init__(self, url: str, capital_usd: float):
        self.url, self.capital = url, capital_usd

    def cuenta(self):
        return "DU0000000"

    def patrimonio_usd(self):
        return self.capital

    def posiciones(self, contratos):
        return {}

    def precio(self, c):
        u = descargar(self.url)
        return next((a["precio_fuente"] for a in u.get("activos", []) if a["id"] == c.activo), None)

    def abrir(self, c, o):
        return [0]

    def cerrar(self, c, o):
        return [0]


def _conectado(broker) -> bool:
    try:
        return broker.ib.isConnected()
    except Exception:
        return False


def _perdida(broker, caido_desde, e) -> None:
    """Cierra lo que quede de la conexión y avisa por Telegram la primera vez. Devuelve None (sin conexión)."""
    if broker is not None:
        try:
            broker.desconectar()
        except Exception:
            pass
    if caido_desde is None:
        aviso("⚠️ IBKR paper: se cortó la conexión con IB Gateway. Reintento solo cada pocos minutos. "
              "Si no vuelve, revisa que IB Gateway esté abierto y con la sesión iniciada. "
              "Las posiciones abiertas siguen protegidas por su stop en IBKR.")
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--simular", action="store_true", help="sin IBKR, solo muestra qué haría")
    ap.add_argument("--capital-usd", type=float, default=10_000, help="patrimonio ficticio para --simular")
    ap.add_argument("--probar-conexion", action="store_true")
    ap.add_argument("--una-vez", action="store_true", help="una sola pasada y termina")
    ap.add_argument("--cerrar-todo", action="store_true")
    args = ap.parse_args()
    cargar_env(ROOT / ".env")
    preparar_logs()
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    contratos = ibkr.contratos_desde_config(cfg)
    reglas = reglas_desde(cfg)
    url = os.environ.get("VALTARIS_SENALES_URL") or cfg.get("ibkr", {}).get("url_senales")
    cada = int(cfg.get("ibkr", {}).get("cada_segundos", 60))
    host = os.environ.get("IBKR_HOST", "127.0.0.1")
    puerto = int(os.environ.get("IBKR_PUERTO", "4002"))      # 4002 = IB Gateway paper (4001 sería real: no se usa)
    cid = int(os.environ.get("IBKR_CLIENT_ID", "7"))
    if puerto in (4001, 7496):
        raise SystemExit(f"El puerto {puerto} es el de cuenta REAL. Usa 4002 (IB Gateway paper) o 7497 (TWS paper).")

    if args.simular:
        est = {}
        pasada(Simulado(url, args.capital_usd), cfg, contratos, reglas, est, url, True)
        return 0

    est = ibkr.leer_estado(ESTADO)
    broker = None
    caido_desde = None      # cuándo se perdió la conexión (para avisar una sola vez y esperar cada vez más)
    fallos = 0
    while True:
        try:
            if broker is None:
                log.info(f"conectando a IB Gateway en {host}:{puerto} …")
                broker = ibkr.IBKR(host, puerto, cid)
                cuenta = broker.cuenta()
                if not ibkr.es_paper(cuenta):
                    broker.desconectar()
                    raise SystemExit(f"La cuenta {cuenta} NO es de práctica. Este ejecutor solo opera cuentas paper (DU…).")
                log.info(f"conectado a la cuenta de práctica {cuenta}")
                if caido_desde is not None:
                    minutos = (time.time() - caido_desde) / 60
                    aviso(f"✅ IBKR paper: volví a conectarme con IB Gateway tras {minutos:.0f} min. Sigo operando.")
                caido_desde, fallos = None, 0
            if args.probar_conexion:
                log.info(f"patrimonio {broker.patrimonio_usd():,.2f} USD · posiciones {broker.posiciones(contratos)}")
                for a, c in contratos.items():
                    try:
                        log.info(f"{a} → {c.simbolo}: precio {broker.precio(c)}")
                    except Exception as e:
                        log.error(f"{a} → {c.simbolo}: {e}")
                broker.desconectar()
                return 0
            if args.cerrar_todo:
                broker.cerrar_todo()
                log.info("órdenes canceladas y posiciones cerradas (cuenta paper).")
                aviso("🛑 IBKR paper: cerré todas las posiciones y cancelé las órdenes.")
                broker.desconectar()
                return 0
            pasada(broker, cfg, contratos, reglas, est, url, False)
            ibkr.guardar_estado(ESTADO, est)
        except SystemExit:
            raise
        except KeyboardInterrupt:
            break
        except Exception as e:
            log.error(f"error en la pasada: {type(e).__name__}: {e}")
            if broker is None or not _conectado(broker):
                broker = _perdida(broker, caido_desde, e)
                caido_desde = caido_desde or time.time()
                fallos += 1
        if args.una_vez or args.probar_conexion or args.cerrar_todo:
            break
        espera = cada if broker is not None else min(300, 30 * max(1, fallos))   # sin conexión: 30 s, 60 s… hasta 5 min
        try:
            if broker is not None:
                broker.ib.sleep(espera)
            else:
                time.sleep(espera)
        except KeyboardInterrupt:
            break
        except Exception as e:
            # IB Gateway se cayó o se reinició mientras el bot esperaba: no se detiene, se reconecta.
            log.error(f"se perdió la conexión con IB Gateway: {type(e).__name__}: {e}")
            broker = _perdida(broker, caido_desde, e)
            caido_desde = caido_desde or time.time()
            fallos += 1
    if broker:
        broker.desconectar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
