"""Verifica la entrega pública contra el inventario local, sin usar red."""
import argparse
import hashlib
from pathlib import Path
import re

RAIZ = Path(__file__).resolve().parents[2]
INVENTARIO = Path(__file__).with_name("dist.sha256")
TIPOS = {".js", ".css", ".html", ".ico", ".svg", ".txt"}
PRIVADO = re.compile(rb"\bsb_secret_[A-Za-z0-9_-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}")
INDICADOR = "0330733f4fb5a7f261a2cb0db5f17087dbf5f595913ca92a3eeaf8c3ce27f2ad"


def verificar(dist):
    esperado = {}
    for linea in INVENTARIO.read_text(encoding="utf-8").splitlines():
        huella, nombre = linea.split("  ", 1)
        if nombre in esperado or not re.fullmatch(r"[0-9a-f]{64}", huella):
            raise ValueError("Manifiesto inválido.")
        esperado[nombre] = huella
    actual = {}
    for ruta in dist.rglob("*"):
        nombre = ruta.relative_to(dist).as_posix()
        if ruta.is_symlink() or ruta.is_junction():
            raise ValueError(f"Enlace no permitido: {nombre}")
        if ruta.is_dir():
            continue
        if nombre != ".htaccess" and ruta.suffix not in TIPOS:
            raise ValueError(f"Tipo de archivo no permitido: {nombre}")
        datos = ruta.read_bytes()
        if PRIVADO.search(datos) or any(
            hashlib.sha256(m[0]).hexdigest() == INDICADOR
            for m in re.finditer(rb"[A-Za-z0-9+/=_-]{130,}", datos)
        ):
            raise ValueError(f"Indicador privado o sospechoso: {nombre}")
        actual[nombre] = hashlib.sha256(datos).hexdigest()
    if actual != esperado:
        raise ValueError("El contenido de dist difiere del manifiesto de entrega.")
    cabeceras = (dist / ".htaccess").read_text(encoding="utf-8")
    csp = re.search(r'Header always set Content-Security-Policy "([^"]+)"', cabeceras)
    if not csp or "frame-ancestors 'none'" not in csp[1]:
        raise ValueError("Falta la protección contra enmarcado.")
    conexion = re.search(r"(?:^|; )connect-src ([^;]+)", csp[1])
    if not conexion:
        raise ValueError("Falta connect-src.")
    origenes = conexion[1].split()[1:]
    if len(origenes) != 2 or not all(x.startswith("https://") for x in origenes) or any(
        "localhost" in x or "127.0.0.1" in x for x in origenes
    ):
        raise ValueError("Orígenes de producción no válidos.")
    return len(actual)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", nargs="?", type=Path, default=RAIZ / "dist")
    try:
        total = verificar(parser.parse_args().dist)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{total} archivos de producción verificados.")
