import random
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import evaluar  # noqa: E402
from valtaris import backtest, cot, evaluacion as ev, historia, modelo, registro  # noqa: E402
from valtaris.agents.base import Market  # noqa: E402
from valtaris.agents.sentimiento import Sentimiento  # noqa: E402
from valtaris.data import Candle  # noqa: E402


class Evaluacion(unittest.TestCase):
    def test_simulacion_igual_al_backtest(self):
        k = evaluar.demo_candles(15000, 3)
        a = backtest.run(k, 0.05)
        t = ev.simulate(ev.Series(k), 0.05)
        self.assertEqual(a["operaciones"], len(t))
        self.assertAlmostEqual(a["resultado_r"], sum(x["r"] for x in t), places=9)

    def test_evaluacion_completa(self):
        k = evaluar.demo_candles(96 * 365 * 2, 5)
        r = ev.evaluate_asset(k, 0.05)
        self.assertGreater(len(r["walk_forward"]["ventanas"]), 3)
        self.assertIn("veredicto", r["modelo"])
        self.assertEqual(r["total"]["operaciones"], sum(y["operaciones"] for y in r["por_anio"]))
        # El walk-forward nunca usa operaciones del período de prueba para elegir parámetros.
        w = r["walk_forward"]["ventanas"][0]
        self.assertLess(r["desde"], w["desde"])


class ValidacionLarga(unittest.TestCase):
    def test_bloquea_si_pierde_en_anios(self):
        import run
        bt = {"validada": True, "veredicto": "Validada"}
        ev_ = {"activos": {"ORO": {"validada_larga": False, "anios": 5, "total": {"operaciones": 954, "profit_factor": 0.7, "resultado_r": -207}},
                           "WTI": {"error": "sin datos"}, "BTC": {"validada_larga": True, "total": {}}}}
        self.assertFalse(run.apply_long(bt, ev_, "ORO")["validada"])
        self.assertIn("954", run.apply_long(bt, ev_, "ORO")["veredicto"])
        self.assertFalse(run.apply_long(bt, ev_, "WTI")["validada"])    # sin resultado largo: solo observación
        self.assertTrue(run.apply_long(bt, ev_, "BTC")["validada"])
        self.assertFalse(run.apply_long(bt, {}, "ORO")["validada"])
        self.assertFalse(run.apply_long(None, {}, "ORO")["validada"])


class Modelo(unittest.TestCase):
    def test_ridge_aprende_una_relacion_simple(self):
        rnd = random.Random(1)
        X = [[rnd.gauss(0, 1), rnd.gauss(0, 1)] for _ in range(400)]
        y = [2 * a - b + rnd.gauss(0, 0.1) for a, b in X]
        m = modelo.Ridge().fit(X, y)
        self.assertAlmostEqual(m.predict([1.0, 0.0]) - m.predict([0.0, 0.0]), 2.0, delta=0.15)


class Historia(unittest.TestCase):
    def test_histdata_por_anio_y_cache(self):
        import io, tempfile, zipfile
        from unittest import mock

        def zipped(form):
            y = int(form["date"])
            rows = [f"{y}0105 {h:02d}0000;100;101;99;100.5;0" for h in range(24)]
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                z.writestr("DAT_ASCII_M1.csv", "\n".join(rows))
            return b.getvalue()
        page = b'<input type="hidden" name="tk" id="tk" value="abc" />'
        with mock.patch.object(historia, "_get", return_value=page), \
             mock.patch.object(historia, "_post", side_effect=lambda u, f, r: zipped(f)) as post:
            tmp = Path(tempfile.mkdtemp())
            k = historia.histdata_file("XAUUSD", 2024)
            self.assertEqual(k[0].t, 1704412800000 + 5 * 3_600_000)   # 2024-01-05 00:00 EST = 05:00 UTC
            historia.load({"id": "T", "histdata": "XAUUSD"}, 3, tmp)
            self.assertGreaterEqual(post.call_count, 3)

    def test_escala_dukascopy(self):
        self.assertEqual(historia.scale_for(2650123, 2700), 1000)
        self.assertEqual(historia.scale_for(108450, 1.09), 100000)
        self.assertEqual(historia.scale_for(9502100, 950), 10000)


def candles_from(closes, start=0):
    return [Candle(start + i * 900_000, c, c + 0.2, c - 0.2, c, start + (i + 1) * 900_000 - 1) for i, c in enumerate(closes)]


class Registro(unittest.TestCase):
    def test_sigue_la_senal_hasta_la_media(self):
        closes = [100.0] * 30 + [97.0, 98.0, 100.5]
        k = candles_from(closes)
        res = {"id": "ORO", "vela_cerrada_ms": k[30].ct + 1, "consenso": {"decision": "COMPRAR", "confianza": "alta"}}
        sig = []
        self.assertTrue(registro.record(sig, res, {"signal": True, "rec": "COMPRAR", "entry": 97.0, "sl": 95.0, "tp": 99.8}, 0.0))
        self.assertFalse(registro.record(sig, res, {"signal": True, "rec": "COMPRAR", "entry": 97.0, "sl": 95.0}, 0.0))
        registro.update(sig, "ORO", k)
        s = sig[0]
        self.assertEqual(s["estado"], "cerrada")
        self.assertEqual(s["motivo_salida"], "vuelta a la media")
        self.assertAlmostEqual(s["r"], 1.75)
        st = registro.stats(sig, 0.5)
        self.assertEqual(st["validadas"]["operaciones"], 1)
        self.assertAlmostEqual(st["validadas"]["cuenta_pct"], 0.875)

    def test_stop(self):
        k = candles_from([100.0] * 25 + [97.0, 94.0])
        sig = []
        registro.record(sig, {"id": "X", "vela_cerrada_ms": k[25].ct + 1, "consenso": {"decision": "NO OPERAR"}},
                        {"signal": True, "rec": "COMPRAR", "entry": 97.0, "sl": 95.0}, 0.0)
        registro.update(sig, "X", k)
        self.assertEqual(sig[0]["motivo_salida"], "stop")
        self.assertAlmostEqual(sig[0]["r"], -1.0)
        self.assertFalse(sig[0]["validada"])


class Sentimiento_(unittest.TestCase):
    def test_cot_y_agente(self):
        rows = [{"report_date_as_yyyy_mm_dd": f"2025-01-{i + 1:02d}T00:00:00", "open_interest_all": "1000",
                 "noncomm_positions_long_all": str(100 + i * 10), "noncomm_positions_short_all": "100"} for i in range(20)]
        s = cot.summarize(rows)
        self.assertAlmostEqual(s["indice_cot"], 100.0)
        m = Market(asset={"id": "ORO"}, candles={}, tf="15m", ctx_tf="1h", now_ms=int(time.time() * 1000), sentiment=s)
        o = Sentimiento().analyze(m)
        self.assertEqual(o.direction, -1)
        self.assertEqual(Sentimiento().analyze(Market(asset={}, candles={}, tf="15m", ctx_tf="1h", now_ms=0)).rec, "NADA")


if __name__ == "__main__":
    unittest.main()
