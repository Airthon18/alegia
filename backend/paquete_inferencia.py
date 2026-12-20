"""Exporta activos aprobados e instala en build una instantánea privada para inferencia."""
import argparse
import hashlib
import json
import logging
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
ORIGEN_SUPABASE = re.compile(r"https://[a-z0-9]{20}\.supabase\.co")
OBJETO_VERSIONADO = re.compile(r"render-free-[0-9a-f]{16}\.zip")
LIMITE = 96 * 1024 ** 2
RUTA = re.compile(
    r"activo\.json|[a-f0-9]{24}/modelo\.joblib|ligas/[a-f0-9]{24}/"
    r"(?:activo\.json|[a-f0-9]{24}\.joblib|mercados/(?:[a-z0-9_]+_activo\.json|"
    r"[a-z0-9_]+-[a-f0-9]{24}\.joblib))"
)


class ErrorInstantanea(ValueError):
    """Diagnóstico de instalación seguro para los logs del build."""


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
            raise ErrorInstantanea("Manifiesto de modelo inválido.")
        if meta == manifiestos[0]:
            if datos.get("lstm_integrado"):
                raise ErrorInstantanea("El modelo general activo requiere TensorFlow. Usa un activo CPU ya aprobado.")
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
                    raise ErrorInstantanea("Hay un activo sin aprobación.")
                with modelo.open("rb") as fichero:
                    binario = fichero.read(LIMITE - volumen + 1)
                if hashlib.sha256(binario).hexdigest() != sha:
                    raise ErrorInstantanea("Cambió la huella de un activo.")
                for entrada, datos in ((meta.relative_to(raiz).as_posix(), contenido), (nombre, binario)):
                    volumen += len(datos)
                    if not RUTA.fullmatch(entrada) or volumen > LIMITE:
                        raise ErrorInstantanea("La instantánea excede los límites del perfil de inferencia.")
                    paquete.writestr(zipfile.ZipInfo(entrada), datos, compress_type=zipfile.ZIP_DEFLATED)
                activos_verificados += 1
        with salida.open("xb") as archivo_final, archivo.open("rb") as origen:
            shutil.copyfileobj(origen, archivo_final)
    print(f"Activos exportados: {activos_verificados}. SHA-256: {huella(salida)}")


def descargar(url, salida, *, cabeceras=None):
    import httpx

    # HTTPX puede incluir la URL firmada en sus logs INFO.
    for nombre in ("httpx", "httpcore"):
        logging.getLogger(nombre).setLevel(logging.WARNING)
    try:
        destino = httpx.URL(url.strip())
    except httpx.InvalidURL:
        raise ErrorInstantanea("ALEGIA_MODELOS_URL no tiene un formato válido.") from None
    if destino.scheme != "https" or not destino.host or destino.userinfo or destino.fragment:
        raise ErrorInstantanea("La descarga requiere una URL HTTPS directa, sin credenciales ni fragmento.")
    try:
        with httpx.stream("GET", destino, headers=cabeceras, follow_redirects=False, timeout=30) as respuesta:
            codigo = respuesta.status_code
            if 300 <= codigo < 400:
                raise ErrorInstantanea(f"La descarga respondió con una redirección (HTTP {codigo}).")
            if codigo != 200:
                causa = {
                    400: "solicitud rechazada; revisa el nombre del objeto y la configuración de Storage" if cabeceras
                         else "revisa la vigencia y el formato de la URL firmada",
                    401: "credencial o firma no aceptada",
                    402: "Storage restringido; comprueba el estado de la cuota del proyecto",
                    403: "acceso denegado; comprueba los permisos de lectura del objeto privado",
                    404: "objeto no encontrado o inaccesible en el proyecto configurado",
                    429: "límite de solicitudes alcanzado",
                }.get(codigo, "respuesta inesperada del servidor de descarga")
                raise ErrorInstantanea(f"No se pudo descargar el ZIP (HTTP {codigo}): {causa}.")
            with salida.open("wb") as archivo:
                for bloque in respuesta.iter_bytes(64 * 1024):
                    if archivo.tell() + len(bloque) > LIMITE:
                        raise ErrorInstantanea("La descarga excede el límite permitido.")
                    archivo.write(bloque)
    except httpx.RequestError as error:
        raise ErrorInstantanea(f"No se pudo completar la descarga HTTPS ({type(error).__name__}).") from None


