"""Actualiza únicamente las temporadas elegidas y prepara su validación fuera del servidor."""
import argparse
import asyncio
from pathlib import Path

from configuracion_segura import cargar

cargar()

import footystats
import prediccion_fs
import reloj


async def actualizar(temporadas, validar, refrescar=False):
    ligas = await footystats.ligas_cacheadas()
    por_id = {t["id"]: liga for liga in ligas for t in liga["temporadas"]}
    if set(temporadas) - por_id.keys():
        raise ValueError("Todas las temporadas deben pertenecer al catálogo de FootyStats de la cuenta")
    for sid in temporadas:
        ids_liga = [t["id"] for t in por_id[sid]["temporadas"]]
        pos = ids_liga.index(sid)
        ids = ids_liga[max(0, pos - prediccion_fs.HISTORIAL_TEMPORADAS + 1):pos + 1] if validar else [sid]
        datos = [await footystats.historial_temporada(i, forzar=refrescar and i == sid) for i in ids]
        corte = reloj.ahora()
        hist = prediccion_fs._historial_previo(datos, {"id": -1, "t": corte})
        print(f"Temporada {sid} | {hist.n} partidos finalizados disponibles en la muestra")
        if validar:
            val = await prediccion_fs.validacion_liga(ids, hist, con_extra=True, con_en_vivo=True)
            print(f"Validación: {val['estado']} | prueba: {val.get('partidos_prueba', 0)} partidos")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temporada", action="append", type=int, required=True)
    parser.add_argument("--validar", action="store_true")
    parser.add_argument("--refrescar", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(actualizar(list(dict.fromkeys(args.temporada)), args.validar, args.refrescar))
    except footystats.FootyStatsError as error:
        parser.exit(1, f"{error.mensaje}\n")
