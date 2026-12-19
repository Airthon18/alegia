"""Configuración privada compartida por el servidor y los comandos de entrenamiento."""
import os
from pathlib import Path

PROYECTO = Path(__file__).resolve().parent.parent
DIRECTORIO_PRIVADO = Path(os.environ.get("LOCALAPPDATA", Path.home()/".local/state"))/"alegIA"


def cargar():
    from dotenv import load_dotenv

    if configurado := os.environ.get("ALEGIA_ENV_FILE"):
        ruta = Path(configurado).expanduser().resolve(strict=True)
        if not ruta.is_file() or ruta.is_relative_to(PROYECTO) or any(p.casefold().startswith("onedrive") for p in ruta.parts):
            raise ValueError("ALEGIA_ENV_FILE requiere un archivo privado fuera del proyecto y OneDrive")
    elif os.environ.get("ALEGIA_ENTORNO") == "produccion":
        return
    else:
        # Compatibilidad para estaciones que todavía no han migrado sus claves.
        ruta = Path(__file__).with_name(".env")
    load_dotenv(ruta, override=False)
