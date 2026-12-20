"""Interfaz común de los agentes.

Un agente recibe el mercado (velas ya cerradas) y devuelve una Opinion.
Tipos de agente:
  - "principal": estrategia validada con backtest. Es la única que puede abrir operaciones.
  - "contexto": da una opinión de dirección que sube o baja la confianza.
  - "filtro":    no da dirección; puede vetar ("VETO") o pedir precaución.
Todo es determinista: mismas velas, misma respuesta. No hay IA decidiendo.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from ..data import Candle

# Recomendaciones posibles
COMPRAR, VENDER, NADA = "COMPRAR", "VENDER", "NADA"
MANTENER, CERRAR = "MANTENER", "CERRAR"
OK, PRECAUCION, VETO = "OK", "PRECAUCION", "VETO"


@dataclass
class Market:
    asset: dict
    candles: dict[str, list[Candle]]   # {"15m": [...], "1h": [...]}
    tf: str                            # temporalidad principal
    ctx_tf: str                        # temporalidad de contexto
    now_ms: int
    macro: dict = field(default_factory=dict)   # cotizaciones generales (DXY, tasas, VIX, bolsas)
    news: list = field(default_factory=list)    # titulares recientes del activo
    sentiment: dict = field(default_factory=dict)  # informe COT del activo (ver valtaris/cot.py)

    @property
    def main(self) -> list[Candle]:
        return self.candles[self.tf]

    @property
    def price(self) -> float:
        return self.main[-1].c


@dataclass
class Opinion:
    agent: str
    name: str
    role: str
    kind: str
    rec: str
    why: str
    entry: float | None = None
    sl: float | None = None
    tp: float | None = None
    direction: int = 0          # 1 alcista, -1 bajista, 0 neutral (sesgo, aunque rec sea NADA)
    signal: bool = False        # True solo si hay entrada nueva en la última vela cerrada
    metrics: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)  # datos para el gráfico, no se muestran

    def to_dict(self) -> dict:
        return asdict(self)


def n(x: float) -> str:
    """Número con formato español: 2.949,24"""
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Agent:
    key = "base"
    name = "Agente"
    role = ""
    kind = "contexto"

    def __init__(self, params: dict | None = None):
        self.params = {**getattr(self, "defaults", {}), **(params or {})}

    def analyze(self, m: Market) -> Opinion:  # pragma: no cover - se implementa en cada agente
        raise NotImplementedError

    def opinion(self, rec: str, why: str, **kw) -> Opinion:
        return Opinion(agent=self.key, name=self.name, role=self.role, kind=self.kind, rec=rec, why=why, **kw)


def tesis(sesgo: str, lectura: list[str], niveles: list[tuple[str, float | None]] | None = None,
          escenarios: list[str] | None = None, invalidacion: str | None = None) -> dict:
    """Nota de mesa estándar de cada analista: sesgo, qué ve, niveles clave, escenarios y qué lo invalida.
    Va en Opinion.extra["tesis"] y la muestra el panel. No cambia ninguna decisión."""
    return {"sesgo": sesgo, "lectura": [x for x in lectura if x],
            "niveles": [{"nombre": a, "precio": b} for a, b in (niveles or []) if b is not None and b == b],
            "escenarios": [x for x in (escenarios or []) if x], "invalidacion": invalidacion}
