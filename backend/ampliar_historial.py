"""Amplía temporadas faltantes con un presupuesto de catálogo y partidos."""
import argparse
import asyncio
from pathlib import Path

import artefactos
import entrenar_ligas
import footystats
import modelos_liga
import reloj

PRIORIDAD = (17326,17215,16627,16547,16571,16823,17101,17546,17071,2426,12160,17365,15364,18231)


async def ampliar(paginas, prioridades, informe_path):
    informe = {"catalogo_lecturas":1,"paginas":0,"resultados":[]}
    try:
        ligas = await footystats.listar_ligas()
    except footystats.FootyStatsError as error:
        informe["fallo"] = error.tipo
        artefactos.escribir(informe_path,informe)
        print(informe,flush=True)
        return
    nombres = {"premier league", "championship", "fa cup"}
    informe.update(ligas=len(ligas),temporadas=sum(len(l["temporadas"]) for l in ligas),
                   inglesas=[l["nombre"] for l in ligas if l["pais"]=="England"],
                   objetivo_ingles=[{"pais":l["pais"],"liga":l["nombre"]} for l in ligas if l["nombre"].casefold() in nombres])
    artefactos.escribir(footystats.CACHE_DIR/"catalogo_entrenamiento.json",{"ligas":ligas,"fecha_unix":reloj.ahora()})
    artefactos.escribir(informe_path,informe)
    gasto = entrenar_ligas.Presupuesto(paginas)
    por_id = {l["temporadas"][-1]["id"]:l for l in ligas}
    for sid in prioridades:
        if gasto.usadas >= gasto.maximo:
            break
        liga = por_id.get(sid)
        if not liga:
            continue
        faltantes = [t["id"] for t in reversed(liga["temporadas"]) if not footystats._leer_cache(t["id"],historico=True)]
        fila = dict(id=sid,liga=liga["nombre"],antes=modelos_liga.historial(liga,reloj.ahora(),6000).n,
                    temporadas=len(liga["temporadas"]),faltantes=len(faltantes))
        for temporada in faltantes[:1]:
            try:
                await footystats.historial_temporada(temporada,antes_consulta=gasto.usar)
            except entrenar_ligas.PresupuestoAgotado:
                break
            except footystats.FootyStatsError as error:
                fila["fallo"] = error.tipo
                if error.tipo in {"conexion","limite","credenciales"}:
                    gasto.maximo = gasto.usadas
                break
        fila["despues"] = modelos_liga.historial(liga,reloj.ahora(),6000).n
        informe["resultados"].append(fila)
        informe["paginas"] = gasto.usadas
        artefactos.escribir(informe_path,informe)
        print(fila,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presupuesto",type=int,choices=range(0,31),default=0,metavar="0–30")
    parser.add_argument("--temporada",type=int,action="append")
    parser.add_argument("--reporte",type=Path,default=artefactos.DIRECTORIO/"fase42_proveedor.json")
    args = parser.parse_args()
    asyncio.run(ampliar(args.presupuesto,args.temporada or PRIORIDAD,args.reporte))
