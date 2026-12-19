"""Almacén local de modelos generado únicamente por el comando de entrenamiento."""
import hashlib
from io import BytesIO
from configuracion_segura import DIRECTORIO_PRIVADO
import json
import os
from time import sleep
from pathlib import Path
from tempfile import NamedTemporaryFile

DIRECTORIO = Path(os.environ.get("ALEGIA_MODELOS", Path(__file__).with_name("modelos_locales")))
MANIFIESTO = DIRECTORIO / "activo.json"


def leer(ruta):
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def escribir(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=ruta.parent, delete=False) as archivo:
        temporal = Path(archivo.name)
        archivo.write(json.dumps(datos, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    try:
        for espera in (.025,.075,.15,0):
            try:
                temporal.replace(ruta)
                break
            except PermissionError:
                if os.name != "nt" or not espera:
                    raise
                sleep(espera)
    finally:
        temporal.unlink(missing_ok=True)


def huella(ruta):
    with ruta.open("rb") as archivo:
        return hashlib.file_digest(archivo, "sha256").hexdigest()


def _ruta_confianza():
    return Path(os.environ.get("ALEGIA_REGISTRO_MODELOS",DIRECTORIO_PRIVADO/"modelos_aprobados.json"))


def _clave(ruta):
    raiz = DIRECTORIO.resolve()
    relativo = ruta.resolve(strict=True).relative_to(raiz)
    if ruta.absolute().relative_to(DIRECTORIO.absolute()).as_posix() != relativo.as_posix():
        raise ValueError("Enlace de artefacto no autorizado")
    return relativo.as_posix()


def esperado(ruta):
    clave = _clave(ruta)
    altas = leer(_ruta_confianza())
    return altas.get(clave) or leer(Path(__file__).with_name("modelos_confianza.json")).get(clave)


def aprobar_generado(ruta):
    from filelock import FileLock

    if os.environ.get("ALEGIA_SOLO_INFERENCIA")=="1":
        raise ValueError("El proceso de inferencia no puede aprobar modelos")
    clave = _clave(ruta)
    registro = _ruta_confianza()
    if registro.resolve().is_relative_to(DIRECTORIO.resolve()):
        raise ValueError("El registro de confianza debe estar fuera del almacén de artefactos")
    registro.parent.mkdir(parents=True,exist_ok=True)
    with FileLock(str(registro)+".lock",timeout=10):
        escribir(registro,{**leer(registro),clave:huella(ruta)})


def bytes_verificados(ruta, hash_):
    if not hash_ or esperado(ruta)!=hash_:
        raise ValueError("El artefacto no pertenece al inventario de confianza")
    with ruta.open("rb") as f:
        datos = f.read(128*1024*1024+1)
    if len(datos)>128*1024*1024 or hashlib.sha256(datos).hexdigest()!=hash_:
        raise ValueError("Integridad del modelo inválida")
    return datos


def cargar_joblib(ruta, hash_):
    import joblib

    return joblib.load(BytesIO(bytes_verificados(ruta,hash_)))


def auditar_activos():
    candidatos = list((DIRECTORIO/"ligas").glob("*/activo.json"))
    candidatos += list((DIRECTORIO/"ligas").glob("*/sombra.json"))
    if MANIFIESTO.is_file():
        candidatos.append(MANIFIESTO)
    resultado = {"verificados":0,"rechazados":0}
    for meta in candidatos:
        datos = leer(meta)
        version = datos.get("version","")
        if not isinstance(version,str) or len(version)!=24 or any(c not in "0123456789abcdef" for c in version):
            resultado["rechazados"] += 1
            continue
        ruta = DIRECTORIO/version/"modelo.joblib" if meta==MANIFIESTO else meta.parent/f"{version}.joblib"
        try:
            valida = esperado(ruta)==datos["sha256"]==huella(ruta)
        except (OSError,ValueError,KeyError):
            valida = False
        resultado["verificados" if valida else "rechazados"] += 1
    return resultado


def activo():
    return leer(MANIFIESTO)


def estado():
    entrenamiento = leer(DIRECTORIO / "entrenamiento.json")
    evaluaciones = [leer(ruta) for ruta in DIRECTORIO.glob("*/resultado.json")]
    evaluaciones = sorted((v for v in evaluaciones if v.get("generado")), key=lambda v: v["generado"], reverse=True)
    return {"activo": activo() or None, "entrenamiento": entrenamiento or {"estado": "sin_ejecutar"},
            "evaluaciones": evaluaciones[:12]}
