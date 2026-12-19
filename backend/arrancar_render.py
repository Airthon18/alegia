"""Entrada de Render. Configura las rutas persistentes antes de importar FastAPI."""
import argparse
import os
from pathlib import Path
import re


def preparar(raiz, verificar_montaje=False):
    raiz = raiz.resolve(strict=True)
    if not raiz.is_dir():
        raise ValueError("El estado de Render debe ser un directorio.")
    if verificar_montaje:
        montajes = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
        puntos = {re.sub(r"\\([0-7]{3})", lambda m:chr(int(m[1],8)), linea.split()[4]) for linea in montajes}
        if str(raiz) not in puntos:
            raise ValueError("Monta el disco persistente en ALEGIA_RENDER_DISCO antes de iniciar.")

    rutas = {
        "ALEGIA_MODELOS": raiz/"modelos",
        "FOOTYSTATS_CACHE": raiz/"footystats",
        "ALEGIA_REGISTRO_MODELOS": raiz/"confianza/modelos_aprobados.json",
        "ALEGIA_SEGURIDAD_DB": raiz/"rate/seguridad.sqlite3",
        "LALIGA_CSV": raiz/"datos/laliga_es_final.csv",
    }
    obligatorios = (
        rutas["ALEGIA_MODELOS"]/"activo.json",
        rutas["FOOTYSTATS_CACHE"]/"catalogo_entrenamiento.json",
        rutas["FOOTYSTATS_CACHE"]/"predicciones_reales.sqlite3",
        rutas["LALIGA_CSV"],
    )
    for archivo in obligatorios:
        if not archivo.is_file() or not archivo.stat().st_size:
            raise ValueError(f"Falta restaurar {archivo.relative_to(raiz)} en el disco.")
    for destino in (*rutas.values(), *obligatorios):
        if not destino.resolve().is_relative_to(raiz):
            raise ValueError("Una ruta persistente sale del disco de alegIA.")
    for variable in ("ALEGIA_REGISTRO_MODELOS","ALEGIA_SEGURIDAD_DB"):
        rutas[variable].parent.mkdir(exist_ok=True)
    os.environ.update({k:str(v) for k,v in rutas.items()})
    os.environ["ALEGIA_ENTORNO"] = "produccion"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verificar", action="store_true", help="Comprueba el disco y las huellas. Omite el servidor y la red.")
    args = parser.parse_args()
    try:
        preparar(Path(os.environ.get("ALEGIA_RENDER_DISCO","/var/data")), os.environ.get("RENDER")=="true")
    except (OSError,ValueError) as error:
        parser.exit(1, f"{error}\n")

    if args.verificar:
        import artefactos

        revision = artefactos.auditar_activos()
        print(revision)
        return int(revision["rechazados"]>0 or revision["verificados"]<2)

    import uvicorn

    uvicorn.run("app:app",host="0.0.0.0",port=int(os.environ.get("PORT","10000")),
                workers=1,limit_concurrency=40,access_log=False,timeout_graceful_shutdown=20,
                proxy_headers=True,forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS","127.0.0.1"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
