"""Pruebas de la mesa profesional: calendario, comité de riesgo, estrategias nuevas, sesiones y reportes."""
import math
import random
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valtaris import calendario, comite, estrategias, reporte, sesiones  # noqa: E402
from valtaris.data import Candle  # noqa: E402

CL = ZoneInfo("America/Santiago")


def velas(n, paso_ms, drift=0.0, seed=1, base=100.0, t0=1_700_000_000_000):
    rnd, p, out = random.Random(seed), base, []
    for i in range(n):
        o = p
        p = max(1.0, p * (1 + drift + rnd.gauss(0, 0.002)))
        out.append(Candle(t0 + i * paso_ms, o, max(o, p) * 1.0005, min(o, p) * 0.9995, p, t0 + (i + 1) * paso_ms - 1))
    return out


def res(activo, decision="COMPRAR", conf="alta"):
    return {"id": activo, "consenso": {"decision": decision, "why": "x", "confianza": conf, "entry": 1, "sl": 0.9,
                                        "direction": 1 if decision == "COMPRAR" else -1, "size": {"lotes": 0.1}}, "estrategias": []}


class Calendario(unittest.TestCase):
    def test_exigencia_por_activo(self):
        st = {"operaciones": 600, "profit_factor": 1.18, "resultado_r": 70.0}
        r = {"total": st, "fuera_de_muestra": {"operaciones": 200, "profit_factor": 1.37, "resultado_r": 37.0},
             "por_anio": [{"resultado_r": 1}] * 4 + [{"resultado_r": -1}] * 2, "anios_positivos": 4, "variantes_robustas": 27,
             "variantes": [{}] * 27, "walk_forward": {"operaciones": 460, "profit_factor": 1.14, "resultado_r": 39.0}}
        self.assertFalse(estrategias.reevaluar(r)["adoptada"])               # con 1,2 no pasa
        r11 = estrategias.reevaluar(r, 1.1)
        self.assertTrue(r11["adoptada"] and estrategias.operable(r11))
        self.assertIn("rebajada", r11["veredicto"])
        r["fuera_de_muestra"]["profit_factor"] = 1.05                       # fuera de muestra sigue exigiendo 1,1
        self.assertFalse(estrategias.reevaluar(r, 1.1)["adoptada"])

    def test_reglas_nfp_fomc_ipc(self):
        ev = calendario.reglas(date(2027, 1, 1), 40)
        nombres = [(e["nombre"], datetime.fromtimestamp(e["ms"] / 1000, timezone.utc).date().isoformat()) for e in ev]
        self.assertIn(("Empleo de EE. UU. (nóminas no agrícolas)", "2027-01-01"), nombres)   # 1-ene-2027 es viernes
        self.assertTrue(any(n.startswith("Decisión de tasas") and d == "2027-01-27" for n, d in nombres))
        self.assertTrue(any(n.startswith("IPC de Chile") and d == "2027-01-08" for n, d in nombres))
        self.assertTrue(any("crudo" in n for n, _ in nombres))

    def test_bloqueo_y_mezcla(self):
        t = 1_800_000_000_000
        ev = [{"nombre": "CPI", "pais": "USD", "ms": t, "impacto": "alto", "activos": ["ORO"], "clave": "a"}]
        self.assertIsNotNone(calendario.bloqueo(ev, "ORO", t - 20 * 60_000))
        self.assertIsNone(calendario.bloqueo(ev, "ORO", t - 40 * 60_000))
        self.assertIsNone(calendario.bloqueo(ev, "BRENT", t))
        ff = calendario.forexfactory([{"title": "Non-Farm Employment Change", "country": "USD", "date": "2027-01-01T08:30:00-05:00",
                                       "impact": "High"}, {"title": "Crude Oil Inventories", "country": "USD",
                                       "date": "2027-01-06T10:30:00-05:00", "impact": "Medium"},
                                      {"title": "Retail Sales", "country": "USD", "date": "2027-01-06T08:30:00-05:00", "impact": "Low"}])
        self.assertEqual(len(ff), 2)
        self.assertEqual(ff[1]["activos"], ["BRENT", "WTI"])
        todos = calendario._mezclar(ff, calendario.reglas(date(2027, 1, 1), 7))
        self.assertEqual(sum(1 for e in todos if "mpleo" in e["nombre"] or "Non-Farm" in e["nombre"]), 1)   # sin duplicar


