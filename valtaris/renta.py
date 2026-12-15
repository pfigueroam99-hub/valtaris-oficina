"""Fondo de renta y dividendos: renta variable que paga dividendos + renta fija (bonos), con datos históricos largos.

Datos (gratis, sin clave): serie mensual de Robert Shiller (Universidad de Yale) publicada en
github.com/datasets/s-and-p-500: precio y dividendos del S&P 500 y la tasa del bono del Tesoro de EE. UU. a 10 años.
  - Acciones: S&P 500 con sus dividendos (aproxima a un ETF de dividendos o de S&P 500 que reparte).
  - Bonos: un bono del Tesoro a 10 años que se renueva cada mes: cobra su interés y gana o pierde cuando suben o bajan
    las tasas (fórmula de precio de un bono, no un supuesto).
Se informa la rentabilidad total, cuánto de eso llega como ingreso (dividendos + intereses) y la peor caída.
"""
from __future__ import annotations

import csv
import io

from .historia import _get

URL = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"


def cargar(texto: str | None = None) -> list[dict]:
    texto = texto if texto is not None else _get(URL).decode()
    rows, div = [], None
    for r in csv.DictReader(io.StringIO(texto)):
        try:
            p, y = float(r["SP500"]), float(r["Long Interest Rate"]) / 100
        except (ValueError, TypeError):
            continue
        if r.get("Dividend"):
            div = float(r["Dividend"])
        if div is None:
            continue
        rows.append({"mes": r["Date"][:7], "precio": p, "dividendo": div, "tasa": y})   # dividendo anual; el último conocido
    return rows


def _precio_bono(cupon: float, tasa: float, anios: float = 10.0) -> float:
    n, c, y = int(anios * 2), cupon / 2, tasa / 2
    if y == 0:
        return 1 + c * n
    return c / y * (1 - (1 + y) ** -n) + (1 + y) ** -n


def retornos(rows: list[dict]) -> list[dict]:
    out = []
    for a, b in zip(rows, rows[1:]):
        acc_ing = a["dividendo"] / a["precio"] / 12
        acc = b["precio"] / a["precio"] - 1 + acc_ing
        bono_ing = a["tasa"] / 12
        bono = _precio_bono(a["tasa"], b["tasa"], 10 - 1 / 12) - 1 + bono_ing
        out.append({"mes": b["mes"], "acciones": acc, "acciones_ingreso": acc_ing, "bonos": bono, "bonos_ingreso": bono_ing})
    return out


def resumen(rets: list[dict], peso_acciones: float, desde: str) -> dict:
    rs = [r for r in rets if r["mes"] >= desde]
    if not rs:
        return {}
    eq = peak = 1.0
    dd, ingreso = 0.0, 0.0
    anual: dict = {}
    for r in rs:
        x = peso_acciones * r["acciones"] + (1 - peso_acciones) * r["bonos"]
        ingreso += peso_acciones * r["acciones_ingreso"] + (1 - peso_acciones) * r["bonos_ingreso"]
        eq *= 1 + x
        peak = max(peak, eq)
        dd = min(dd, eq / peak - 1)
        anual[r["mes"][:4]] = anual.get(r["mes"][:4], 1.0) * (1 + x)
    anios = len(rs) / 12
    ult = rs[-1]
    return {"anual_pct": round(100 * (eq ** (1 / anios) - 1), 2), "max_caida_pct": round(100 * dd, 1),
            "peor_anio_pct": round(100 * (min(anual.values()) - 1), 1),
            "anios_positivos": sum(1 for v in anual.values() if v > 1), "anios": len(anual),
            "ingreso_anual_pct": round(100 * ingreso / anios, 2),
            "ingreso_hoy_pct": round(100 * 12 * (peso_acciones * ult["acciones_ingreso"] + (1 - peso_acciones) * ult["bonos_ingreso"]), 2),
            "desde": rs[0]["mes"]}
