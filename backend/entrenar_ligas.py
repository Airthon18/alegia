"""Entrena ligas fuera del servidor con un presupuesto explícito de páginas."""
import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

from configuracion_segura import cargar
from filelock import FileLock, Timeout
from threadpoolctl import threadpool_limits

cargar()

import artefactos
import footystats
import modelos_liga as ml
import reloj

PRIORIDAD = (17199, 17084, 17210, 17102, 17128, 17127, 16556, 16547, 16905, 16890,
             16544, 16504, 17099, 18081, 16714)


class PresupuestoAgotado(Exception):
    pass


class Presupuesto:
    def __init__(self, cantidad):
        self.maximo = cantidad
        self.usadas = 0

    def usar(self):
        if self.usadas >= self.maximo:
            raise PresupuestoAgotado
        self.usadas += 1


async def catalogo(offline=False):
    if offline:
        return footystats.catalogo_en_disco().get("ligas", [])
    return await footystats.ligas_cacheadas()


async def preparar(liga, presupuesto, refrescar, max_partidos=3000):
    ahora = reloj.ahora()
    hist = ml.historial(liga, ahora, max_partidos)
    antes = presupuesto.usadas
    suficiente = ml.muestra_suficiente(hist) if presupuesto.maximo > presupuesto.usadas else False
    for i, item in enumerate(reversed(liga["temporadas"])):
        if presupuesto.usadas >= presupuesto.maximo:
            break
        # En un lote se consultan solo temporadas faltantes de ligas insuficientes.
        if suficiente and not (refrescar and i == 0):
            break
        copia = footystats._leer_cache(item["id"], historico=True)
        if copia and not (refrescar and i == 0):
            continue
        if copia and not footystats._caducada(copia, ahora):
            continue
        try:
            await footystats.historial_temporada(item["id"], antes_consulta=presupuesto.usar)
        except PresupuestoAgotado:
            break
        except footystats.FootyStatsError as e:
            if e.tipo in ("limite", "conexion", "credenciales"):
                return hist, presupuesto.usadas - antes, e.tipo
            continue
        hist = ml.historial(liga, ahora, max_partidos)
        suficiente = ml.muestra_suficiente(hist)
    return hist, presupuesto.usadas - antes, None


async def ejecutar(liga, presupuesto, refrescar=False, avanzado=False, intentos=9, segundos=180,
                   max_partidos=3000, mercado=None, buscar_cortes=False):
    ruta = ml.carpeta(liga)
    ruta.mkdir(parents=True, exist_ok=True)
    inicio = time.time()

    def informar(fase, porcentaje, **datos):
        artefactos.escribir(ruta / "progreso.json", {"estado": "en_curso", "fase": fase,
                            "porcentaje": porcentaje, "inicio_unix": inicio, **datos})

    try:
        with FileLock(ruta / "entrenamiento.lock", timeout=0):
            try:
                if avanzado:
                    (ruta / "pausa").unlink(missing_ok=True)
                informar("historial", 10)
                hist, usadas, fallo = await preparar(liga, presupuesto, refrescar, max_partidos)
                with threadpool_limits(limits=1):
                    if avanzado:
                        import evaluacion_liga
                        res = evaluacion_liga.evaluar(liga, hist, ruta, intentos, segundos, informar, mercado, buscar_cortes)
                        if res.get("estado") == "evaluado":
                            res = {"estado": "evaluado", "partidos": hist.n, "candidato": res["candidato"]}
                    else:
                        res = ml.entrenar(liga, hist, informar)
                if fallo:
                    res["fuente"] = fallo
                res["consultas_partidos"] = usadas
            except Exception as error:
                import logging
                logging.getLogger(__name__).exception("Falló la ejecución de %s", ml.id_liga(liga))
                res = {"estado": "error", "motivo": type(error).__name__}
            ultimo_avance = artefactos.leer(ruta / "progreso.json").get("porcentaje", 0)
            porcentaje = ultimo_avance if res["estado"] == "pausado" else 100
            res.update({"porcentaje": porcentaje, "inicio_unix": inicio, "fin_unix": time.time()})
            artefactos.escribir(ruta / "progreso.json", res)
            return res
    except Timeout:
        return {"estado": "ocupada"}


