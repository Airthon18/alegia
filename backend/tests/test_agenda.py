"""Pruebas locales de la frontera HTTP y del corte temporal por partido."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import numpy as np

import app
import db
import footystats
import prediccion_fs as fs
import reloj
from estados_partido import LIMA

AHORA = int(datetime(2026, 11, 19, 23, 30, tzinfo=LIMA).timestamp())


def compacto(id_, t=AHORA + 500, estado="incomplete", **extras):
    return {"id": id_, "t": t, "s": estado, "hn": "Local", "an": "Visita", "hg": 0, "ag": 0,
            "min": None, "comp": 12, "jor": 8, **extras}


class Api(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url="http://local")
        self.addAsyncCleanup(self.http.aclose)
        self.enterContext(patch.object(reloj, "asegurar", AsyncMock()))
        self.enterContext(patch.object(reloj, "ahora", return_value=AHORA))
        self.ligas = self.enterContext(patch.object(footystats, "ligas_cacheadas", AsyncMock(
            return_value=[{"nombre": "Liga 1", "pais": "Peru", "temporadas": [{"id": 12}]}])))
        self.dia = self.enterContext(patch.object(footystats, "partidos_del_dia", AsyncMock()))

    async def test_agenda_publica_lima_sin_duplicados_ni_campos_privados(self):
        filas = [compacto(3), compacto(1, AHORA - 1), compacto(3, hg=4), compacto(8, AHORA + 2000),
                 compacto(4, AHORA - 20, "complete", hg=2, privado="interno")]
        self.dia.return_value = {"partidos": filas, "consultado": AHORA}
        with patch.object(fs, "predecir_partido", AsyncMock()) as calcular:
            r = await self.http.get("/api/agenda?fecha=2026-11-19")
            calcular.assert_not_called()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["estado_consulta"], "ok")
        partidos = r.json()["partidos"]
        self.assertEqual([p["id"] for p in partidos], [4, 1, 3])
        self.assertNotIn("privado", partidos[0])
        self.assertEqual(partidos[0]["marcador"]["local"], 2)
        self.assertEqual(partidos[1]["estado"], "por_confirmar")
        self.assertIsNone(partidos[1]["marcador"]["local"])
        self.assertEqual(partidos[2]["competicion_id"], 12)
        self.assertEqual(partidos[2]["liga"]["pais"], "Peru")
        self.assertIsNone(partidos[2]["marcador"]["local"])
        self.dia.assert_awaited_once_with("2026-11-19")

    async def test_parcial_obsoleto_y_sin_nombres(self):
        self.dia.return_value = {"partidos": [compacto(1, AHORA - 10, "inprogress", hn=None, comp=None)],
                                 "completo": False, "obsoleto": True, "consultado": AHORA - 500}
        r = (await self.http.get("/api/agenda?fecha=2026-11-19")).json()
        self.assertEqual(r["estado_consulta"], "parcial")
        self.assertTrue(r["obsoleto"])
        self.assertEqual(r["partidos"][0]["estado"], "por_confirmar")
        self.assertEqual(r["partidos"][0]["local"], "Local por definir")

    async def test_fecha_invalida_o_ajena_a_la_ventana(self):
        for fecha in ["2026-02-30", "2026-11-21", "20261119", "2026-11-17", "hoy"]:
            self.assertEqual((await self.http.get("/api/agenda", params={"fecha": fecha})).status_code, 422)
        self.dia.assert_not_called()

    async def test_fuente_no_disponible_y_limite(self):
        for causa, codigo in [("conexion", 503), ("limite", 429), ("respuesta", 502)]:
            self.dia.side_effect = footystats.FootyStatsError(causa, "Error simulado")
            r = await self.http.get("/api/agenda?fecha=2026-11-20")
            self.assertEqual((r.status_code, r.json()["tipo"]), (codigo, causa))

    async def test_bloqueo_antes_de_consultar_o_calcular(self):
        destinos = [
            ("/api/temporadas/12/partidos/3/prediccion", None),
            ("/api/temporadas/12/partidos/3/prediccion?detalle=true", None),
            ("/api/partidos/3/prediccion-en-vivo", None),
            ("/api/partidos/3/pronostico-previo", None),
            ("/mis_predicciones", None),
            ("/api/admin", None),
            ("/api/admin/esquema", None),
            ("/api/admin/modelos-liga/12", None),
            ("/api/admin/operaciones", {"accion": "entrenar_liga", "temporada": 12}),
            ("/prediccion_equipos", {"local": "A", "visitante": "B"}),
            ("/prediccion_debate", {"local": "A", "visitante": "B"}),
            ("/chat_ia", {"mensaje": "Hola"}),
        ]
        dobles = [self.enterContext(patch.object(modulo, nombre)) for modulo, nombre in [
            (app, "predecir_partidos"), (app, "resolver_equipo"), (app, "conversar_general"),
            (app, "debatir_prediccion"), (fs, "predecir_partido"), (fs, "prediccion_en_vivo"),
            (db, "listar_predicciones"), (db, "registros_admin"), (db, "es_admin"), (app.pronosticos_previos, "obtener"), (app.en_vivo, "en_vivo")]]
        for url, body in destinos:
            with self.subTest(url=url):
                metodo = "GET" if body is None else "POST"
                r = await self.http.request(metodo, url, json=body)
                self.assertEqual(r.status_code, 401)
                with patch.object(db, "usuario_desde_token", AsyncMock(return_value=None)):
                    r = await self.http.request(metodo, url, json=body, headers={"Authorization": "Bearer invalido"})
                    self.assertEqual(r.status_code, 401)
                with patch.object(db, "usuario_desde_token", AsyncMock(side_effect=db.ServicioAuthNoDisponible)):
                    r = await self.http.request(metodo, url, json=body, headers={"Authorization": "Bearer prueba"})
                    self.assertEqual(r.status_code, 503)
        for doble in dobles:
            doble.assert_not_called()

    async def test_rol_admin_antes_de_leer_registros(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url="http://local") as cliente:
            with patch.object(db, "usuario_desde_token", AsyncMock(return_value={"id": "abc"})), \
                    patch.object(db, "es_admin", AsyncMock(return_value=False)) as rol, \
                    patch.object(db, "aal2_verificado", return_value=True), \
                    patch.object(db, "registros_admin", AsyncMock(return_value={"usuarios": [], "historial": []})) as registros:
                headers = {"Authorization": "Bearer local"}
                denegada = await cliente.get("/api/admin", headers=headers)
                self.assertEqual(denegada.status_code, 403)
                registros.assert_not_called()
                rol.return_value = True
                aceptada = await cliente.get("/api/admin?pagina=2", headers=headers)
                self.assertEqual(aceptada.status_code, 200)
                self.assertEqual(aceptada.headers["cache-control"], "private, no-store")
                registros.assert_awaited_once_with(2)

    async def test_historial_usa_identidad_y_token_verificados(self):
        with patch.object(db, "usuario_desde_token", AsyncMock(return_value={"id": "propietario"})), \
                patch.object(db, "listar_predicciones", AsyncMock(return_value=[])) as listar:
            r = await self.http.get("/mis_predicciones?user_id=otro", headers={"Authorization": "Bearer local"})
            self.assertEqual(r.status_code, 200)
            listar.assert_awaited_once_with("propietario", 20)

    async def test_separacion_diagnostico_y_pronostico(self):
        res = {"estado": "ok", "partido": {"local": "A", "visitante": "B"},
               "resultado_1x2": {"local": 0.5, "empate": 0.25, "visitante": 0.25},
               "calidad": {"log_loss": 1.0}, "historial": {"temporadas": ["interna"]},
               "mercados": {"corners": {"esperados": {}, "lineas": [{"linea": 9.5, "mas": 0.6,
                   "menos": 0.4, "partidos_prueba": 50, "veredicto": "interno"}]}}}
        headers = {"Authorization": "Bearer prueba"}
        with patch.object(db, "usuario_desde_token", AsyncMock(return_value={"id": "abc"})), \
                patch.object(db, "es_admin", AsyncMock(return_value=False)) as rol, \
                patch.object(db, "aal2_verificado", return_value=True), \
                patch.object(fs, "predecir_partido", AsyncMock(return_value=res)), \
                patch.object(app.pronosticos_previos, "obtener", return_value={"detalle": res}), \
                patch.object(app.admin_operaciones, "iniciar", return_value=True) as iniciar:
            pub = await self.http.get("/api/competiciones/12/partidos/3/pronostico?detalle=true", headers=headers)
            self.assertEqual(pub.status_code, 200)
            self.assertIn("resultado_1x2", pub.json())
            self.assertNotIn("calidad", pub.json())
            self.assertNotIn("historial", pub.json())
            self.assertNotIn("veredicto", pub.json()["mercados"]["corners"]["lineas"][0])
            previa = await self.http.get("/api/partidos/3/pronostico-previo", headers=headers)
            self.assertNotIn("calidad", previa.json()["detalle"])
            self.assertEqual((await self.http.get("/api/admin/pronosticos/3", headers=headers)).status_code, 403)
            self.assertEqual((await self.http.get("/api/en-vivo/cobertura", headers=headers)).status_code, 403)
            accion = {"accion": "evaluar"}
            self.assertEqual((await self.http.post("/api/admin/operaciones", headers=headers, json=accion)).status_code, 403)
            self.assertEqual((await self.http.get("/api/admin/seguimiento", headers=headers)).status_code, 403)
            for ruta in ("iniciar","detener","configuracion"):
                self.assertEqual((await self.http.post("/api/admin/ciclo/"+ruta, headers=headers, json={})).status_code, 403)
            iniciar.assert_not_called()
            rol.return_value = True
            tecnico = await self.http.get("/api/admin/pronosticos/3", headers=headers)
            self.assertEqual(tecnico.json()["detalle"]["calidad"], {"log_loss": 1.0})
            self.assertEqual((await self.http.post("/api/admin/operaciones", headers=headers, json=accion)).status_code, 202)
            iniciar.assert_called_once_with("evaluar", None)

    async def test_catalogo_publico_no_muestra_temporadas(self):
        respuesta = (await self.http.get("/api/ligas")).json()["ligas"][0]
        self.assertEqual(respuesta, {"nombre": "Liga 1", "pais": "Peru", "competicion_id": 12})

    async def test_fuente_publica_no_exhibe_cuota_ni_configuracion(self):
        datos = {"estado_consulta": "parcial", "fuente_vivo": {"estado": "pendiente_configurar",
                 "intervalo_s": 60, "cuota": {"dia_restantes": 83}, "detalle": "configuración interna"},
                 "avisos": ["información interna"], "partidos": []}
        with patch.object(app.en_vivo, "en_vivo", AsyncMock(return_value=datos)):
            r = (await self.http.get("/api/en-vivo")).json()
        self.assertEqual(r["fuente_vivo"], {"estado": "pendiente_configurar", "intervalo_s": 60})
        self.assertNotIn("información interna", r["avisos"])

    async def test_catalogo_sin_entrenamiento(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio) / "temporadas.csv"
            ruta.write_text("fecha,local,visitante\n2026-06-01,A,B\n2026-07-01,B,C\n", encoding="utf-8")
            app._catalogo_laliga.cache_clear()
            self.addCleanup(app._catalogo_laliga.cache_clear)
            with patch.dict("os.environ", {"LALIGA_CSV": str(ruta)}), patch.dict("sys.modules", {"model": None}):
                self.assertEqual((await self.http.get("/equipos")).json(), ["A", "B", "C"])
                self.assertEqual((await self.http.get("/equipos_liga")).json()["equipos"], ["B", "C"])

    async def test_sesion_valida_solo_una_comprobacion(self):
        with patch.object(db, "usuario_desde_token", AsyncMock(return_value={"id": "abc"})) as sesion, \
                patch.object(fs, "predecir_partido", AsyncMock(return_value={"estado": "ok"})) as calcular:
            r = await self.http.get("/api/temporadas/12/partidos/3/prediccion?detalle=true", headers={"Authorization": "Bearer local"})
            self.assertEqual(r.status_code, 200)
            sesion.assert_awaited_once_with("Bearer local")
            calcular.assert_awaited_once_with(12, 3, True)


class Historial(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(footystats, "CACHE_DIR", Path(self.tmp.name)))
        self.liga = {"nombre": "Liga 1", "pais": "Peru", "temporadas": [{"id": i, "etiqueta": str(i)} for i in range(1, 6)]}
        self.enterContext(patch.object(fs, "_liga_de_temporada", AsyncMock(return_value=self.liga)))
        self.objetivo = dict(compacto(300, AHORA, "complete", hg=6), h=1, a=2, hx=7, ax=5)
        self.anteriores = [dict(compacto(i, AHORA - 86400 * (250 - i), "complete", hg=i % 3, ag=i % 2),
                                h=i % 6, a=(i + 1) % 6, hx=None, ax=None) for i in range(240)]
        self.filas = [self.objetivo, dict(self.objetivo, id=301, t=AHORA + 10),
                      dict(self.objetivo, id=302), dict(self.objetivo, id=303, t=AHORA - 1, s="incomplete")]

        async def historial(sid, **kwargs):
            return {"season_id": sid, "partidos": self.filas if sid == 4 else []}

        self.proveedor = self.enterContext(patch.object(footystats, "historial_temporada", AsyncMock(side_effect=historial)))

    def test_sin_empate_normaliza_entre_desenlaces_y_fechas_de_lima(self):
        matriz = fs._matriz(np.array([1.76]), np.array([0.82]))[0]
        probabilidades = fs._mercados_goles(matriz)["empate_no_apuesta"]
        self.assertAlmostEqual(sum(probabilidades.values()), 1, places=4)
        self.assertAlmostEqual(probabilidades["local"], np.tril(matriz, -1).sum() / (1 - matriz.trace()), places=3)
        self.assertEqual(fs._fecha(AHORA), "2026-11-19")

    async def test_insuficiente_explicado_sin_validar_ni_predecir(self):
        with patch.object(fs, "validacion_liga", AsyncMock()) as validar:
            r = await fs.predecir_partido(4, 300)
            self.assertEqual(r["estado"], "historial_insuficiente")
            self.assertIn("mínimo 120", r["detalle"][0])
            self.assertIn("mínimo 8", r["detalle"][1])
            validar.assert_not_called()

    async def test_el_detalle_comparte_la_validacion_del_resumen(self):
        ids = [2, 3, 4]
        anterior = fs.Historial(self.anteriores[:225])
        actual = fs.Historial(self.anteriores)
        with patch.object(fs, "_validar", return_value={"estado": "medida", **fs.DEFECTO}) as validar, \
                patch.object(fs, "_validar_extra", return_value={}) as medir:
            resumen = await fs.validacion_liga(ids, anterior)
            detalle = await fs.validacion_liga(ids, actual, con_extra=True)
            self.assertEqual(resumen["n_historial"], detalle["n_historial"])
            self.assertEqual(medir.call_args.args[0].n, 225)
            self.assertEqual(actual.n, 240)
            validar.assert_called_once()

    def test_los_parametros_no_dependen_del_bloque_de_prueba(self):
        originales = fs.Historial(self.anteriores)
        inicio = int(originales.n * fs.FRAC_PRUEBA)
        modificados = fs.Historial(self.anteriores[:inicio] + [
            dict(fila, hg=8, ag=5, hx=7.1, ax=4.2) for fila in self.anteriores[inicio:]
        ])
        antes = fs._validar(originales)
        despues = fs._validar(modificados)
        self.assertIn("partidos_prueba", antes)
        for k in fs.DEFECTO:
            self.assertEqual(antes[k], despues[k])

    async def test_el_objetivo_y_el_futuro_no_entran_en_ajuste_validacion_ni_cache(self):
        self.filas.extend(self.anteriores)
        with patch.object(fs, "_validar", side_effect=AssertionError("No se ajusta en inferencia")):
            r = await fs.predecir_partido(4, 300)
            self.assertEqual([c.args[0] for c in self.proveedor.await_args_list], [2, 3, 4])
            self.assertEqual(r["estado"], "historial_insuficiente")
            ctx = await fs._contexto(4, 300)
            hist = ctx[2]
            self.assertEqual(hist.n, 240)
            self.assertEqual(hist.cobertura_xg, 0)
            self.assertTrue((hist.t < AHORA).all())
            self.filas[0]["hg"] = 10
            self.filas[1]["hx"] = 20
            nuevo = await fs._contexto(4, 300)
            self.assertEqual(hist.firma(hist.n), nuevo[2].firma(hist.n))
