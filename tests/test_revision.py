"""Pruebas de la revisión semanal del jefe: compara backtest con la demo y apaga lo que no rinde."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run  # noqa: E402
from valtaris import revision  # noqa: E402

NOW = 1_797_000_000_000
BT = {"ORO": {"media_r": 0.33, "operaciones": 50, "aciertos_pct": 48, "profit_factor": 1.57, "validada": True},
      "PLATA": {"media_r": 0.25, "operaciones": 30, "aciertos_pct": 45, "profit_factor": 1.4, "validada": True}}


def sig(activo, r, i, validada=True, estrategia=None):
    s = {"id": f"{activo}{i}", "activo": activo, "estado": "cerrada", "r": r, "validada": validada,
         "salida_ms": NOW - i * 3_600_000, "fecha_ms": NOW - i * 3_600_000 - 1}
    if estrategia:
        s["estrategia"] = estrategia
    return s


class Revision(unittest.TestCase):
    def rev(self, senales, anterior=None, estr=None, lab=None):
        return revision.revisar(senales, estr or [], BT, lab or {}, ["ORO", "PLATA"], anterior, 0.5, NOW)

    def fila(self, r, clave):
        return next(f for f in r["filas"] if f["clave"] == clave)

    def test_falta_muestra(self):
        r = self.rev([sig("ORO", -1, i) for i in range(5)])
        self.assertEqual(self.fila(r, "ORO:reversion")["veredicto"], "falta muestra")
        self.assertEqual(r["apagadas"], [])

    def test_apaga_la_que_pierde(self):
        r = self.rev([sig("ORO", -1 if i % 3 else 0.5, i) for i in range(12)] + [sig("PLATA", 0.8 if i % 2 else -0.5, i) for i in range(12)])
        self.assertEqual(self.fila(r, "ORO:reversion")["veredicto"], "apagar")
        self.assertEqual(self.fila(r, "PLATA:reversion")["veredicto"], "mantener")
        self.assertEqual(r["apagadas"], ["ORO:reversion"])
        self.assertEqual(r["nuevas_apagadas"], ["ORO:reversion"])
        txt = revision.texto(r, "https://x/")
        self.assertIn("Apago desde ahora", txt)
        self.assertIn("ORO (reversión)", txt)

    def test_reactiva_si_se_recupera_y_sigue_apagada_si_no(self):
        antes = {"apagadas": ["ORO:reversion"]}
        mala = self.rev([sig("ORO", -1 if i % 2 else 1.0, i) for i in range(12)], antes)   # PF 1,0: no alcanza 1,1
        self.assertEqual(self.fila(mala, "ORO:reversion")["veredicto"], "apagar")
        buena = self.rev([sig("ORO", 1.0 if i % 3 else -0.5, i) for i in range(12)], antes)
        self.assertEqual(self.fila(buena, "ORO:reversion")["veredicto"], "mantener")
        self.assertEqual(buena["reactivadas"], ["ORO:reversion"])

    def test_estrategias_adoptadas_y_desviacion(self):
        lab = {"activos": {"ORO": {"ruptura": {"adoptada": True, "total": {"media_r": 0.4, "operaciones": 80}}}}}
        r = self.rev([], estr=[sig("ORO", 0.1, i, estrategia="ruptura") for i in range(3)], lab=lab)
        f = self.fila(r, "ORO:ruptura")
        self.assertAlmostEqual(f["desviacion_r"], -0.3)
        self.assertEqual(f["esperado"]["fuente"], "laboratorio 5 años")

    def test_run_apaga_la_validacion(self):
        rev = {"apagadas": ["ORO:reversion"]}
        v = run.apply_review({"validada": True, "veredicto": "ok"}, rev, "ORO")
        self.assertFalse(v["validada"])
        self.assertTrue(run.apply_review({"validada": True}, rev, "PLATA")["validada"])

    def test_historial(self):
        r = self.rev([])
        g = revision.guardar(r, {"historial": [{"x": i} for i in range(40)]})
        self.assertEqual(len(g["historial"]), revision.MAX_HISTORIAL)


if __name__ == "__main__":
    unittest.main()
