"""Avisos por Telegram. El token y el chat se leen de variables de entorno (secretos de GitHub)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .agents.base import n


def telegram(text: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("[aviso] Telegram sin configurar; mensaje no enviado:\n" + text)
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20) as r:
            return json.loads(r.read()).get("ok", False)
    except urllib.error.HTTPError as e:  # nunca imprimir la URL: lleva el token
        try:
            desc = json.loads(e.read()).get("description", "")
        except Exception:
            desc = ""
        hint = {401: "el token está mal copiado", 400: "el chat id está mal o no le has escrito al bot",
                403: "el bot está bloqueado o no le has escrito"}.get(e.code, "")
        print(f"[aviso] Telegram respondió {e.code}: {desc} {('-> ' + hint) if hint else ''}")
        return False
    except Exception as e:
        print(f"[aviso] Telegram falló: {type(e).__name__}")
        return False


def fmt(x):
    return f"{n(x)}" if isinstance(x, (int, float)) else "-"


def _dist(a, b) -> str:
    return fmt(abs(a - b))


def orden(name: str, nombre: str, d: str, entry: float, sl: float, tp: float | None, size: dict | None, usdclp: float | None,
          tp_txt: str) -> list[str]:
    """Bloque de la orden para XTB: activo, dirección, entrada, stop, take profit, tamaño y riesgo."""
    compra = d == "COMPRAR"
    lado, bajo, sobre = ("COMPRA" if compra else "VENTA"), ("bajo" if compra else "sobre"), ("sobre" if compra else "bajo")
    lines = [f"{'🟢' if compra else '🔴'} {lado} {nombre} · en XTB: {name}",
             f"Entrada: {fmt(entry)}",
             f"Stop loss: {fmt(sl)} ({_dist(entry, sl)} {bajo} la entrada)"]
    lines.append(f"Take profit: {fmt(tp)} ({_dist(entry, tp)} {sobre} la entrada) · {tp_txt}" if tp is not None else f"Take profit: {tp_txt}")
    s = size or {}
    if s.get("lotes") is not None:
        clp = f" ≈ {fmt(s['riesgo_usd'] * usdclp).split(',')[0]} CLP" if usdclp else ""
        lines.append(f"Tamaño: {fmt(s['lotes'])} lotes · si salta el stop pierdes {fmt(s['riesgo_usd'])} USD{clp} "
                     f"({fmt(s['riesgo_pct_real'])}% de la cuenta)")
    else:
        lines.append("Tamaño: calcúlalo en el panel con tu capital (o crea la variable VALTARIS_CAPITAL en GitHub).")
    lines += ["En xStation: abre el ticket, elige " + ("Comprar" if compra else "Vender") + ", pon los lotes y escribe el stop"
              + (" y el take profit" if tp is not None else "") + " ANTES de confirmar.",
              f"Si el precio de XTB es distinto al de entrada, usa las distancias: stop a {_dist(entry, sl)} {bajo} tu precio"
              + (f" y take profit a {_dist(entry, tp)} {sobre}." if tp is not None else ".")]
    return lines


def message(asset: dict, res: dict, panel_url: str | None, usdclp: float | None = None) -> str:
    c, name = res["consenso"], asset["activo_xtb"]
    d = c["decision"]
    if d in ("COMPRAR", "VENDER"):
        lines = orden(name, asset.get("nombre", name), d, c["entry"], c["sl"], c.get("tp"), c.get("size"), usdclp,
                      "es la media de Bollinger y se mueve: si llega antes, te aviso CERRAR")
        lines += [f"Confianza: {c['confianza']} · precio de referencia {n(res['precio_fuente'])} ({res['fuente']})",
                  "No entres si hoy ya pierdes 3%, si ya tienes 2 posiciones o una en un activo que se mueve junto (oro-plata, Brent-WTI).",
                  "Anótala en la bitácora del panel (Mesa)."]
    else:
        lines = [f"{d} {name} ({n(res['precio_fuente'])} en {res['fuente']})"]
    lines.append(c["why"])
    if panel_url:
        lines.append(panel_url)
    return "\n".join(lines)
