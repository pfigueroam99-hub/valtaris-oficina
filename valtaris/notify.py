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


def message(asset: dict, res: dict, panel_url: str | None) -> str:
    c, name = res["consenso"], asset["activo_xtb"]
    d = c["decision"]
    lines = [f"{d} {name} ({n(res['precio_fuente'])} en {res['fuente']})"]
    if d in ("COMPRAR", "VENDER"):
        s = c.get("size") or {}
        tam = (f"Tamaño {s['lotes']:.2f} lotes · riesgo {fmt(s['riesgo_usd'])} USD" if s.get("lotes") is not None
               else "Tamaño: calcúlalo en el panel con tu capital")
        lines += [f"Entrada {fmt(c['entry'])} | Stop {fmt(c['sl'])} | TP {fmt(c['tp'])} (media, se mueve)",
                  f"{tam} · confianza {c['confianza']}",
                  "Pon el stop en el ticket ANTES de confirmar. Ajusta niveles a la diferencia de precio con XTB.",
                  "No entres si hoy ya pierdes 3%, si ya tienes 2 posiciones o una en un activo que se mueve junto (oro-plata, Brent-WTI).",
                  "Anótala en la bitácora del panel (Mesa)."]
    lines.append(c["why"])
    if panel_url:
        lines.append(panel_url)
    return "\n".join(lines)
