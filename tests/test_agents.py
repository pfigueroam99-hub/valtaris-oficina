import json
import math
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run  # noqa: E402
from valtaris import indicators as ta, notify, store  # noqa: E402

ASSET = {"id": "ETH", "nombre": "Ethereum", "activo_xtb": "ETHEREUM", "unidades_por_lote": 1, "lote_min": 0.01,
         "temporalidad": "15m", "contexto": "1h", "agentes": ["bollinger", "tendencia", "momentum", "volatilidad"]}
ACCOUNT = {"capital_usd": 500, "capital": 500, "moneda": "USD", "riesgo_pct": 0.5, "tope_pct": 20, "perdida_diaria_max_pct": 3, "posiciones_max": 1}


class Indicadores(unittest.TestCase):
    def test_sma_stdev(self):
        self.assertEqual(ta.sma([1, 2, 3, 4], 2)[1:], [1.5, 2.5, 3.5])
        self.assertAlmostEqual(ta.stdev([2, 4, 4, 4, 5, 5, 7, 9], 8)[-1], 2.0)

    def test_rsi_extremos(self):
        self.assertEqual(ta.rsi(list(range(1, 40)))[-1], 100.0)


class Agentes(unittest.TestCase):
    def setUp(self):
        self.res = run.analyze_asset(ASSET, ACCOUNT, int(time.time() * 1000), demo=True)

    def test_senal_de_compra_con_stop_y_tamano(self):
        c = self.res["consenso"]
        self.assertEqual(c["decision"], "COMPRAR")
        self.assertLess(c["sl"], c["entry"])
        self.assertGreater(c["tp"], c["entry"])
        s = c["size"]
        self.assertLessEqual(s["riesgo_usd"], 500 * 0.005 + 1e-9)        # nunca más de 0,5%
        self.assertLessEqual(s["nocional_usd"], 500 * 0.20 + 1e-9)       # nunca más del 20%

    def test_veto_bloquea(self):
        acc = {**ACCOUNT, "capital_usd": 10}  # tan poco capital que no llega al lote mínimo
        res = run.analyze_asset(ASSET, acc, int(time.time() * 1000), demo=True)
        self.assertEqual(res["consenso"]["decision"], "NO OPERAR")

    def test_datos_viejos_vetan(self):
        from valtaris.agents import Market
        from valtaris.agents.volatilidad import Volatilidad
        now = int(time.time() * 1000)
        k = run.demo_candles("15m", 300, now, False)
        m = Market(asset=ASSET, candles={"15m": k}, tf="15m", ctx_tf="15m", now_ms=now + 3 * 3600 * 1000)
        self.assertEqual(Volatilidad().analyze(m).rec, "VETO")

    def test_json_sin_nan_y_mensaje(self):
        json.dumps(store.clean(self.res), allow_nan=False)
        msg = notify.message(ASSET, self.res, "https://ejemplo.github.io/valtaris/")
        self.assertIn("Stop", msg)
        self.assertIn("ETHEREUM", msg)


if __name__ == "__main__":
    unittest.main()


class Validacion(unittest.TestCase):
    def test_no_validada_no_opera(self):
        res = run.analyze_asset(ASSET, ACCOUNT, int(time.time() * 1000), demo=True,
                                validation={"validada": False, "veredicto": "No validada."})
        self.assertEqual(res["consenso"]["decision"], "NO OPERAR")
        self.assertEqual(res["consenso"]["observacion"], "COMPRAR")

    def test_resample_15m(self):
        from valtaris.data import Candle, resample
        k = [Candle(i * 300_000, 1 + i, 2 + i, 0.5 + i, 1.5 + i, i * 300_000 + 299_999) for i in range(6)]
        r = resample(k, 15)
        self.assertEqual(len(r), 2)
        self.assertEqual((r[0].o, r[0].h, r[0].l, r[0].c), (1, 4, 0.5, 3.5))

    def test_backtest_corre(self):
        from valtaris import backtest
        k = run.demo_candles("15m", 3000, int(time.time() * 1000), False)
        r = backtest.run(k, 0.1)
        self.assertIn("validada", r)


class Pesos(unittest.TestCase):
    def test_usdclp_en_pesos(self):
        from valtaris.risk import size
        s = size(1000.0, 990.0, {"capital_usd": 10000, "riesgo_pct": 0.5, "tope_pct": 2000}, {"moneda_precio": "CLP", "unidades_por_lote": 100000})
        # 0,5% de 10.000 USD = 50 USD de riesgo; 10 pesos de stop sobre 1000 = 1% -> 5.000 USD de nocional
        self.assertAlmostEqual(s["riesgo_usd"], 50, delta=5)
        self.assertAlmostEqual(s["nocional_usd"], 5000, delta=500)
