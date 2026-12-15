"""Prueba qué símbolos de CNBC entregan velas de 15 min y 1 h (para agregar activos a la mesa)."""
import sys
sys.path.insert(0, ".")
from valtaris import data
for s in sys.argv[1:]:
    try:
        a = data._cnbc(s, "15m", 100)
        b = data._cnbc(s, "1h", 100)
        print(f"{s}: OK 15m={len(a)} último={a[-1].c} 1h={len(b)}")
    except Exception as e:
        print(f"{s}: ERROR {e}")
