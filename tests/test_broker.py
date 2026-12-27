"""La mesa decide con el bróker conectado (IBKR), con velas de 1 h en punto y sin cerrar lo que nunca abrió."""
import datetime as dt
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import run  # noqa: E402
from valtaris import comite, data, estrategias, ibkr  # noqa: E402

H = 3_600_000
NOW = 1_800_000_000_000 - 1_800_000_000_000 % H + 60_000      # un minuto después de la hora
CFG = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
ORO = next(a for a in CFG["activos"] if a["id"] == "ORO")
LAB = {"ORO": {"ruptura": {"adoptada": True, "pruebas": {"walk_forward": True}}}}


def broker(**precios):
    return {**run.conectar_broker(CFG, True), "precios": precios}


def pasada(ev, log, now=NOW, veto=False, activo=ORO, lab=LAB):
    k = [data.Candle(NOW - 60_000 - H, 1, 1, 1, 1, NOW - 60_001)]
    res = {"agentes": [{"kind": "filtro", "rec": "VETO", "name": "Volatilidad", "why": "x"}] if veto else []}
    with mock.patch.object(estrategias, "en_vivo", return_value=ev), mock.patch.object(estrategias, "seguir"):
        return run.live_strategies(activo, res, k, lab, log, {}, broker(), now)[0]


ENTRADA = {"evento": "entrada", "lado": -1, "entrada": 3672.7, "stop": 3698.94, "t_in": NOW - 60_000}


class Broker(unittest.TestCase):
    def test_senal_del_21_de_diciembre_se_opera_en_ibkr(self):
        e = pasada(ENTRADA, [])
        self.assertEqual(e["decision"], "VENDER")
        self.assertEqual((e["size"]["cantidad"], e["size"]["simbolo"]), (2, "XAUUSD"))
        self.assertLessEqual(e["size"]["riesgo_usd"], 10500 * 0.005)
        txt = run.strategy_message(ORO, e, None, 950)
        self.assertIn("IBKR", txt)
        self.assertNotIn("XTB", txt)

    def test_minimos_y_activos_del_broker(self):
        b = broker(SPY=737.3, QQQ=679.0)
        self.assertEqual(ibkr.dimensionar("SP500", 7305.865, 7707.44, b)[0]["cantidad"], 1)
        self.assertIn("arriesga", ibkr.dimensionar("NASDAQ", 27838.8, 30032.1, b)[1])
        self.assertIn("no está habilitado", ibkr.dimensionar("USDCLP", 950, 940, b)[1])
        self.assertEqual(ibkr.dimensionar("SP500", 7305, 7707, broker()), (None, None))   # sin precio del ETF decide el ejecutor

    def test_veto_y_entrada_tardia(self):
        self.assertEqual(pasada(ENTRADA, [], veto=True)["decision"], "NO OPERAR")
        self.assertIn("tarde", pasada(ENTRADA, [], now=NOW + 30 * 60_000)["why"])
        log = [{"id": f"ORO:ruptura@{ENTRADA['t_in']}", "validada": True, "estado": "abierta"}]
        self.assertEqual(pasada(ENTRADA, log, now=NOW + 30 * 60_000)["decision"], "VENDER")   # ya aprobada: no cambia

    def test_cerrar_solo_lo_operado(self):
        ev = {"evento": "salida", "lado": -1, "motivo": "stop", "salida": 1, "t_in": 5}
        self.assertEqual(pasada(ev, [])["decision"], "NADA")
        self.assertEqual(pasada(ev, [{"id": "ORO:ruptura@5", "validada": False}])["decision"], "NADA")
        self.assertEqual(pasada(ev, [{"id": "ORO:ruptura@5", "validada": True}])["decision"], "CERRAR")

    def test_comite_no_bloquea_la_misma_entrada_en_la_pasada_siguiente(self):
        def res(vela):
            return [{"id": "ORO", "consenso": {"decision": "NO OPERAR"}, "estrategias": [
                {"estrategia": "ruptura", "decision": "VENDER", "vela_ms": vela, "direction": -1, "confianza": "media", "why": ""}]}]
        ab = [{"activo": "ORO", "estrategia": "ruptura", "fecha_ms": 5, "lado": -1, "validada": True, "estado": "abierta"}]
        misma, otra = res(5), res(6)
        com = comite.evaluar(misma, ab, [], {}, {"riesgo_pct": 0.5}, None, [], NOW)
        self.assertEqual((misma[0]["estrategias"][0]["decision"], len(com["posiciones"])), ("VENDER", 1))
        comite.evaluar(otra, ab, [], {}, {"riesgo_pct": 0.5}, None, [], NOW)
        self.assertEqual(otra[0]["estrategias"][0]["decision"], "NO OPERAR")

    def test_rechazada_y_luego_aprobada_queda_operada(self):
        log = []
        estrategias.registrar(log, "ORO", "ruptura", ENTRADA, False, 0.03)
        estrategias.registrar(log, "ORO", "ruptura", ENTRADA, True, 0.03)
        self.assertEqual((len(log), log[0]["validada"]), (1, True))


class VelasEnPunto(unittest.TestCase):
    @staticmethod
    def cnbc(url):
        """Como CNBC: la primera vela parte en el minuto de inicio de la consulta (comprobado el 27-12-2026)."""
        iv, ini, fin = url.split("/")[-5:-2]
        t = lambda x: int(dt.datetime.strptime(x, "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
        paso = {"1H": H, "5M": 300_000}[iv]
        return {"barData": {"priceBars": [{"tradeTimeinMills": str(x), "open": 1, "high": 1, "low": 1, "close": 1}
                                          for x in range(t(ini), t(fin), paso)]}}

    def test_mismas_velas_en_todas_las_pasadas(self):
        real, vistas = dt.datetime, []
        for m in (1, 16, 31, 46):
            class Reloj(real):
                @classmethod
                def now(cls, tz=None):
                    return real(2026, 12, 21, 14, m, 7, tzinfo=tz)
            with mock.patch.object(data, "_get", self.cnbc), mock.patch("datetime.datetime", Reloj):
                k = data._cnbc("@GC.1", "1h", 400)
            self.assertTrue(all(x.t % H == 0 for x in k))
            ahora = int(real(2026, 12, 21, 14, m, 7, tzinfo=dt.timezone.utc).timestamp() * 1000)
            vistas.append(data.closed_only(k, ahora)[-1].t)
        self.assertEqual(len(set(vistas)), 1)

    def test_velas_corridas_se_rechazan(self):
        malas = [data.Candle(i * H + 60_000, 1, 1, 1, 1, 0) for i in range(100)]
        with mock.patch.object(data, "_cnbc_raw", return_value=malas), self.assertRaises(RuntimeError):
            data._cnbc("@GC.1", "1h", 90)


if __name__ == "__main__":
    unittest.main()
