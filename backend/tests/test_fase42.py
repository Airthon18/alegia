from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import numpy as np
from threadpoolctl import threadpool_limits

import artefactos
import ciclo_predictivo as ciclo
import entrenar_ligas
import footystats
import mercados_liga
import modelos_liga as ml
import prediccion_fs as fs
import reloj
import seguimiento
from test_modelos_liga import muestra


class Fase42(IsolatedAsyncioTestCase):
    def setUp(self):
        raiz = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(artefactos,"DIRECTORIO",raiz/"modelos"))
        self.enterContext(patch.object(footystats,"CACHE_DIR",raiz/"cache"))
        self.enterContext(threadpool_limits(limits=1))
        self.liga = {"pais":"Perú","nombre":"Ciclo de prueba","temporadas":[{"id":10,"etiqueta":"2021"}]}

    async def test_cartelera_automatica_registra_una_vez_y_liquida(self):
        filas = muestra()
        ahora = filas[-1]["t"] + 86400
        objetivo = {**filas[-1],"id":1000,"t":ahora+3600,"s":"incomplete",
                    "q_t":ahora-60,"q_prev":{"1":2.2,"x":3.1,"2":3.5,"o25":1.9,"u25":2.1}}
        tardio = {**objetivo,"id":1001,"t":ahora-1}
        ml.carpeta(self.liga).mkdir(parents=True)
        self.assertEqual(ml.entrenar(self.liga,fs.Historial(filas),lambda *_a,**_k:None)["estado"],"entrenada")
        from evaluacion_liga import guardar_paquete
        hist = fs.Historial(filas)
        version_mercado = "a"*24
        ruta = ml.carpeta(self.liga)/"mercados"
        ruta.mkdir()
        fichero = ruta/f"corners-{version_mercado}.joblib"
        ajuste = mercados_liga.ajustar(hist,np.arange(hist.n),"corners")
        guardar_paquete({"equipos":hist.equipos,"ajuste":ajuste},fichero)
        artefactos.escribir(ruta/"corners_activo.json",{
            "version":version_mercado,"sklearn":ml.sklearn_version,"sha256":artefactos.huella(fichero),
            "corte":filas[-1]["t"],"generado":ahora-60,
        })
        footystats._guardar_cache(10,{"v":footystats.VERSION_CACHE,"season_id":10,"descargado":ahora,
                                     "partidos":filas+[objetivo,tardio]})
        with patch.object(reloj,"ahora",return_value=ahora), patch.object(footystats,"_get",side_effect=AssertionError), \
                patch.object(ml,"ajustar",side_effect=AssertionError), patch.object(fs.pronosticos_previos,"guardar"):
            cartel, ligas, copias, problema = await ciclo.cartelera([self.liga],ahora,entrenar_ligas.Presupuesto(0))
            self.assertIsNone(problema)
            self.assertEqual(cartel,[(10,1000)])
            await ciclo.anticipar(cartel,ligas,copias,entrenar_ligas.Presupuesto(0))
            await ciclo.anticipar(cartel,ligas,copias,entrenar_ligas.Presupuesto(0))
            self.assertEqual(seguimiento.resumen()["partidos_hoy"],1)
        with seguimiento.conexion() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pronosticos WHERE mercado='resultado_1x2'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM cuotas_capturadas").fetchone()[0],2)
            fila = db.execute("SELECT version,modelo FROM pronosticos WHERE mercado='corners:8.5'").fetchone()
            self.assertEqual(tuple(fila),(version_mercado,"especializado"))
        final = {**objetivo,"s":"complete","hg":2,"ag":0}
        self.assertGreater(seguimiento.confirmar([final],ahora+20000),0)
        self.assertEqual(seguimiento.confirmar([final],ahora+30000),0)

    def test_presupuesto_diario_persiste(self):
        ciclo.PresupuestoDiario(2,1).usar()
        with self.assertRaises(entrenar_ligas.PresupuestoAgotado):
            ciclo.PresupuestoDiario(2,1).usar()

    def test_resultado_y_lineas_del_primer_tiempo_son_coherentes(self):
        p = mercados_liga.probabilidades("goles_1t",np.array([1.2]),np.array([.7]),None)
        self.assertAlmostEqual(p["resultado_1t"].sum(),1)
        self.assertGreater(p["goles_1t:0.5"][0,1],p["goles_1t:1.5"][0,1])

    def test_comparacion_de_mercado_excluye_emisiones_tardias(self):
        for i in range(80):
            partido = {"id":i+1,"t":2000+i,"s":"incomplete"}
            anterior = {"corners:8.5":np.array([[.5,.5]])}
            propuesta = {"corners:8.5":np.array([[.05,.95]])}
            seguimiento.registrar_pares_mercado(partido,partido["t"],"liga","corners","v1","tarde",anterior,propuesta)
            seguimiento.registrar_pares_mercado(partido,1900,"liga","corners","v1","v2",anterior,propuesta)
            seguimiento.confirmar([{**partido,"s":"complete","hg":1,"ag":0,"hc":7,"ac":3}],20000)
        self.assertEqual(seguimiento.medir_mercado("liga","corners","v1","tarde"),{})
        self.assertTrue(seguimiento.medir_mercado("liga","corners","v1","v2")["corners:8.5"]["aceptada"])
