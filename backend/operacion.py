"""Observaciones locales de proveedores y fallos para el panel privado."""
from collections import deque
from time import time

FUENTES = {}
ERRORES = deque(maxlen=50)


def fuente(nombre, estado, cuota=None):
    anterior = FUENTES.get(nombre, {})
    FUENTES[nombre] = {
        "estado": estado, "comprobado_unix": int(time()),
        "actualizado_unix": int(time()) if estado == "ok" else anterior.get("actualizado_unix"),
        "cuota": cuota if cuota is not None else anterior.get("cuota"),
    }
    if estado not in ("ok", "sin_configurar"):
        error(nombre, estado)


def error(origen, categoria):
    ERRORES.appendleft({"origen": origen, "categoria": categoria, "fecha_unix": int(time())})
