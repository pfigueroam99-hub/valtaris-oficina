"""Titulares recientes desde Google News (RSS público) y un puntaje simple por palabras clave.

El puntaje es determinista y burdo a propósito: solo sirve de contexto para el analista
fundamental. Nunca abre operaciones.
"""
from __future__ import annotations

import email.utils
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def headlines(query: str, lang: str = "es-419", country: str = "CL", n: int = 8) -> list[dict]:
    q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={q}+when:2d&hl={lang}&gl={country}&ceid={country}:{lang.split('-')[0]}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        root = ET.fromstring(r.read())
    out = []
    for it in root.findall(".//item"):
        title = (it.findtext("title") or "").strip()
        src = it.findtext("source") or ""
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        try:
            ts = int(email.utils.parsedate_to_datetime(it.findtext("pubDate")).timestamp() * 1000)
        except Exception:
            ts = None
        out.append({"titulo": title, "fuente": src, "url": it.findtext("link"), "ms": ts})
    out.sort(key=lambda x: x["ms"] or 0, reverse=True)
    seen, uniq = set(), []
    for h in out:
        k = re.sub(r"\W+", "", h["titulo"].lower())[:60]
        if k not in seen:
            seen.add(k)
            uniq.append(h)
    return uniq[:n]


def score(items: list[dict], bull: list[str], bear: list[str]) -> tuple[int, list[dict]]:
    """+1 por titular con palabras alcistas, -1 con bajistas. Marca cada titular."""
    total = 0
    for h in items:
        t = h["titulo"].lower()
        b = sum(w in t for w in bull)
        s = sum(w in t for w in bear)
        h["tono"] = 1 if b > s else -1 if s > b else 0
        total += h["tono"]
    return total, items
