"""Pruebas de las mesas por tipo de activo (valtaris/mesas.py)."""
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from valtaris import jefe, mesas  # noqa: E402

CFG = {
    "activos": [{"id": "ORO", "nombre": "Oro"}, {"id": "PLATA", "nombre": "Plata"}, {"id": "NASDAQ", "nombre": "Nasdaq", "reversion": False}],
    "canasta": [{"id": "COBRE", "nombre": "Cobre"}],
    "mesas": [
        {"id": "metales", "nombre": "Mesa de metales", "jefe": "Valeria", "activos": ["ORO", "PLATA"], "candidatos": ["COBRE"],
         "especialistas": {"ORO": "Martín", "PLATA": "Camila", "COBRE": "Diego"}},
        {"id": "indices", "nombre": "Mesa de índices", "jefe": "Isabel", "activos": ["NASDAQ"], "especialistas": {"NASDAQ": "Antonia"}},
    ],
}
HORIZ = {"activos": {
    "ORO": {"estrategias": {"donchian": {"adoptada": True}, "rsi2": {"adoptada": False}}},
    "PLATA": {"estrategias": {"donchian": {"adoptada": False}}},
    "COBRE": {"estrategias": {"faber": {"adoptada": True}}},
}}


def res(aid, decision="NO OPERAR", estr=None):
    return {"id": aid, "consenso": {"decision": decision, "why": "x"}, "estrategias": estr or []}


class Mesas(unittest.TestCase):
    def test_config_real_es_valida(self):
        cfg = tomllib.loads((ROOT / "config.toml").read_text())
        self.assertEqual(mesas.validar(cfg), [])
        self.assertGreaterEqual(len(cfg["mesas"]), 5)

    def test_validar_detecta_activo_sin_mesa_y_repetido(self):
        cfg = {**CFG, "activos": CFG["activos"] + [{"id": "BTC"}],
               "mesas": CFG["mesas"] + [{"id": "x", "nombre": "X", "jefe": "J", "activos": ["ORO"], "especialistas": {"ORO": "Y"}}]}
        errs = " ".join(mesas.validar(cfg))
        self.assertIn("BTC no está asignado", errs)
        self.assertIn("ORO está en dos mesas", errs)

    def test_solo_opera_con_estrategias_aprobadas_en_su_activo(self):
        r = mesas.resumen(CFG, [res("ORO"), res("PLATA"), res("NASDAQ")], HORIZ, {}, {}, None)
        met = {a["id"]: a for a in r[0]["activos"]}
        self.assertEqual(met["ORO"]["estado"], "operativo")
        self.assertEqual([x["estrategia"] for x in met["ORO"]["aprobadas"]], ["donchian"])
        self.assertEqual(met["PLATA"]["estado"], "observacion")
        self.assertEqual(met["ORO"]["especialista"], "Martín")

    def test_reversion_solo_si_paso_5_anios_y_no_esta_apagada_por_config(self):
        ev = {"activos": {"PLATA": {"validada_larga": True}, "NASDAQ": {"validada_larga": True}}}
        r = mesas.resumen(CFG, [], HORIZ, {}, ev, None)
        self.assertEqual(r[0]["activos"][1]["estado"], "operativo")       # PLATA pasó 5 años
        self.assertEqual(r[1]["activos"][0]["estado"], "observacion")     # NASDAQ: reversion = false

    def test_revision_apagada_deja_en_observacion(self):
        r = mesas.resumen(CFG, [], HORIZ, {}, {}, {"apagadas": ["ORO:donchian"]})
        self.assertEqual(r[0]["activos"][0]["estado"], "observacion")

    def test_candidato_aprobado_se_propone(self):
        r = mesas.resumen(CFG, [], HORIZ, {}, {}, None)
        self.assertEqual(r[0]["candidatos"][0]["estado"], "aprobado")
        self.assertIn("Propone sumar: Cobre", r[0]["texto"])

    def test_jefe_general_consolida_senales_de_las_mesas(self):
        e = [{"estrategia": "donchian", "decision": "COMPRAR", "why": "ruptura"}]
        r = mesas.resumen(CFG, [res("ORO", estr=e), res("PLATA"), res("NASDAQ")], HORIZ, {}, {}, None)
        self.assertEqual(mesas.firma(r, "ORO"), "Mesa de metales · Martín (jefe de mesa: Valeria)")
        activos = [{"id": "ORO", "nombre": "Oro", "activo_xtb": "GOLD", "precio_fuente": 1.0, "consenso": {"decision": "NO OPERAR"},
                    "agentes": []}]
        j = jefe.resumen(activos, {"macro": {}}, r)
        self.assertEqual(len(j["mesas"]), 2)
        self.assertTrue(any(x["tipo"] == "COMPRAR" and "Martín" in x["texto"] for x in j["acciones"]))
        self.assertIn("1 operación", j["titular"])


if __name__ == "__main__":
    unittest.main()


class WalkForwardLab(unittest.TestCase):
    def test_estrategias_1h_sin_walk_forward_quedan_en_observacion(self):
        from valtaris import estrategias
        viejo = {"adoptada": True, "pruebas": {"total": True, "fuera_de_muestra": True, "anios": True, "robustez": True}}
        self.assertFalse(estrategias.operable(viejo))
        self.assertTrue(estrategias.operable({**viejo, "pruebas": {**viejo["pruebas"], "walk_forward": True}}))
        r = mesas.resumen(CFG, [], {"activos": {}}, {"ORO": {"tendencia": viejo}}, {}, None)
        self.assertEqual(r[0]["activos"][0]["estado"], "observacion")

    def test_evaluar_incluye_walk_forward_por_etapas(self):
        import evaluar
        from valtaris import estrategias
        k = evaluar.demo_candles(96 * 365 * 5, 3)
        r = estrategias.evaluar(k, "ruptura", 0.03)
        self.assertIn("walk_forward", r["pruebas"])
        self.assertGreater(len(r["ventanas"]), 3)
        self.assertEqual(r["walk_forward"]["operaciones"], sum(v["operaciones"] for v in r["ventanas"]))
        self.assertEqual(r["parametros_vivo"], r["ventanas"][-1]["parametros"])
