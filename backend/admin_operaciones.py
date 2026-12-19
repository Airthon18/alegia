"""Ejecuta tareas administrativas predefinidas fuera del proceso web."""
import asyncio
import subprocess
import sys
import time
from pathlib import Path

import operacion
import artefactos

DIRECTORIO = Path(__file__).resolve().parent
estado = {"estado": "sin_ejecutar"}
_tarea = None


def iniciar_ciclo_local():
    import os
    from ciclo_predictivo import estado_ciclo

    if estado_ciclo()["estado"].get("activo"):
        return
    salida = artefactos.DIRECTORIO
    salida.mkdir(parents=True,exist_ok=True)
    with (salida/"ciclo.log").open("ab") as log:
        return subprocess.Popen([sys.executable,"-B",str(DIRECTORIO/"ciclo_predictivo.py"),"--periodico"],
                         stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                         creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)


def iniciar(accion, temporada, mercado=None):
    global _tarea, estado
    if _tarea is not None and not _tarea.done():
        return False
    estado = {"estado": "en_curso", "accion": accion, "temporada": temporada, "mercado": mercado, "inicio_unix": int(time.time())}
    _tarea = asyncio.create_task(_ejecutar(accion, temporada, mercado))
    return True


async def _ejecutar(accion, temporada, mercado=None):
    global estado
    comandos = {
        "entrenar": ["model.py"],
        "entrenar_liga": ["entrenar_ligas.py", "--temporada", str(temporada), "--presupuesto", "6"],
        "evaluar_avanzado": ["entrenar_ligas.py", "--temporada", str(temporada), "--avanzado", "--presupuesto", "0"],
        "ciclo_predictivo": ["ciclo_predictivo.py"],
        "evaluar": ["model.py", "--evaluar"],
        "evaluar_lstm": ["model.py", "--evaluar", "--lstm"],
        "actualizar": ["actualizar_historial.py", "--temporada", str(temporada), "--validar", "--refrescar"],
    }
    resultado = "error"
    try:
        script, *args = comandos[accion]
        if mercado:
            args.extend(("--mercado",mercado))
        ejecucion = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-B", str(DIRECTORIO / script), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=3600, check=False,
        )
        resultado = "listo" if ejecucion.returncode == 0 else "error"
    except (OSError, subprocess.TimeoutExpired):
        operacion.error("Administración", "No se pudo completar la operación")
    finally:
        estado = {**estado, "estado": resultado, "fin_unix": int(time.time())}
        if resultado == "error":
            operacion.error("Administración", f"Falló {accion}")