class Comite(unittest.TestCase):
    NOW = int(datetime(2027, 1, 5, 12, tzinfo=CL).timestamp() * 1000)
    CUENTA = {"riesgo_pct": 0.5}

    def test_correlacion_bloquea_mismo_grupo(self):
        abiertas = [{"activo": "ORO", "lado": 1, "validada": True, "estado": "abierta"}]
        rs = [res("PLATA"), res("SP500")]
        out = comite.evaluar(rs, abiertas, [], {}, self.CUENTA, None, [], self.NOW)
        self.assertEqual(rs[0]["consenso"]["decision"], "NO OPERAR")
        self.assertIn("ORO", rs[0]["consenso"]["why"])
        self.assertEqual(rs[1]["consenso"]["decision"], "COMPRAR")
        self.assertEqual(len(out["posiciones"]), 2)
        self.assertAlmostEqual(out["riesgo_abierto_pct"], 1.0)

    def test_maximo_de_posiciones_y_orden_por_confianza(self):
        rs = [res("SP500", conf="baja"), res("ORO", conf="alta"), res("BTC", conf="media")]
        comite.evaluar(rs, [], [], {}, self.CUENTA, None, [], self.NOW)
        self.assertEqual([r["consenso"]["decision"] for r in rs], ["NO OPERAR", "COMPRAR", "COMPRAR"])

    def test_tope_diario_y_noticias(self):
        cerradas = [{"estado": "cerrada", "validada": True, "r": -3.0, "salida_ms": self.NOW - 3_600_000},
                    {"estado": "cerrada", "validada": True, "r": -3.2, "salida_ms": self.NOW - 1_800_000}]
        rs = [res("ORO")]
        comite.evaluar(rs, [], [], {}, self.CUENTA, None, cerradas, self.NOW)
        self.assertIn("tope", rs[0]["consenso"]["why"])
        ev = [{"nombre": "Fed", "pais": "USD", "ms": self.NOW + 600_000, "impacto": "alto", "activos": ["SP500"], "clave": "f"}]
        rs = [res("SP500")]
        comite.evaluar(rs, [], ev, {}, self.CUENTA, None, [], self.NOW)
        self.assertIn("Fed", rs[0]["consenso"]["why"])

    def test_correlacion_medida(self):
        a = velas(400, 3_600_000, seed=3)
        b = [Candle(k.t, k.o * 2, k.h * 2, k.l * 2, k.c * 2, k.ct) for k in a]   # misma serie: rho = 1
        c = velas(400, 3_600_000, seed=9)
        corr = comite.correlaciones({"A": a, "B": b, "C": c})
        self.assertAlmostEqual(corr["A|B"]["rho"], 1.0, places=6)
        self.assertLess(abs(corr["A|C"]["rho"]), 0.3)
        self.assertIn({"A", "B"}, comite.grupos({**comite.DEFAULTS, "grupos": []}, corr))


