"""Pruebas del ejecutor de IBKR (sin conectarse): tamaño, reglas de riesgo y qué orden se envía."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valtaris import ibkr  # noqa: E402

NOW = 1_800_000_000_000
ORO = ibkr.Contrato("ORO", "CMDTY", "XAUUSD", "SMART")
MES = ibkr.Contrato("SP500", "FUT", "MES", "CME", multiplicador=5, tick=0.25)
C = {"ORO": ORO, "SP500": MES}


def ultimo(decision="COMPRAR", activo="ORO", entry=3000.0, sl=2990.0, tp=3020.0, edad_min=2, estrategias=None):
    return {"activos": [{"id": activo, "vela_cerrada_ms": NOW - edad_min * 60_000, "estrategias": estrategias or [],
                         "consenso": {"decision": decision, "entry": entry, "sl": sl, "tp": tp, "why": "prueba"}}]}


def plan(u, pos=None, precios=None, dia=0.0, hechas=None, parar=False, origenes=None, reglas=None, sin_posicion=None):
    return ibkr.planificar(u, C, pos or {}, precios or {"ORO": 3001.0, "SP500": 6000.0}, 10_000, dia,
                           set() if hechas is None else hechas, reglas or ibkr.Reglas(), NOW, parar, origenes, sin_posicion)


class Ejecutor(unittest.TestCase):
    def test_solo_paper(self):
        self.assertTrue(ibkr.es_paper("DU1234567"))
        self.assertFalse(ibkr.es_paper("U1234567"))

    def test_tamano_respeta_riesgo_y_tope(self):
        # 0,5% de 10.000 = 50 USD; stop de 10 USD por onza → 5 onzas (tope 20% = 2.000 USD → 0,66 onzas a 3.000)
        self.assertEqual(ibkr.tamano(3000, 10, 10_000, ORO, ibkr.Reglas()), 0)
        self.assertEqual(ibkr.tamano(3000, 10, 100_000, ORO, ibkr.Reglas()), 6)     # tope: 20.000/3.000 = 6,6
        self.assertEqual(ibkr.tamano(6000, 4, 10_000, MES, ibkr.Reglas(tope_pct=1000)), 2)   # 50 / (4×5) = 2,5

    def test_abre_con_stop_y_distancias_en_precio_ibkr(self):
        p = ibkr.planificar(ultimo(), C, {}, {"ORO": 3001.0}, 1_000_000, 0, set(), ibkr.Reglas(), NOW)
        o = p.ordenes[0]
        self.assertEqual((o.accion, o.lado), ("ABRIR", 1))
        self.assertAlmostEqual(o.stop, 3001 * (1 - 10 / 3000))     # mismo % de distancia desde el precio de IBKR
        self.assertAlmostEqual(o.objetivo, 3001 * (1 + 20 / 3000))
        self.assertEqual(o.cantidad, 66)               # tope 20% de 1.000.000 / 3.001

    def test_no_repite_y_reglas(self):
        h = set()
        ibkr.planificar(ultimo(), C, {}, {"ORO": 3001.0}, 1_000_000, 0, h, ibkr.Reglas(), NOW)
        self.assertFalse(ibkr.planificar(ultimo(), C, {}, {"ORO": 3001.0}, 1_000_000, 0, h, ibkr.Reglas(), NOW).ordenes)
        self.assertIn("min", plan(ultimo(edad_min=45)).omitidas[0][1])
        self.assertIn("tope", plan(ultimo(), dia=-3.5).omitidas[0][1])
        self.assertIn("PARAR", plan(ultimo(), parar=True).omitidas[0][1])
        self.assertIn("ya hay una posición", plan(ultimo(), pos={"ORO": 5}).omitidas[0][1])
        self.assertIn("máximo", plan(ultimo(), pos={"PLATA": 1, "SP500": 1}).omitidas[0][1])
        self.assertIn("tarde", plan(ultimo(), precios={"ORO": 3006.0}).omitidas[0][1])
        self.assertIn("mínimo", plan(ultimo()).omitidas[0][1])    # 10.000 USD no alcanza para 1 onza con el tope

    def test_cierra_salida_perdida_con_el_ejecutor_apagado(self):
        def u(gen, decision="NADA"):
            x = ultimo("NADA", estrategias=[{"estrategia": "ruptura", "decision": decision, "vela_ms": NOW}])
            x["generado_ms"] = gen
            return x
        memo, org = {}, {"ORO": "ruptura"}
        self.assertFalse(plan(u(1), pos={"ORO": 3}, origenes=org, sin_posicion=memo).ordenes)   # 1.ª vez: solo anota
        self.assertFalse(plan(u(1), pos={"ORO": 3}, origenes=org, sin_posicion=memo).ordenes)   # misma pasada de la mesa
        o = plan(u(2), pos={"ORO": 3}, origenes=org, sin_posicion=memo).ordenes[0]            # 2.ª pasada distinta: cierra
        self.assertEqual((o.accion, o.lado, o.cantidad), ("CERRAR", -1, 3))
        # Si la estrategia sigue con posición (MANTENER), no se toca; y la memoria se borra.
        memo = {}
        plan(u(3), pos={"ORO": 3}, origenes=org, sin_posicion=memo)
        self.assertFalse(plan(u(4, "MANTENER"), pos={"ORO": 3}, origenes=org, sin_posicion=memo).ordenes)
        self.assertEqual(memo, {})
        # Una posición abierta por otra estrategia no se cierra por el NADA de ruptura.
        memo = {}
        for g in (5, 6):
            self.assertFalse(plan(u(g), pos={"ORO": 3}, origenes={"ORO": "tendencia"}, sin_posicion=memo).ordenes)

    def test_cerrar_solo_la_estrategia_que_abrio(self):
        u = ultimo("CERRAR")
        self.assertEqual(plan(u, pos={"ORO": 5}).ordenes[0].lado, -1)
        self.assertFalse(plan(u, pos={"ORO": 5}, origenes={"ORO": "ruptura"}).ordenes)

    def test_estrategias_adoptadas(self):
        e = [{"estrategia": "ruptura", "decision": "VENDER", "entry": 6000.0, "sl": 6010.0, "tp": None, "vela_ms": NOW - 60_000, "why": "x"}]
        u = ultimo("NO OPERAR", "SP500", estrategias=e)
        o = plan(u, reglas=ibkr.Reglas(tope_pct=1000)).ordenes[0]
        self.assertEqual((o.activo, o.lado, o.origen, o.objetivo), ("SP500", -1, "ruptura", None))
        self.assertAlmostEqual(o.stop, 6010.0)
        self.assertEqual(o.cantidad, 1)


if __name__ == "__main__":
    unittest.main()


class EstrategiasDiariasYEtf(unittest.TestCase):
    SPY = ibkr.Contrato("SP500", "STK", "SPY", "SMART", primaria="ARCA")

    def senal(self, edad_h, entry=7100.0, sl=6910.0, fuente=7105.0):
        e = [{"estrategia": "rsi2", "horizonte": "mediano", "decision": "COMPRAR", "entry": entry, "sl": sl, "tp": None,
              "vela_ms": NOW - int(edad_h * 3_600_000), "why": "RSI-2"}]
        return {"activos": [{"id": "SP500", "precio_fuente": fuente, "vela_cerrada_ms": NOW, "estrategias": e,
                             "consenso": {"decision": "NO OPERAR"}}]}

    def plan(self, u, px=710.0):
        return ibkr.planificar(u, {"SP500": self.SPY}, {}, {"SP500": px}, 10_500, 0, set(), ibkr.Reglas(tope_pct=300), NOW)

    def test_diaria_con_horas_de_atraso_se_ejecuta_en_etf(self):
        o = self.plan(self.senal(edad_h=2)).ordenes[0]
        # Stop de 190 puntos sobre 7.100 = 2,68%: en SPY a 710 son 19 USD por acción → 52,5 / 19 = 2 acciones.
        self.assertAlmostEqual(o.stop, 710 * (1 - 190 / 7100))
        self.assertEqual(o.cantidad, 2)

    def test_diaria_demasiado_vieja_y_tarde(self):
        self.assertIn("20 h", self.plan(self.senal(edad_h=21)).omitidas[0][1])
        self.assertIn("tarde", self.plan(self.senal(edad_h=2, fuente=7200.0)).omitidas[0][1])

    def test_futuro_explica_por_que_no_alcanza(self):
        mes = ibkr.Contrato("SP500", "FUT", "MES", "CME", multiplicador=5, tick=0.25)
        p = ibkr.planificar(self.senal(edad_h=2), {"SP500": mes}, {}, {"SP500": 7100.0}, 10_500, 0, set(),
                            ibkr.Reglas(tope_pct=300), NOW)
        self.assertIn("arriesga 950 USD", p.omitidas[0][1])


class Reconexion(unittest.TestCase):
    def test_sobrevive_a_una_desconexion(self):
        """Si IB Gateway se cae mientras el bot espera, avisa, reintenta y se reconecta en vez de terminar."""
        import tempfile
        from unittest import mock
        import ejecutor_ibkr as ej

        class IB:
            def __init__(self, n):
                self.n = n
            def isConnected(self):
                return True
            def sleep(self, s):
                if self.n == 1:
                    raise ConnectionError("Socket disconnect")
                raise KeyboardInterrupt   # segunda conexión: termina la prueba

        conexiones, intentos = [], {"n": 0}

        def nuevo(*a):
            intentos["n"] += 1
            if intentos["n"] == 2:
                raise ConnectionRefusedError("IB Gateway todavía no está")
            b = mock.Mock()
            b.ib = IB(len(conexiones) + 1)
            b.cuenta.return_value = "DU123"
            conexiones.append(b)
            return b

        avisos = []
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(ej.ibkr, "IBKR", side_effect=nuevo), \
                mock.patch.object(ej, "pasada"), mock.patch.object(ej, "ESTADO", Path(d) / "e.json"), \
                mock.patch.object(ej, "LOGS", Path(d)), mock.patch.object(ej.time, "sleep"), \
                mock.patch.object(ej, "aviso", side_effect=avisos.append), \
                mock.patch.object(sys, "argv", ["ejecutor_ibkr.py"]):
            self.assertEqual(ej.main(), 0)
        self.assertEqual(len(conexiones), 2)
        self.assertEqual(intentos["n"], 3)
        self.assertIn("se cortó", avisos[0])
        self.assertIn("volví a conectarme", avisos[1])
        self.assertEqual(len(avisos), 2)   # un solo aviso de caída aunque falle más de un intento
