"""Lectura de mesa de los analistas: giros, estructura, niveles, divergencias y que la decisión no cambie."""
import math
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run  # noqa: E402
from valtaris import ibkr, estructura as es  # noqa: E402
from valtaris.data import Candle  # noqa: E402
from valtaris.agents import Market, build  # noqa: E402

H = 3_600_000


def zigzag(up: bool, n: int = 300, base: float = 100.0) -> list[Candle]:
    """Serie en escalera: ondas de 10 velas que avanzan (o retroceden) 1 punto por onda."""
    out = []
    for i in range(n):
        wave = math.sin(i / 10 * 2 * math.pi) * 2
        drift = (i / 10) * (1 if up else -1)
        c = base + wave + drift
        out.append(Candle(i * H, c, c + 0.3, c - 0.3, c, (i + 1) * H - 1))
    return out


class Estructura(unittest.TestCase):
    def test_giros_y_estructura(self):
        for up, d in ((True, 1), (False, -1)):
            k = zigzag(up)
            st = es.structure(es.swings([x.h for x in k], [x.l for x in k]), k[-1].c)
            self.assertEqual(st["dir"], d)

    def test_niveles_rodean_al_precio(self):
        k = zigzag(True)
        zones = es.levels(k, 1.0)
        res, sup = es.nearest(zones, k[-1].c, 1.0)
        self.assertTrue(res is None or res["precio"] > k[-1].c)
        self.assertTrue(sup is not None and sup["precio"] < k[-1].c)

    def test_divergencia_bajista(self):
        h = [1, 2, 3, 10, 3, 2, 1, 2, 3, 11, 3, 2, 1]
        l = [x - 0.5 for x in h]
        osc = [50, 55, 60, 80, 60, 55, 50, 55, 60, 70, 60, 55, 50]
        dv = es.divergence(h, l, osc)
        self.assertEqual(dv["tipo"], "bajista")

    def test_rango_diario(self):
        k = zigzag(True, 24 * 12)
        r = es.adr(k)
        self.assertGreater(r["adr"], 0)


class NotaDeMesa(unittest.TestCase):
    def test_todos_los_analistas_traen_tesis_y_la_decision_es_la_de_siempre(self):
        asset = {"id": "ORO", "perfil": "oro", "temporalidad": "15m", "contexto": "1h",
                 "agentes": ["bollinger", "tendencia", "momentum", "volatilidad", "fundamental"]}
        acc = {"riesgo_pct": 0.5, "perdida_diaria_max_pct": 3, "posiciones_max": 2}
        broker = {"contratos": {"ORO": ibkr.Contrato("ORO", "CMDTY", "XAUUSD", "SMART")}, "reglas": ibkr.Reglas(tope_pct=300),
                  "capital": 10500, "precios": {}}
        res = run.analyze_asset(asset, acc, int(time.time() * 1000), demo=True, broker=broker)
        for o in res["agentes"]:
            if o["agent"] != "riesgo":
                t = o["extra"]["tesis"]
                self.assertTrue(t["sesgo"])
                self.assertTrue(t["lectura"] or o["agent"] == "fundamental")
        # La lectura de mesa no toca la decisión: la señal demo sigue siendo la compra de Bollinger.
        self.assertEqual(res["consenso"]["decision"], "COMPRAR")
        self.assertLessEqual(res["consenso"]["size"]["riesgo_usd"], 10500 * 0.005 + 1e-9)

    def test_tendencia_lee_estructura_en_serie_alcista(self):
        k1 = zigzag(True, 400)
        k15 = zigzag(True, 500, base=k1[-1].c - 50)
        m = Market(asset={"id": "X"}, candles={"15m": k15, "1h": k1}, tf="15m", ctx_tf="1h", now_ms=k15[-1].ct + 1)
        o = build(["tendencia"])[0].analyze(m)
        self.assertIn("alcista", o.extra["tesis"]["lectura"][0])


if __name__ == "__main__":
    unittest.main()