class Estrategias(unittest.TestCase):
    def test_ruptura_gana_en_tendencia_y_pierde_en_rango(self):
        sube = velas(3000, 3_600_000, drift=0.0006, seed=5)
        tr, _ = estrategias.simulate(sube, "ruptura", 0.02)
        self.assertGreater(sum(t["r"] for t in tr), 0)
        self.assertTrue(all(t["lado"] == 1 for t in tr))   # filtro de la media de 200: solo compras si sube
        for t in tr:
            self.assertGreater(t["t_out"], t["t_in"])

    def test_stop_nunca_pierde_mas_de_lo_previsto_sin_hueco(self):
        k = velas(3000, 3_600_000, seed=11)
        for kind in estrategias.ESTRATEGIAS:
            tr, _ = estrategias.simulate(k, kind, 0.0)
            self.assertTrue(all(t["r"] >= -1.5 for t in tr), kind)

    def test_en_vivo_y_registro(self):
        k = velas(1500, 3_600_000, drift=0.0006, seed=5)
        tr, pos = estrategias.simulate(k, "ruptura", 0.02)
        # Cortar la serie justo en la vela de una entrada: en vivo tiene que verla como "entrada".
        t_in = tr[-1]["t_in"]
        cut = [x for x in k if x.t + 3_600_000 <= t_in]
        ev = estrategias.en_vivo(cut, "ruptura", 0.02)
        self.assertEqual(ev["evento"], "entrada")
        log = []
        self.assertTrue(estrategias.registrar(log, "ORO", "ruptura", ev, True, 0.02))
        self.assertFalse(estrategias.registrar(log, "ORO", "ruptura", ev, True, 0.02))   # sin duplicar
        estrategias.seguir(log, "ORO", "ruptura", k, 0.02)
        self.assertEqual(log[0]["estado"], "cerrada")
        self.assertAlmostEqual(log[0]["r"], tr[-1]["r"], places=6)

    def test_evaluar_rechaza_ruido(self):
        k15 = velas(96 * 400, 900_000, seed=21)
        r = estrategias.evaluar(k15, "ruptura", 0.06)
        self.assertFalse(r["adoptada"])
        self.assertEqual(len(r["variantes"]), 27)


class Sesiones(unittest.TestCase):
    def test_cinco_sesiones(self):
        out = sesiones.analizar(velas(96 * 60, 900_000, seed=2), 0.03)
        self.assertEqual(len(out["sesiones"]), 5)
        self.assertTrue(out["texto"])
        self.assertEqual(sesiones.sesion_de(int(datetime(2027, 1, 5, 13, tzinfo=timezone.utc).timestamp() * 1000)), "solape")


class Reportes(unittest.TestCase):
    def ms(self, *a):
        return int(datetime(*a, tzinfo=CL).timestamp() * 1000)

    def test_horarios(self):
        self.assertEqual(reporte.toca({}, self.ms(2027, 1, 4, 8, 5)), ["diario"])          # lunes 8:05
        self.assertEqual(reporte.toca({"_reporte_diario": "2027-01-04"}, self.ms(2027, 1, 4, 9)), [])
        self.assertEqual(reporte.toca({}, self.ms(2027, 1, 4, 7, 50)), [])
        self.assertEqual(reporte.toca({}, self.ms(2027, 1, 9, 8, 30)), [])                 # sábado
        self.assertEqual(reporte.toca({"_reporte_diario": "2027-01-08"}, self.ms(2027, 1, 8, 18, 10)), ["semanal"])

    def test_textos(self):
        now = self.ms(2027, 1, 8, 18, 10)
        log = [{"activo": "ORO", "estado": "cerrada", "validada": True, "r": 1.2, "salida_ms": now - 3_600_000},
               {"activo": "SP500", "estado": "cerrada", "validada": True, "r": -1.0, "salida_ms": now - 7_200_000}]
        txt = reporte.semanal(log, [], 0.5, {"eventos": []}, {}, "https://x.github.io/v/", now)
        self.assertIn("2 cerradas", txt)
        self.assertIn("+0,1%", txt)
        self.assertIn("mesa.html", txt)
        d = reporte.diario({"jefe": {"contexto": "ctx", "acciones": []}, "activos": []}, {"texto": "cartera"}, {"eventos": []},
                           {}, {}, {}, None, now)
        self.assertIn("plan del viernes", d)


if __name__ == "__main__":
    unittest.main()
