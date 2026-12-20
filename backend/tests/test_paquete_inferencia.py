from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import arrancar_render
import paquete_inferencia


class PaqueteInferencia(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.version = "a" * 24
        self.modelo = f"{self.version}/modelo.joblib"
        self.paquete = self.raiz / "modelos.zip"
        self.instalado = self.raiz / "instalado"
        self.binario = b"prueba de integridad"
        self.firma = hashlib.sha256(self.binario).hexdigest()
        self.manifiesto = {"version": self.version, "sha256": self.firma}
        self.enterContext(patch.object(paquete_inferencia, "descargar",
                                       side_effect=lambda _, destino: copyfile(self.paquete, destino)))

    def crear_zip(self, binario=None, extra=None):
        with ZipFile(self.paquete, "w") as archivo:
            archivo.writestr("activo.json", json.dumps(self.manifiesto))
            archivo.writestr(self.modelo, self.binario if binario is None else binario)
            if extra:
                archivo.writestr(extra, b"no debe instalarse")
        return paquete_inferencia.huella(self.paquete)

    def test_instala_solo_activos_fijados_y_prepara_estado_temporal(self):
        with redirect_stdout(StringIO()):
            paquete_inferencia.instalar("https://ejemplo.test/modelos", self.crear_zip(), self.instalado)
        registro = self.instalado / "confianza.json"
        self.assertEqual(json.loads(registro.read_bytes()), {self.modelo: self.firma})
        with patch.dict("os.environ", {"ALEGIA_CICLO_AUTOARRANQUE": "1"}):
            arrancar_render.preparar_inferencia(self.instalado, self.raiz / "temporal")
            import os

            self.assertEqual(os.environ["ALEGIA_CICLO_AUTOARRANQUE"], "0")
            self.assertEqual(os.environ["ALEGIA_SOLO_INFERENCIA"], "1")
            self.assertEqual(Path(os.environ["ALEGIA_SEGURIDAD_DB"]).parent, self.raiz / "temporal")

    def test_rechaza_sha_distinta_al_configurado(self):
        self.crear_zip()
        with self.assertRaisesRegex(ValueError, "no coincide con la huella configurada"):
            paquete_inferencia.instalar("https://ejemplo.test/modelos", "f" * 64, self.instalado)
        self.assertFalse(self.instalado.exists())

    def test_rechaza_archivos_ajenos_y_rutas_fuera(self):
        for nombre in ("../afuera", "historial.sqlite3", "ligas/" + "b" * 24 + "/sombra.json"):
            with self.subTest(nombre=nombre), self.assertRaisesRegex(ValueError, "no permitidas"):
                paquete_inferencia.instalar("https://ejemplo.test/modelos", self.crear_zip(extra=nombre), self.instalado)
        self.assertFalse(self.instalado.exists())

    def test_rechaza_modelo_cambiado_tras_crear_manifiesto(self):
        with self.assertRaisesRegex(ValueError, "no coincide con su manifiesto"):
            paquete_inferencia.instalar("https://ejemplo.test/modelos", self.crear_zip(binario=b"otro"), self.instalado)
        self.assertFalse(self.instalado.exists())

    def test_exporta_exclusivamente_un_modelo_previamente_aprobado(self):
        modelos = self.raiz / "origen"
        archivo = modelos / self.modelo
        archivo.parent.mkdir(parents=True)
        archivo.write_bytes(self.binario)
        (modelos / "activo.json").write_text(json.dumps(self.manifiesto), encoding="utf-8")
        registro = self.raiz / "aprobados.json"
        with self.assertRaisesRegex(ValueError, "sin aprobación"):
            paquete_inferencia.exportar(modelos, registro, self.paquete)
        registro.write_text(json.dumps({self.modelo: self.firma}), encoding="utf-8")
        with redirect_stdout(StringIO()):
            paquete_inferencia.exportar(modelos, registro, self.paquete)
        with ZipFile(self.paquete) as z:
            self.assertEqual(set(z.namelist()), {"activo.json", self.modelo})


class DescargaPrivada(unittest.TestCase):
    def test_envia_la_clave_solo_al_objeto_privado_del_proyecto(self):
        origen = "https://abcdefghijklmnopqrst.supabase.co"
        nombre = "render-free-" + "a" * 16 + ".zip"
        clave = "eyJ.token.simulado"
        with patch.dict("os.environ", {"SUPABASE_URL": origen, "SUPABASE_SERVICE_KEY": clave}):
            with patch.object(paquete_inferencia, "descargar") as descargar:
                paquete_inferencia.descargar_privado(nombre, Path("zip"))
                descargar.assert_called_once_with(
                    f"{origen}/storage/v1/object/authenticated/alegia-modelos/{nombre}",
                    Path("zip"),
                    cabeceras={"apikey": clave, "Authorization": f"Bearer {clave}"},
                )

    def test_rechaza_otro_origen_antes_de_enviar_la_clave(self):
        for origen in ("https://otro.test", "https://abcdefghijklmnopqrst.supabase.co.otro.test",
                       "https://abcdefghijklmnopqrst.supabase.co@otro.test"):
            with self.subTest(origen=origen), patch.dict(
                "os.environ", {"SUPABASE_URL": origen, "SUPABASE_SERVICE_KEY": "sb_secret_simulada"}
            ), patch.object(paquete_inferencia, "descargar") as descargar:
                with self.assertRaisesRegex(ValueError, "Configura SUPABASE_URL"):
                    paquete_inferencia.descargar_privado("render-free-" + "a" * 16 + ".zip", Path("zip"))
                descargar.assert_not_called()

    def test_fallo_de_firma_se_distingue_sin_imprimir_el_token(self):
        from contextlib import nullcontext

        import httpx

        url = "https://ejemplo.test/storage/modelos.zip?token=token-simulado"
        with patch.object(httpx, "stream", return_value=nullcontext(httpx.Response(400))) as stream:
            with self.assertRaisesRegex(ValueError, "HTTP 400.*vigencia") as fallo:
                paquete_inferencia.descargar(url, Path("zip"))
            self.assertNotIn("token-simulado", str(fallo.exception))
            self.assertIs(stream.call_args.kwargs["follow_redirects"], False)

    def test_exige_elegir_un_solo_modo_de_descarga(self):
        with self.assertRaisesRegex(ValueError, "exactamente una"):
            paquete_inferencia.instalar("https://ejemplo.test/modelos", "a" * 64, objeto="cualquiera")
