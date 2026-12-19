import asyncio
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import app
import artefactos
import db
import proteccion


UID = "00000000-0000-4000-8000-000000000001"


def autorizacion(aal="aal2", exp=None, uid=UID):
    datos = {"sub":uid,"aal":aal,"exp":int(time()+60) if exp is None else exp,
             "session_id":"00000000-0000-4000-8000-000000000002"}
    cuerpo = base64.urlsafe_b64encode(json.dumps(datos).encode()).rstrip(b"=").decode()
    return {"Authorization":"Bearer simulado."+cuerpo+".firma"}


class Seguridad(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        carpeta = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ",{
            "ALEGIA_SEGURIDAD_DB":str(carpeta/"limites.sqlite3"),
            "ALEGIA_REGISTRO_MODELOS":str(carpeta/"confianza.json"),
        }))
        self.carpeta = carpeta

    async def cliente(self):
        return await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app.app),base_url="http://pruebas"))

    async def test_tamano_antes_de_validar_y_sin_content_length(self):
        cliente = await self.cliente()
        async def cuerpo():
            yield b"x"*20000
            yield b"x"*20000
        with patch.object(db,"usuario_desde_token",new_callable=AsyncMock) as validar:
            r = await cliente.post("/chat_ia",content=cuerpo())
            self.assertEqual(r.status_code,413)
            r = await cliente.post("/chat_ia",content=b"x"*40000)
            self.assertEqual(r.status_code,413)
            validar.assert_not_called()

    async def test_rate_limiting_por_ip_compartido_por_instancias(self):
        cliente = await self.cliente()
        with (
            patch.dict("os.environ", {"ALEGIA_LIMITE_IP": "2,20,4"}),
            patch.object(app.reloj, "asegurar", new_callable=AsyncMock),
        ):
            self.assertEqual((await cliente.get("/api/reloj")).status_code,200)
            self.assertEqual((await cliente.get("/api/reloj")).status_code,200)
            r = await cliente.get("/api/reloj",headers={"X-Forwarded-For":"203.0.113.8"})
            self.assertEqual(r.status_code,429)
            self.assertIn("retry-after",r.headers)

    async def test_concurrencia_y_duplicados(self):
        async with proteccion.reservar([],b"misma consulta"):
            with self.assertRaises(proteccion.Limite):
                async with proteccion.reservar([],b"misma consulta"):
                    self.fail("No debería reservarse dos veces")
        async with proteccion.reservar([],b"misma consulta"):
            pass

    async def test_proveedor_por_usuario_y_presupuesto_global(self):
        with patch.dict("os.environ",{"ALEGIA_LIMITE_PROVEEDOR_CLIENTE":"1,1,0","ALEGIA_LIMITE_FOOTYSTATS":"2,2,2"}):
            for u in ("a","a","b","c"):
                contexto = proteccion.usuario_actual.set(u)
                try:
                    if u=="a" and proteccion.resumen()["eventos"].get("admitida:footystats"):
                        with self.assertRaises(proteccion.Limite):
                            async with proteccion.proveedor("footystats"):
                                pass
                    elif u=="c":
                        with self.assertRaises(proteccion.Limite):
                            async with proteccion.proveedor("footystats"):
                                pass
                    else:
                        async with proteccion.proveedor("footystats"):
                            pass
                finally:
                    proteccion.usuario_actual.reset(contexto)

    async def test_administracion_aal2_identidad_expiracion_y_revocacion(self):
        cliente = await self.cliente()
        with patch.object(db,"usuario_desde_token",new=AsyncMock(return_value={"id":UID})), \
             patch.object(db,"es_admin",new=AsyncMock(return_value=True)), \
             patch.object(db,"revocacion_estricta",return_value=True), \
             patch.object(db,"sesion_admin_vigente",new=AsyncMock(return_value=False)) as vigencia, \
             patch.object(artefactos,"auditar_activos",return_value={"verificados":0,"rechazados":0}):
            for token in (autorizacion("aal1"),autorizacion(exp=0),autorizacion(uid="otra-identidad")):
                r = await cliente.get("/api/admin/seguridad",headers=token)
                self.assertEqual(r.status_code,403)
            vigencia.assert_not_awaited()
            alta = await cliente.get("/api/sesion/mfa-administrativa",headers=autorizacion("aal1"))
            self.assertEqual(alta.json(),{"aal2":False})
            self.assertEqual((await cliente.get("/api/admin/seguridad",headers=autorizacion())).status_code,401)
            vigencia.return_value = True
            self.assertEqual((await cliente.get("/api/admin/seguridad",headers=autorizacion())).status_code,200)

    async def test_body_invalido_no_refleja_datos(self):
        cliente = await self.cliente()
        with patch.object(db,"usuario_desde_token",new=AsyncMock(return_value={"id":UID})):
            r = await cliente.post("/chat_ia",json={"mensaje":{"dato":"dato de prueba"}},headers=autorizacion())
        self.assertEqual(r.status_code,422)
        self.assertNotIn("dato de prueba",r.text)

    def test_integridad_con_manifiesto_manipulado(self):
        with patch.object(artefactos,"DIRECTORIO",self.carpeta/"modelos"):
            ruta = artefactos.DIRECTORIO/"modelo.joblib"
            ruta.parent.mkdir()
            ruta.write_bytes(b"muestra inicial")
            artefactos.aprobar_generado(ruta)
            self.assertEqual(artefactos.bytes_verificados(ruta,artefactos.huella(ruta)),b"muestra inicial")
            ruta.write_bytes(b"muestra alterada")
            with self.assertRaises(ValueError):
                artefactos.bytes_verificados(ruta,artefactos.huella(ruta))
