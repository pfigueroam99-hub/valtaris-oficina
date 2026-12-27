"""Ejecución automática en Interactive Brokers, SOLO en la cuenta de práctica (paper trading).

Cómo encaja con el resto:
  - La mesa (run.py en GitHub Actions) sigue decidiendo con reglas fijas: estrategia, comité de riesgo, calendario,
    revisión semanal. Publica sus decisiones en docs/data/ultimo.json.
  - Este módulo NO decide nada: lee esas decisiones y las ejecuta en IBKR con las mismas reglas de riesgo,
    más controles propios de la cuenta (posiciones máximas, pérdida diaria, señal vieja, precio que se escapó).
  - No hay IA en el camino de la orden. Cada orden lleva su stop loss en el mismo envío (orden "bracket"):
    si el stop no se puede poner, la entrada no se envía.

Seguridad:
  - Solo cuentas de práctica: IBKR numera las cuentas paper con "DU". Con otra cuenta el ejecutor se niega a operar.
    Esta versión no tiene modo de dinero real.
  - Las claves de IBKR no pasan por aquí: inicias sesión en IB Gateway, en tu máquina. El programa solo se conecta
    a 127.0.0.1 (puerto 4002 = Gateway paper).
  - Interruptor de emergencia: si existe el archivo PARAR (o IBKR_PARAR=1) no se abren posiciones nuevas.

La lógica (qué hacer con cada señal y de qué tamaño) está separada de la conexión para poder probarla sin IBKR.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field

ENTRADAS = ("COMPRAR", "VENDER")


@dataclass
class Contrato:
    """Cómo se llama el activo de la mesa en IBKR."""
    activo: str
    tipo: str                 # "CMDTY" (oro/plata al contado), "FUT" (futuro, se usa el vencimiento más cercano), "CASH", "CRYPTO"
    simbolo: str
    bolsa: str
    moneda: str = "USD"
    multiplicador: float = 1.0   # unidades del activo por 1 contrato (MES = 5 USD por punto, MCL = 100 barriles)
    minimo: float = 1.0          # tamaño mínimo y paso (1 contrato, 1 onza...)
    tick: float = 0.01           # paso de precio (MES 0,25; MBT 5)
    primaria: str = ""           # bolsa principal de una acción o ETF (ARCA, NASDAQ…), para que IBKR no dude


@dataclass
class Reglas:
    riesgo_pct: float = 0.5            # % de la cuenta que se arriesga hasta el stop
    tope_pct: float = 20.0             # tamaño máximo de la posición, % de la cuenta
    posiciones_max: int = 2
    perdida_diaria_max_pct: float = 3.0
    max_edad_min: float = 20.0         # una señal más vieja que esto (desde el cierre de la vela) no se ejecuta
    max_edad_diaria_h: float = 20.0    # estrategias de velas diarias: la vela diaria llega pasada la medianoche UTC
    max_desvio_stop: float = 0.5       # si el precio ya se movió más de medio stop a favor, no se entra (llegó tarde)


@dataclass
class Orden:
    accion: str                 # "ABRIR" o "CERRAR"
    activo: str
    clave: str                  # identifica la señal: no se ejecuta dos veces
    origen: str = ""            # estrategia que la pidió (reversion, tendencia, ruptura)
    lado: int = 0               # 1 compra, -1 venta
    cantidad: float = 0.0
    stop: float | None = None
    objetivo: float | None = None
    motivo: str = ""


@dataclass
class Plan:
    ordenes: list[Orden] = field(default_factory=list)
    omitidas: list[tuple[str, str]] = field(default_factory=list)   # (activo, por qué no)


def es_paper(cuenta: str) -> bool:
    return str(cuenta).upper().startswith("DU")


def tamano(precio: float, dist_stop: float, patrimonio_usd: float, c: Contrato, r: Reglas) -> float:
    """Contratos a operar: riesgo hasta el stop ≤ riesgo_pct y nocional ≤ tope_pct. Redondea hacia abajo."""
    if dist_stop <= 0 or precio <= 0 or patrimonio_usd <= 0:
        return 0.0
    q_riesgo = patrimonio_usd * r.riesgo_pct / 100 / (dist_stop * c.multiplicador)
    q_tope = patrimonio_usd * r.tope_pct / 100 / (precio * c.multiplicador)
    q = min(q_riesgo, q_tope)
    return math.floor(q / c.minimo + 1e-9) * c.minimo


def dimensionar(activo: str, entrada: float, stop: float, broker: dict | None) -> tuple[dict | None, str | None]:
    """Tamaño de una señal en el bróker conectado, para que la mesa decida con lo que de verdad se puede ejecutar.
    `broker`: {"contratos", "reglas", "capital", "precios"} (precios: símbolo del ETF → último).
    Devuelve (tamaño, None), (None, motivo por el que no se puede operar) o (None, None) si falta el precio del ETF:
    en ese caso decide el ejecutor, que sí ve el precio de IBKR."""
    if broker is None:
        return None, None
    c, r = broker["contratos"].get(activo), broker["reglas"]
    if c is None:
        return None, f"{activo} no está habilitado para operar en el bróker conectado (IBKR)."
    px = (broker.get("precios") or {}).get(c.simbolo) if c.tipo == "STK" else entrada   # los ETF van en otra escala
    if not px:
        return None, None
    dist = px * abs(entrada - stop) / entrada
    capital = broker["capital"]
    q = tamano(px, dist, capital, c, r)
    riesgo_min, riesgo_max = c.minimo * dist * c.multiplicador, capital * r.riesgo_pct / 100
    if q < c.minimo:
        por = (f"arriesga {riesgo_min:,.0f} USD y el máximo por operación es {riesgo_max:,.0f} USD" if riesgo_min > riesgo_max
               else f"supera el tope de {r.tope_pct:.0f}% del capital")
        return None, f"el tamaño mínimo en IBKR ({c.minimo:g} {c.simbolo}) {por}."
    riesgo = q * dist * c.multiplicador
    return {"cantidad": q, "simbolo": c.simbolo, "nocional_usd": q * px * c.multiplicador, "riesgo_usd": riesgo,
            "riesgo_pct_real": 100 * riesgo / capital}, None


def _senales(ultimo: dict) -> list[dict]:
    """Decisiones de la mesa, ya filtradas por el comité: reversión Bollinger y estrategias adoptadas."""
    out = []
    for a in ultimo.get("activos") or []:
        c = a.get("consenso") or {}
        fuente = a.get("precio_fuente")
        out.append({"activo": a["id"], "origen": "reversion", "decision": c.get("decision"), "entry": c.get("entry"),
                    "sl": c.get("sl"), "tp": c.get("tp"), "vela_ms": a.get("vela_cerrada_ms"), "why": c.get("why", ""),
                    "diaria": False, "px_fuente": fuente})
        for e in a.get("estrategias") or []:
            out.append({"activo": a["id"], "origen": e.get("estrategia"), "decision": e.get("decision"), "entry": e.get("entry"),
                        "sl": e.get("sl"), "tp": e.get("tp"), "vela_ms": e.get("vela_ms"), "why": e.get("why", ""),
                        "diaria": e.get("horizonte") in ("mediano", "largo"), "px_fuente": fuente})
    return out


def planificar(ultimo: dict, contratos: dict[str, Contrato], posiciones: dict[str, float], precios: dict[str, float],
               patrimonio_usd: float, resultado_dia_pct: float, hechas: set[str], reglas: Reglas, now_ms: int,
               parar: bool = False, origenes: dict[str, str] | None = None, sin_posicion: dict[str, int] | None = None) -> Plan:
    """Decide qué órdenes enviar. `posiciones`: activo → cantidad firmada en IBKR. `precios`: activo → último en IBKR.
    `origenes`: activo → estrategia que abrió la posición (un CERRAR de otra estrategia no la toca).
    `sin_posicion`: memoria entre pasadas para cerrar_salidas_perdidas (se guarda en el estado del ejecutor)."""
    origenes = origenes or {}
    plan = Plan()
    abiertas = sum(1 for q in posiciones.values() if q)
    for s in _senales(ultimo):
        act, d = s["activo"], s["decision"]
        clave = f"{act}:{s['origen']}:{d}@{s['vela_ms']}"
        if d not in ENTRADAS + ("CERRAR",) or clave in hechas:
            continue
        c = contratos.get(act)
        if c is None:
            plan.omitidas.append((act, f"{d}: el activo no está configurado para IBKR."))
            continue
        pos = posiciones.get(act, 0)
        if d == "CERRAR":
            if pos and origenes.get(act, s["origen"]) == s["origen"]:
                plan.ordenes.append(Orden("CERRAR", act, clave, origen=s["origen"], lado=-1 if pos > 0 else 1, cantidad=abs(pos),
                                          motivo=f"La mesa dice CERRAR ({s['origen']}). {s['why'][:160]}"))
            continue
        lado = 1 if d == "COMPRAR" else -1
        edad = (now_ms - (s["vela_ms"] or 0)) / 60_000
        px = precios.get(act)
        if parar:
            plan.omitidas.append((act, f"{d}: interruptor de emergencia activado (PARAR)."))
        elif edad > (reglas.max_edad_diaria_h * 60 if s.get("diaria") else reglas.max_edad_min):
            maximo = f"{reglas.max_edad_diaria_h:.0f} h" if s.get("diaria") else f"{reglas.max_edad_min:.0f} min"
            plan.omitidas.append((act, f"{d}: la señal tiene {edad:.0f} min; el máximo es {maximo}."))
        elif pos:
            plan.omitidas.append((act, f"{d}: ya hay una posición abierta en {act}."))
        elif abiertas >= reglas.posiciones_max:
            plan.omitidas.append((act, f"{d}: ya hay {abiertas} posiciones abiertas (máximo {reglas.posiciones_max})."))
        elif resultado_dia_pct <= -reglas.perdida_diaria_max_pct:
            plan.omitidas.append((act, f"{d}: la cuenta pierde {resultado_dia_pct:.2f}% hoy (tope −{reglas.perdida_diaria_max_pct}%)."))
        elif s["entry"] is None or s["sl"] is None or not px:
            plan.omitidas.append((act, f"{d}: falta el precio de IBKR, la entrada o el stop."))
        else:
            # Los precios de la mesa (CNBC/Dukascopy/Binance) y los de IBKR no son iguales, y a veces ni siquiera están en
            # la misma escala (el S&P 500 se opera con el ETF SPY, que vale una décima parte). Por eso el stop y el
            # objetivo se pasan como PORCENTAJE de la entrada y se aplican al precio de IBKR.
            dist_pct = abs(s["entry"] - s["sl"]) / s["entry"]
            dist = px * dist_pct
            # "¿Se llegó tarde?" se mide con el precio de la propia mesa (misma escala que la señal).
            ref = s.get("px_fuente") or px
            avance = (ref - s["entry"]) * lado / (abs(s["entry"] - s["sl"]) or 1e-12)
            if avance > reglas.max_desvio_stop:
                plan.omitidas.append((act, f"{d}: el precio ya se movió {avance:.1f} stops a favor; se llegó tarde."))
            else:
                q = tamano(px, dist, patrimonio_usd, c, reglas)
                if q < c.minimo:
                    plan.omitidas.append((act, f"{d}: con {reglas.riesgo_pct}% de riesgo el tamaño queda bajo el mínimo "
                                               f"({c.minimo} {c.simbolo}): 1 {c.simbolo} arriesga {dist * c.multiplicador:,.0f} USD y el "
                                               f"máximo es {patrimonio_usd * reglas.riesgo_pct / 100:,.0f} USD. No se entra."))
                else:
                    tp = px * (1 + lado * abs(s["tp"] - s["entry"]) / s["entry"]) if s.get("tp") is not None else None
                    plan.ordenes.append(Orden("ABRIR", act, clave, origen=s["origen"], lado=lado, cantidad=q, stop=px - lado * dist, objetivo=tp,
                                              motivo=f"{d} {act} ({s['origen']}). {s['why'][:160]}"))
                    abiertas += 1
        hechas.add(clave)    # una señal omitida tampoco se reintenta en la pasada siguiente
    if sin_posicion is not None:
        cerrar_salidas_perdidas(plan, ultimo, posiciones, origenes, sin_posicion)
    return plan


def cerrar_salidas_perdidas(plan: Plan, ultimo: dict, posiciones: dict[str, float], origenes: dict[str, str],
                            sin_posicion: dict[str, int]) -> None:
    """Cierra posiciones cuya estrategia ya salió mientras el ejecutor estaba apagado (por ejemplo, de noche).

    La señal CERRAR dura una sola pasada de la mesa: si el PC estaba apagado, se pierde y la posición queda solo con el
    stop. Si la estrategia que abrió la posición dice NADA (ya no tiene posición) en dos pasadas distintas de la mesa,
    se cierra. Dos pasadas para no cerrar por un dato suelto."""
    gen = int(ultimo.get("generado_ms") or 0)
    ya = {o.activo for o in plan.ordenes if o.accion == "CERRAR"}
    decisiones: dict[tuple[str, str], set] = {}
    for s in _senales(ultimo):
        if s["origen"] != "reversion":
            decisiones.setdefault((s["activo"], s["origen"]), set()).add(s["decision"])
    for act in list(sin_posicion):
        if not posiciones.get(act):
            sin_posicion.pop(act)
    for act, q in posiciones.items():
        org = origenes.get(act)
        if not q or not org or act in ya:
            continue
        if decisiones.get((act, org)) != {"NADA"}:
            sin_posicion.pop(act, None)
            continue
        visto = sin_posicion.get(act)
        if visto is None or not gen:
            sin_posicion[act] = gen
        elif gen > visto:
            plan.ordenes.append(Orden("CERRAR", act, f"{act}:{org}:CERRAR-perdido@{gen}", origen=org, lado=-1 if q > 0 else 1,
                                      cantidad=abs(q), motivo=f"{org} ya no tiene posición en la mesa (la salida llegó con el "
                                                              "ejecutor apagado). Se cierra para seguir la regla."))
            sin_posicion.pop(act)


# ---------------- conexión con IBKR (ib_async) ----------------

class IBKR:
    """Envoltorio mínimo sobre ib_async. Solo se usa en la máquina donde corre IB Gateway."""

    def __init__(self, host: str, puerto: int, client_id: int):
        from ib_async import IB   # se instala con: pip install ib_async
        self.ib = IB()
        self.ib.connect(host, puerto, clientId=client_id, timeout=20)
        self.ib.reqMarketDataType(3)   # en vivo si la cuenta tiene la suscripción; si no, con retraso (gratis)
        self._contratos: dict[str, object] = {}

    def cuenta(self) -> str:
        return self.ib.managedAccounts()[0]

    def patrimonio_usd(self) -> float:
        for v in self.ib.accountSummary():
            if v.tag == "NetLiquidation" and v.currency in ("USD", "BASE"):
                return float(v.value)
        raise RuntimeError("IBKR no informó el patrimonio (NetLiquidation).")

    def contrato(self, c: Contrato):
        if c.activo not in self._contratos:
            from ib_async import Contract, ContFuture, Future
            if c.tipo == "FUT":
                cf = ContFuture(c.simbolo, c.bolsa, currency=c.moneda)
                self.ib.qualifyContracts(cf)
                k = Future(conId=cf.conId, exchange=c.bolsa)
            else:
                k = Contract(secType=c.tipo, symbol=c.simbolo, exchange=c.bolsa, currency=c.moneda,
                             primaryExchange=c.primaria)
            self.ib.qualifyContracts(k)
            self._contratos[c.activo] = k
        return self._contratos[c.activo]

    def precio(self, c: Contrato) -> float | None:
        k = self.contrato(c)
        t = self.ib.reqMktData(k, "", False, False)
        try:
            for _ in range(40):
                self.ib.sleep(0.25)
                px = t.marketPrice()
                if px and px == px and px > 0:
                    return float(px)
            px = t.close
            return float(px) if px and px == px and px > 0 else None
        finally:
            self.ib.cancelMktData(k)

    def posiciones(self, contratos: dict[str, Contrato]) -> dict[str, float]:
        por_id = {}
        for act, c in contratos.items():
            try:
                por_id[self.contrato(c).conId] = act
            except Exception:
                pass
        out = {}
        for p in self.ib.positions():
            act = por_id.get(p.contract.conId)
            if act and p.position:
                out[act] = float(p.position)
        return out

    def abrir(self, c: Contrato, o: Orden) -> list[int]:
        """Orden bracket: entrada a mercado + stop obligatorio (+ objetivo si la estrategia lo tiene), todo junto."""
        from ib_async import LimitOrder, MarketOrder, StopOrder
        k = self.contrato(c)
        acc, inv = ("BUY", "SELL") if o.lado == 1 else ("SELL", "BUY")
        rnd = lambda x: round(round(x / c.tick) * c.tick, 10)
        padre = MarketOrder(acc, o.cantidad, transmit=False, orderRef="valtaris")
        padre.orderId = self.ib.client.getReqId()
        hijos = []
        if o.objetivo is not None:
            hijos.append(LimitOrder(inv, o.cantidad, rnd(o.objetivo), parentId=padre.orderId, transmit=False,
                                    tif="GTC", orderRef="valtaris"))
        stop = StopOrder(inv, o.cantidad, rnd(o.stop), parentId=padre.orderId, transmit=True, tif="GTC", orderRef="valtaris")
        hijos.append(stop)
        ids = []
        for x in [padre] + hijos:   # el último (el stop) lleva transmit=True: IBKR recibe las tres juntas o ninguna
            ids.append(self.ib.placeOrder(k, x).order.orderId)
        return ids

    def cerrar(self, c: Contrato, o: Orden) -> list[int]:
        from ib_async import MarketOrder
        k = self.contrato(c)
        for t in self.ib.openTrades():
            if t.contract.conId == k.conId:
                self.ib.cancelOrder(t.order)
        return [self.ib.placeOrder(k, MarketOrder("BUY" if o.lado == 1 else "SELL", o.cantidad, orderRef="valtaris")).order.orderId]

    def cerrar_todo(self) -> None:
        self.ib.reqGlobalCancel()
        for p in self.ib.positions():
            if p.position:
                from ib_async import MarketOrder
                k = p.contract
                k.exchange = k.exchange or "SMART"
                self.ib.placeOrder(k, MarketOrder("SELL" if p.position > 0 else "BUY", abs(p.position), orderRef="valtaris"))

    def desconectar(self) -> None:
        self.ib.disconnect()


def contratos_desde_config(cfg: dict) -> dict[str, Contrato]:
    out = {}
    for act, v in (cfg.get("ibkr", {}).get("contratos") or {}).items():
        if v.get("activo", True):
            out[act] = Contrato(activo=act, tipo=v["tipo"], simbolo=v["simbolo"], bolsa=v["bolsa"], moneda=v.get("moneda", "USD"),
                                multiplicador=float(v.get("multiplicador", 1)), minimo=float(v.get("minimo", 1)),
                                tick=float(v.get("tick", 0.01)), primaria=v.get("primaria", ""))
    return out


def reglas_desde_config(cfg: dict) -> Reglas:
    c, r = cfg.get("ibkr", {}), Reglas()
    for k in ("riesgo_pct", "tope_pct", "posiciones_max", "perdida_diaria_max_pct", "max_edad_min", "max_edad_diaria_h",
              "max_desvio_stop"):
        if k in c:
            setattr(r, k, type(getattr(r, k))(c[k]))
    if r.riesgo_pct > 1:
        raise SystemExit("riesgo_pct en [ibkr] supera el 1%: bájalo en config.toml.")
    return r


def leer_estado(path) -> dict:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def guardar_estado(path, est: dict) -> None:
    est["hechas"] = list(est.get("hechas", []))[-500:]   # en orden de llegada: se olvidan las más viejas
    est["actualizado"] = time.strftime("%Y-%m-%d %H:%M:%S")
    path.write_text(json.dumps(est, ensure_ascii=False, indent=1))
