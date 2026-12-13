"""Guarda resultados en docs/data (los lee el panel) y el historial de señales."""
from __future__ import annotations

import json
from pathlib import Path

MAX_HISTORY = 2000


def read(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False, default=str))
    tmp.replace(path)


def clean(o):
    """JSON no admite NaN: los cambia por None."""
    if isinstance(o, float):
        return None if o != o else round(o, 6)
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o
