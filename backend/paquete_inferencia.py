"""Exporta activos aprobados e instala en build una instantánea privada para inferencia."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import zipfile

from configuracion_segura import DIRECTORIO_PRIVADO

DESTINO = Path(__file__).resolve().parent.parent / ".alegia-inferencia"
VERSION = re.compile(r"[0-9a-f]{24}")
HUELLA = re.compile(r"[0-9a-f]{64}")
LIMITE = 96 * 1024 ** 2
RUTA = re.compile(
    r"activo\.json|[a-f0-9]{24}/modelo\.joblib|ligas/[a-f0-9]{24}/"
    r"(?:activo\.json|[a-f0-9]{24}\.joblib|mercados/(?:[a-z0-9_]+_activo\.json|"
    r"[a-z0-9_]+-[a-f0-9]{24}\.joblib))"
)


def huella(ruta):
    with ruta.open("rb") as archivo:
        return hashlib.file_digest(archivo, "sha256").hexdigest()


def activos(raiz):
    manifiestos = [raiz / "activo.json", *sorted(raiz.glob("ligas/*/activo.json"))]
    manifiestos += sorted(raiz.glob("ligas/*/mercados/*_activo.json"))
    for meta in manifiestos:
        contenido = meta.read_bytes()
        datos = json.loads(contenido)
        version, sha = datos.get("version", ""), datos.get("sha256", "")
        if not VERSION.fullmatch(version) or not HUELLA.fullmatch(sha):
            raise ValueError("Manifiesto de modelo inválido.")
        if meta == manifiestos[0]:
            if datos.get("lstm_integrado"):
                raise ValueError("El modelo general activo requiere TensorFlow. Usa un activo CPU ya aprobado.")
            modelo = raiz / version / "modelo.joblib"
        elif meta.parent.name == "mercados":
            modelo = meta.with_name(f"{meta.stem.removesuffix('_activo')}-{version}.joblib")
        else:
            modelo = meta.with_name(version + ".joblib")
        yield meta, contenido, modelo, sha


def exportar(raiz, registro, salida):
    raiz = raiz.resolve(strict=True)
    confianza = json.loads(Path(__file__).with_name("modelos_confianza.json").read_bytes())
    if registro.is_file():
        confianza.update(json.loads(registro.read_bytes()))
    with TemporaryDirectory(dir=salida.parent) as temporal:
        archivo = Path(temporal) / "modelos.zip"
        activos_verificados = 0
        volumen = 0
        with zipfile.ZipFile(archivo, "w", zipfile.ZIP_DEFLATED) as paquete:
            for meta, contenido, modelo, sha in activos(raiz):
                nombre = modelo.relative_to(raiz).as_posix()
                if (confianza.get(nombre) != sha or modelo.resolve().relative_to(raiz).as_posix() != nombre
                        or meta.resolve() != meta):
                    raise ValueError("Hay un activo sin aprobación.")
                with modelo.open("rb") as fichero:
                    binario = fichero.read(LIMITE - volumen + 1)
                if hashlib.sha256(binario).hexdigest() != sha:
                    raise ValueError("Cambió la huella de un activo.")
                for entrada, datos in ((meta.relative_to(raiz).as_posix(), contenido), (nombre, binario)):
                    volumen += len(datos)
                    if not RUTA.fullmatch(entrada) or volumen > LIMITE:
                        raise ValueError("La instantánea excede los límites del perfil de inferencia.")
                    paquete.writestr(zipfile.ZipInfo(entrada), datos, compress_type=zipfile.ZIP_DEFLATED)
                activos_verificados += 1
        with salida.open("xb") as archivo_final, archivo.open("rb") as origen:
            shutil.copyfileobj(origen, archivo_final)
    print(f"Activos exportados: {activos_verificados}. SHA-256: {huella(salida)}")


def descargar(url, salida):
    import httpx

    destino = httpx.URL(url)
    if destino.scheme != "https" or not destino.host or destino.userinfo:
        raise ValueError("La instantánea requiere una URL HTTPS privada sin usuario en la URL.")
    with httpx.stream("GET", destino, follow_redirects=False, timeout=30) as respuesta:
        if respuesta.status_code != 200:
            raise ValueError("La descarga no devolvió HTTPS 200 directo.")
        with salida.open("wb") as archivo:
            for bloque in respuesta.iter_bytes(64 * 1024):
                if archivo.tell() + len(bloque) > LIMITE:
                    raise ValueError("La descarga excede el límite permitido.")
                archivo.write(bloque)


def instalar(url, sha, destino=DESTINO):
    if not HUELLA.fullmatch(sha):
        raise ValueError("Configura la huella SHA-256 del ZIP exportado.")
    if destino.exists():
        raise ValueError("La instalación requiere un directorio nuevo.")
    with TemporaryDirectory(dir=destino.parent) as temporal:
        raiz = Path(temporal)
        archivo = raiz / "modelos.zip"
        descargar(url, archivo)
        if huella(archivo) != sha:
            raise ValueError("La instantánea no coincide con la huella configurada.")
        modelos = raiz / "instantanea"
        modelos.mkdir()
        with zipfile.ZipFile(archivo) as paquete:
            entradas = paquete.infolist()
            nombres = {e.filename for e in entradas}
            if (len(nombres) != len(entradas) or len(entradas) > 600
                    or sum(e.file_size for e in entradas) > LIMITE
                    or any(not RUTA.fullmatch(e.filename) for e in entradas)):
                raise ValueError("La instantánea contiene entradas no permitidas.")
            paquete.extractall(modelos)
        confianza = {}
        esperados = set()
        for meta, _, modelo, firma in activos(modelos):
            if huella(modelo) != firma:
                raise ValueError("La huella de un modelo no coincide con su manifiesto.")
            clave = modelo.relative_to(modelos).as_posix()
            confianza[clave] = firma
            esperados.update((clave, meta.relative_to(modelos).as_posix()))
        if nombres != esperados:
            raise ValueError("La instantánea incluye archivos que no corresponden a un activo.")
        (modelos / "confianza.json").write_text(json.dumps(confianza), encoding="utf-8")
        modelos.rename(destino)
    print(f"Instantánea de inferencia instalada. Activos: {len(confianza)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    acciones = parser.add_subparsers(dest="accion", required=True)
    preparar = acciones.add_parser("exportar")
    preparar.add_argument("--modelos", type=Path, required=True)
    preparar.add_argument("--registro", type=Path, default=DIRECTORIO_PRIVADO / "modelos_aprobados.json")
    preparar.add_argument("--salida", type=Path, required=True)
    acciones.add_parser("instalar")
    args = parser.parse_args()
    try:
        if args.accion == "exportar":
            exportar(args.modelos, args.registro, args.salida)
        else:
            instalar(os.getenv("ALEGIA_MODELOS_URL", ""), os.getenv("ALEGIA_MODELOS_SHA256", ""))
    except (OSError, ValueError, TypeError, zipfile.BadZipFile):
        parser.exit(1, "No se pudo preparar la instantánea. Comprueba su origen, manifiestos, permisos y huellas.\n")
    except Exception as error:
        # Evita volcar URLs firmadas o detalles del proveedor de almacenamiento.
        parser.exit(1, f"No se pudo preparar la instantánea ({type(error).__name__}).\n")


if __name__ == "__main__":
    main()
