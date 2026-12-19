from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import evaluacion_liga as e
import footystats
import prediccion_fs as fs
import rasgos_liga
import seguimiento
from test_modelos_liga import muestra


class Fase4(unittest.TestCase):
    def test_rasgos_no_ven_resultados_simultaneos_ni_futuros(self):
        filas = muestra()[:20]
        filas[3] = dict(filas[3], t=filas[2]["t"]+1000)
        nuevo = filas[:2]+[dict(filas[2],hg=8,hx=9)]+filas[3:]
        x = rasgos_liga.construir(fs.Historial(filas))
        z = rasgos_liga.construir(fs.Historial(nuevo))
        np.testing.assert_equal(x[:4],z[:4])
        self.assertFalse(np.array_equal(x[4:],z[4:],equal_nan=True))

    def test_tarjetas_sin_registro_no_se_usaban_como_cero(self):
        sin_registro = {"hk": 0, "ak": 0, "ct": 0}
        confirmado = {**sin_registro, "ct": 1}
        self.assertEqual(footystats.tarjetas_disponibles(sin_registro), (None,None))
        self.assertEqual(footystats.tarjetas_disponibles(confirmado), (0,0))

    def test_bivariada_respeta_probabilidades(self):
        m = e.bivariada(np.array([1.6,2.0]),np.array([1.1,.6]),.25)
        self.assertTrue((m>=0).all())
        np.testing.assert_allclose(m.sum((1,2)),1)
        p = fs._probs_de_matriz(m)
        np.testing.assert_allclose(p[:,:3].sum(1),1)
        np.testing.assert_allclose(p[:,7],p[:,0]+p[:,1])

    def test_registro_y_liquidacion_inmutables(self):
        with tempfile.TemporaryDirectory() as t, patch.object(footystats,"CACHE_DIR",Path(t)):
            partido = {"id":99,"t":2000,"s":"incomplete"}
            respuesta = {"modelo":{"competicion":"prueba","version":"v1","metodo":"poisson"},
                         "resultado_1x2":{"local":.55,"empate":.25,"visitante":.2}}
            cuotas = {"local":2.3,"empate":3.4,"visitante":3.8}
            self.assertEqual(seguimiento.registrar(partido,1,1900,respuesta,cuotas),1)
            self.assertEqual(seguimiento.registrar(partido,1,1901,respuesta,cuotas),0)
            self.assertEqual(seguimiento.registrar(partido,1,2000,respuesta,cuotas),0)
            self.assertEqual(seguimiento.confirmar([{**partido,"s":"complete","hg":2,"ag":1}],13000),1)
            self.assertEqual(seguimiento.confirmar([{**partido,"s":"complete","hg":1,"ag":2}],14000),0)
            with seguimiento.conexion() as c:
                self.assertEqual(c.execute("select resultado from evaluaciones").fetchone()[0],"local")
                import sqlite3
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute("update pronosticos set probabilidades='{}'")
            self.assertEqual(seguimiento.resumen()["cuotas"]["n"],1)

    def test_sombra_exige_pronostico_previo_y_comparaciones_resueltas(self):
        with tempfile.TemporaryDirectory() as t, patch.object(footystats,"CACHE_DIR",Path(t)):
            anterior = {
                "modelo": {"competicion": "prueba", "version": "v1"},
                "resultado_1x2": {"local": .4, "empate": .3, "visitante": .3},
            }
            resultados = []
            for i in range(80):
                partido = {"id": i+1, "t": 2000+i, "s": "incomplete"}
                seguimiento.comparar_sombra(partido, partido["t"], anterior, "tardia", [.9,.05,.05])
                seguimiento.comparar_sombra(partido, 1900, anterior, "v2", [.9,.05,.05])
                resultados.append({**partido, "s": "complete", "hg": 1, "ag": 0})
            seguimiento.confirmar(resultados[:-1], 20000)
            self.assertEqual(seguimiento.medir_sombra("prueba","v1","v2"), {"n": 79, "aceptada": False})
            seguimiento.confirmar(resultados[-1:], 20000)
            self.assertTrue(seguimiento.medir_sombra("prueba","v1","v2")["aceptada"])
            self.assertEqual(seguimiento.medir_sombra("prueba","v1","tardia")["n"], 0)