async def main(args):
    ligas = await catalogo(args.solo_cache)
    if not ligas:
        raise ValueError("No hay catálogo almacenado. Actualiza el catálogo de FootyStats una vez.")
    if args.temporada:
        solicitadas = set(args.temporada)
        catalogadas = {t["id"] for l in ligas for t in l["temporadas"]}
        if solicitadas - catalogadas:
            raise ValueError("La competición no pertenece al catálogo disponible.")
        ligas = [l for l in ligas if any(t["id"] in solicitadas for t in l["temporadas"])]
    if args.activas_pendientes:
        ligas = [l for l in ligas if ml.manifiesto(l) and not
                 artefactos.leer(ml.carpeta(l) / "avanzado.json").get("artefacto")]
        prioridad = {sid: i for i, sid in enumerate(PRIORIDAD)}
        ligas.sort(key=lambda l: min((prioridad.get(t["id"], len(PRIORIDAD)) for t in l["temporadas"])))
    presupuesto = Presupuesto(0 if args.solo_cache else args.presupuesto)
    resultados = []
    for liga in ligas:
        avance = await ejecutar(liga, presupuesto, refrescar=len(args.temporada or []) == 1,
                                avanzado=args.avanzado, intentos=args.intentos, segundos=args.segundos,
                                max_partidos=args.max_partidos if args.avanzado else 3000, mercado=args.mercado,
                                buscar_cortes=args.buscar_cortes)
        res = {"pais": liga["pais"], "liga": liga["nombre"], **avance, "activo": ml.estado(liga)["activo"]}
        print(f"{res['pais']} · {res['liga']}: {res['estado']} ({res.get('partidos', 0)} partidos)", flush=True)
        resultados.append(res)
        if args.reporte:
            artefactos.escribir(args.reporte, {"fecha": datetime.now(timezone.utc).isoformat(),
                "consultas_partidos": presupuesto.usadas, "resultados": resultados})
        if avance.get("fuente") in ("limite", "conexion", "credenciales"):
            presupuesto.maximo = presupuesto.usadas
    if args.reporte and not resultados:
        artefactos.escribir(args.reporte, {"fecha": datetime.now(timezone.utc).isoformat(),
                                          "consultas_partidos": presupuesto.usadas, "resultados": resultados})
    return int(any(r["estado"] in ("error", "ocupada") for r in resultados))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temporada", type=int, action="append", help="Un ID de temporada por competición, repetible")
    parser.add_argument("--presupuesto", type=int, choices=range(0, 31), default=0, metavar="0–30")
    parser.add_argument("--solo-cache", action="store_true")
    parser.add_argument("--avanzado", action="store_true")
    parser.add_argument("--activas-pendientes", action="store_true", help="Prioriza y evalúa las ligas activas sin artefacto avanzado")
    parser.add_argument("--buscar-cortes", action="store_true", help="Ajusta ventanas por elegibilidad, conservando los mínimos")
    parser.add_argument("--intentos", type=int, choices=range(0,10), default=9, metavar="0–9")
    parser.add_argument("--segundos", type=int, choices=range(30,901), default=180, metavar="30–900")
    parser.add_argument("--max-partidos",type=int,choices=range(3000,6001),default=3000,metavar="3000–6000")
    parser.add_argument("--mercado",choices=("ambos_marcan","doble_1x","doble_x2","doble_12","marcador_exacto",
        "corners","corners_local","corners_visitante","tarjetas","tarjetas_local","tarjetas_visitante","tiros","tiros_puerta",
        "resultado_1t","goles_1t","goles_2t",*(f"goles_{l}" for l in (.5,1.5,2.5,3.5,4.5))))
    parser.add_argument("--reporte", type=Path)
    try:
        args = parser.parse_args()
        if args.activas_pendientes:
            args.avanzado = True
        sys.exit(asyncio.run(main(args)))
    except (ValueError, footystats.FootyStatsError) as error:
        parser.exit(1, f"{error}\n")