def descargar_privado(objeto, salida):
    if not OBJETO_VERSIONADO.fullmatch(objeto):
        raise ErrorInstantanea("ALEGIA_MODELOS_OBJETO debe ser un nombre ZIP versionado de alegia-modelos.")
    origen = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    clave = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
    if not ORIGEN_SUPABASE.fullmatch(origen) or not clave.startswith(("eyJ", "sb_secret_")):
        raise ErrorInstantanea("Configura SUPABASE_URL y SUPABASE_SERVICE_KEY para descargar el objeto privado.")
    cabeceras = {"apikey": clave}
    if clave.startswith("eyJ"):
        cabeceras["Authorization"] = f"Bearer {clave}"
    descargar(f"{origen}/storage/v1/object/authenticated/alegia-modelos/{objeto}", salida, cabeceras=cabeceras)


def instalar(url, sha, destino=DESTINO, *, objeto=""):
    url = url.strip()
    objeto = objeto.strip()
    sha = sha.strip().lower()
    if bool(url) == bool(objeto):
        raise ErrorInstantanea("Configura ALEGIA_MODELOS_OBJETO o ALEGIA_MODELOS_URL, exactamente una.")
    if not HUELLA.fullmatch(sha):
        raise ErrorInstantanea("Configura la huella SHA-256 del ZIP exportado.")
    if destino.exists():
        raise ErrorInstantanea("La instalación requiere un directorio nuevo.")
    with TemporaryDirectory(dir=destino.parent) as temporal:
        raiz = Path(temporal)
        archivo = raiz / "modelos.zip"
        print("Descarga de modelos: " + ("objeto privado de Supabase." if objeto else "URL HTTPS directa."), flush=True)
        if objeto:
            descargar_privado(objeto, archivo)
        else:
            descargar(url, archivo)
        print(f"Descarga completa: {archivo.stat().st_size} bytes. Verificando SHA-256.", flush=True)
        if huella(archivo) != sha:
            raise ErrorInstantanea("La instantánea no coincide con la huella configurada.")
        print("SHA-256 del ZIP correcto. Verificando manifiestos y activos.", flush=True)
        modelos = raiz / "instantanea"
        modelos.mkdir()
        with zipfile.ZipFile(archivo) as paquete:
            entradas = paquete.infolist()
            nombres = {e.filename for e in entradas}
            if (len(nombres) != len(entradas) or len(entradas) > 600
                    or sum(e.file_size for e in entradas) > LIMITE
                    or any(not RUTA.fullmatch(e.filename) for e in entradas)):
                raise ErrorInstantanea("La instantánea contiene entradas no permitidas.")
            paquete.extractall(modelos)
        confianza = {}
        esperados = set()
        for meta, _, modelo, firma in activos(modelos):
            if huella(modelo) != firma:
                raise ErrorInstantanea("La huella de un modelo no coincide con su manifiesto.")
            clave = modelo.relative_to(modelos).as_posix()
            confianza[clave] = firma
            esperados.update((clave, meta.relative_to(modelos).as_posix()))
        if nombres != esperados:
            raise ErrorInstantanea("La instantánea incluye archivos que no corresponden a un activo.")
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
            instalar(os.getenv("ALEGIA_MODELOS_URL", ""), os.getenv("ALEGIA_MODELOS_SHA256", ""),
                     objeto=os.getenv("ALEGIA_MODELOS_OBJETO", ""))
    except ErrorInstantanea as error:
        parser.exit(1, f"No se pudo preparar la instantánea. {error}\n")
    except zipfile.BadZipFile:
        parser.exit(1, "No se pudo preparar la instantánea. El ZIP está dañado o no es un ZIP.\n")
    except (ValueError, TypeError):
        parser.exit(1, "No se pudo preparar la instantánea. Un manifiesto tiene un formato inválido.\n")
    except OSError as error:
        parser.exit(1, f"No se pudo preparar la instantánea. Error de archivo ({type(error).__name__}).\n")
    except Exception as error:
        # Evita volcar URLs firmadas o detalles del proveedor de almacenamiento.
        parser.exit(1, f"No se pudo preparar la instantánea ({type(error).__name__}).\n")


if __name__ == "__main__":
    main()
