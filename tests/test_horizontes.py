import random
import unittest
from datetime import datetime, timezone

from valtaris import horizontes as H
from valtaris.data import Candle


def camino(n, step, seed, sd, sub=8, t0=1_500_000_000_000):
    """Paseo al azar con máximos y mínimos reales dentro de cada vela."""
    r = random.Random(seed)
    t0 -= t0 % step
    px, out = 1000.0, []
    for i in range(n):
        o = h = lo = px
        for _ in range(sub):
            px += r.gauss(0, sd / sub ** 0.5)
            h, lo = max(h, px), min(lo, px)
        out.append(Candle(t0 + i * step, o, h, lo, px, t0 + (i + 1) * step - 1))
    return out


class TestHorizontes(unittest.TestCase):
    def setUp(self):
        self.d1 = camino(3000, H.DAY_MS, 1, 12)
        self.m15 = camino(96 * 200, 900_000, 2, 1.5)

    def test_sin_mirar_el_futuro(self):
        # Agregar velas al final no puede cambiar las operaciones que ya habían cerrado.
        for kind in ("donchian", "rsi2", "tsmom", "faber"):
            a, _ = H.simulate(self.d1[:2000], kind, 0.03, "metal")
            b, _ = H.simulate(self.d1, kind, 0.03, "metal")
            self.assertEqual([x["t_in"] for x in a], [x["t_in"] for x in b[:len(a)]], kind)
        for kind in ("orb", "momdia"):
            a, _ = H.simulate(self.m15[:96 * 120], kind, 0.02, "indice")
            b, _ = H.simulate(self.m15, kind, 0.02, "indice")
            n = len([x for x in a if x["t_out"] < self.m15[96 * 120 - 96].t])
            self.assertEqual([x["r"] for x in a[:n]], [x["r"] for x in b[:n]], kind)

    def test_intradia_cierra_en_la_sesion_y_sin_swap(self):
        tr, _ = H.simulate(self.m15, "orb", 0.02, "indice")
        self.assertTrue(tr)
        for x in tr:
            self.assertEqual(x["noches"], 0)
            self.assertLessEqual(x["t_out"] - x["t_in"], 7 * 3_600_000)
            # una operación por día como máximo
        dias = [datetime.fromtimestamp(x["t_in"] / 1000, timezone.utc).date() for x in tr]
        self.assertEqual(len(dias), len(set(dias)))

    def test_stop_limita_la_perdida(self):
        for kind in ("donchian", "tsmom", "orb"):
            data = self.m15 if kind == "orb" else self.d1
            tr, _ = H.simulate(data, kind, 0.0, "usdclp")
            peor = min(x["r"] for x in tr)
            self.assertGreater(peor, -2.0, kind)   # solo un hueco grande puede pasar de 1 R

    def test_swap_cuesta(self):
        con = H.stats(H.simulate(self.d1, "faber", 0.03, "cripto")[0])["resultado_r"]
        sin = H.stats(H.simulate(self.d1, "faber", 0.03, "cripto", sin_swap=True)[0])["resultado_r"]
        self.assertLess(con, sin)

    def test_evaluar_y_adoptadas(self):
        res = H.evaluar(self.d1, "donchian", 0.03, "metal")
        self.assertIn("veredicto", res)
        self.assertIn("parametros_vivo", res)
        horiz = {"activos": {"ORO": {"estrategias": {"donchian": {**res, "adoptada": True}, "rsi2": {"adoptada": False}}}}}
        self.assertEqual([k for k, _ in H.adoptadas(horiz, "ORO")], ["donchian"])
        self.assertEqual(H.adoptadas(horiz, "PLATA"), [])

    def test_en_vivo_ve_la_entrada(self):
        tr, pos = H.simulate(self.d1, "donchian", 0.03, "metal")
        # Corta la serie justo en la vela de la última entrada: en vivo debe decir "entrada".
        t_in = (pos or tr[-1])["t_in"]
        i = next(j for j, k in enumerate(self.d1) if k.t + H.DAY_MS == t_in)
        ev = H.en_vivo(self.d1[:i + 1], "donchian", 0.03, "metal")
        self.assertEqual(ev["evento"], "entrada")


if __name__ == "__main__":
    unittest.main()


class TestRenta(unittest.TestCase):
    def test_bono_y_resumen(self):
        from valtaris import renta
        self.assertAlmostEqual(renta._precio_bono(0.04, 0.04), 1.0, places=9)
        self.assertLess(renta._precio_bono(0.04, 0.05), 1.0)      # suben las tasas: el bono vale menos
        txt = "Date,SP500,Dividend,Earnings,Consumer Price Index,Long Interest Rate\n" + "\n".join(
            f"20{y:02d}-{m:02d}-01,{100 * 1.005 ** (y * 12 + m)},2,,,4.0" for y in range(0, 3) for m in range(1, 13))
        r = renta.resumen(renta.retornos(renta.cargar(txt)), 0.5, "2000-01")
        self.assertGreater(r["anual_pct"], 0)
        self.assertGreater(r["ingreso_anual_pct"], 0)
