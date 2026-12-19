"""Pruebas locales de selección temporal y carga de artefactos de liga."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import numpy as np
from threadpoolctl import threadpool_limits

import artefactos
import footystats
import modelos_liga as ml
import prediccion_fs as fs
from entrenar_ligas import Presupuesto, PresupuestoAgotado


def muestra():
    filas = []
    for i in range(420):
        local = i % 10
        visita = (local + 1 + i // 10 % 9) % 10
        filas.append({"id": i + 1, "t": 1_600_000_000 + i * 86400, "s": "complete",
                      "h": local, "a": visita, "hn": f"L{local}", "an": f"L{visita}",
                      "hg": (i // 5 + local) % 4, "ag": (i + visita) % 3, "hx": None, "ax": None,
                      "hc": 4, "ac": 3, "sid": 10})
    return filas


class Ligas(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(artefactos, "DIRECTORIO", Path(tmp)))
        self.enterContext(threadpool_limits(limits=1))
        self.liga = {"pais": "Perú", "nombre": "Liga de prueba", "temporadas": [{"id": 10, "etiqueta": "2021"}]}
        self.filas = muestra()

    def test_tras_el_corte_no_cambia_el_conjunto_de_seleccion(self):
        a = fs.Historial(self.filas)
        inicio, prueba = ml.cortes(a)
        alteradas = self.filas[:prueba] + [dict(p, hg=9, ag=0) for p in self.filas[prueba:]]
        b = fs.Historial(alteradas)
        X_a, conoce_a = ml.rasgos(a)
        X_b, conoce_b = ml.rasgos(b)
        np.testing.assert_equal(X_a[:prueba + 1], X_b[:prueba + 1])
        def evaluar(h, X, conocidos):
            return ml._medir(h, X, fs._resultados(h, np.arange(h.n))[:, 0], conocidos, inicio, prueba)[1]
        self.assertEqual(evaluar(a, X_a, conoce_a), evaluar(b, X_b, conoce_b))

    def test_margen_de_cierre_excluye_partidos_simultaneos(self):
        a = self.filas[:10]
        a[4] = dict(a[4], t=a[3]["t"] + 3600)
        alteradas = a[:3] + [dict(a[3], hg=10)] + a[4:]
        a_rasgos, _ = ml.rasgos(fs.Historial(a))
        b_rasgos, _ = ml.rasgos(fs.Historial(alteradas))
        np.testing.assert_equal(a_rasgos[4], b_rasgos[4])

    async def test_inferencia_persistida_aislada_y_sin_fit(self):
        hist = fs.Historial(self.filas)
        ml.carpeta(self.liga).mkdir(parents=True)
        r = ml.entrenar(self.liga, hist, lambda *_a, **_k: None)
        self.assertEqual(r["estado"], "entrenada")
        with patch.object(ml, "ajustar") as ajustar:
            r = ml.entrenar(self.liga, hist, lambda *_a, **_k: None)
            self.assertEqual(r["estado"], "sin_novedades")
            ajustar.assert_not_called()
        self.assertEqual(ml.id_liga(self.liga), ml.id_liga({**self.liga, "temporada_reciente_id": 90}))
        self.assertFalse(ml.manifiesto({**self.liga, "nombre": "Otra liga"}))
        objetivo = {**self.filas[-1], "t": self.filas[-1]["t"] + 86400, "id": 1200, "s": "incomplete"}
        copia = {"season_id": 10, "partidos": [*self.filas, objetivo]}
        self.assertIsNone(ml.cargar_para(self.liga, self.filas[200]))
        with patch.object(fs, "_liga_de_temporada", AsyncMock(return_value=self.liga)), \
                patch.object(footystats, "historial_temporada", AsyncMock(return_value=copia)), \
                patch.object(fs, "_ajustar", side_effect=AssertionError("Ajuste dentro de la ruta")), \
                patch.object(fs, "_ajustar_conteo", side_effect=AssertionError("Ajuste auxiliar dentro de la ruta")), \
                patch.object(fs.pronosticos_previos, "guardar", return_value=False):
            pron = await fs.predecir_partido(10, objetivo["id"], True)
        self.assertEqual(pron["estado"], "ok")
        self.assertEqual(pron["modelo"]["version"], ml.manifiesto(self.liga)["version"])
        self.assertAlmostEqual(sum(pron["resultado_1x2"].values()), 1.0, places=3)
        self.assertIsNotNone(pron["mercados"]["corners"])
        self.assertNotIn("firmas", ml.estado(self.liga)["activo"])

    def test_cache_v3_alimenta_entrenamiento(self):
        with tempfile.TemporaryDirectory() as directorio, patch.object(footystats, "CACHE_DIR", Path(directorio)):
            footystats._guardar_cache(10, {"v": 3, "season_id": 10, "partidos": self.filas})
            self.assertIsNone(footystats._leer_cache(10))
            self.assertEqual(ml.historial(self.liga, 2_000_000_000).n, len(self.filas))

    async def test_presupuesto_cuenta_paginas(self):
        cupo = Presupuesto(1)
        with patch.object(footystats, "_get", AsyncMock(return_value={"data": [], "pager": {"max_page": 3}})) as pedir:
            with self.assertRaises(PresupuestoAgotado):
                await footystats._descargar_partidos(10, cupo.usar)
        pedir.assert_awaited_once()
        self.assertEqual(cupo.usadas, 1)
