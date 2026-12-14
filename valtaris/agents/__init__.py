"""Registro de agentes. Para sumar uno: crea el archivo, importa la clase aquí y añádela a REGISTRY."""
from .base import Agent, Market, Opinion
from .bollinger import Bollinger
from .tendencia import Tendencia
from .momentum import Momentum
from .volatilidad import Volatilidad
from .fundamental import Fundamental
from .sentimiento import Sentimiento

REGISTRY: dict[str, type[Agent]] = {a.key: a for a in (Bollinger, Tendencia, Momentum, Volatilidad, Fundamental, Sentimiento)}


def build(keys: list[str], params: dict | None = None) -> list[Agent]:
    params = params or {}
    unknown = [k for k in keys if k not in REGISTRY]
    if unknown:
        raise ValueError(f"Agentes desconocidos en config.toml: {unknown}. Disponibles: {list(REGISTRY)}")
    return [REGISTRY[k](params.get(k)) for k in keys]
