from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import arrancar_render


class ArranqueRender(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict("os.environ"))

    def preparar_disco(self):
        for nombre in ("modelos/activo.json","footystats/catalogo_entrenamiento.json",
                       "footystats/predicciones_reales.sqlite3","datos/laliga_es_final.csv"):
            ruta = self.raiz/nombre
            ruta.parent.mkdir(exist_ok=True)
            ruta.write_text("muestra",encoding="utf-8")

    def test_disco_incompleto_no_arranca(self):
        with self.assertRaisesRegex(ValueError, "Falta restaurar"):
            arrancar_render.preparar(self.raiz)
        self.assertFalse((self.raiz/"rate").exists())

    def test_todas_las_rutas_quedan_en_el_mismo_disco(self):
        import os

        self.preparar_disco()
        arrancar_render.preparar(self.raiz)
        for clave in ("ALEGIA_MODELOS","FOOTYSTATS_CACHE","ALEGIA_SEGURIDAD_DB","ALEGIA_REGISTRO_MODELOS","LALIGA_CSV"):
            self.assertTrue(Path(os.environ[clave]).is_relative_to(self.raiz))
        self.assertEqual(os.environ["ALEGIA_ENTORNO"],"produccion")
        self.assertFalse((self.raiz/"rate/seguridad.sqlite3").exists())

    def test_render_no_acepta_ruta_epimera(self):
        self.preparar_disco()
        with patch.object(Path,"read_text",return_value="24 20 0:22 / / rw - overlay overlay rw"):
            with self.assertRaisesRegex(ValueError,"Monta el disco"):
                arrancar_render.preparar(self.raiz,verificar_montaje=True)
