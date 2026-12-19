"""Liquidación y actualización incremental. Invocar periódicamente fuera de uvicorn."""
import argparse
import asyncio
from datetime import datetime, timedelta
import logging
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
from filelock import FileLock, Timeout
import artefactos

from configuracion_segura import cargar

cargar()

import entrenar_ligas
import footystats
import modelos_liga
import reloj
import seguimiento
import prediccion_fs
import mercados_liga
from estados_partido import LIMA

log = logging.getLogger(__name__)


def configuracion():
    return {"intervalo": 3600, "presupuesto": 6, "presupuesto_diario": 36, **artefactos.leer(artefactos.DIRECTORIO / "ciclo_config.json")}


def estado_ciclo():
    ruta = artefactos.DIRECTORIO
    estado = artefactos.leer(ruta / "ciclo_estado.json")
    ruta.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(ruta / "ciclo.lock", timeout=0):
            estado["activo"] = False
    except Timeout:
        estado["activo"] = True
    return {"estado": estado, "configuracion": configuracion()}


def solicitar_parada():
    estado = estado_ciclo()["estado"]
    if estado.get("activo") and estado.get("instancia"):
        artefactos.escribir(artefactos.DIRECTORIO / "ciclo_parada.json", {"instancia": estado["instancia"]})


async def cartelera(catalogo, ahora, presupuesto):
    activas = {t["id"]: l for l in catalogo if modelos_liga.manifiesto(l) for t in l["temporadas"]}
    partidos = {}
    locales = {}
    for sid in {l["temporadas"][-1]["id"] for l in activas.values()}:
        copia = footystats._leer_cache(sid, historico=True)
        if copia:
            locales[sid] = copia
            for p in copia["partidos"]:
                if p["s"] == "incomplete" and ahora < p["t"] <= ahora+48*3600:
                    partidos[(sid, p["id"])] = p
    incidencia = None
    for dia in (0, 1) if presupuesto.maximo else ():
        fecha = datetime.fromtimestamp(ahora,LIMA).date()+timedelta(days=dia)
        try:
            datos = await footystats.partidos_del_dia(fecha.isoformat(), presupuesto.usar)
        except entrenar_ligas.PresupuestoAgotado:
            break
        except footystats.FootyStatsError as error:
            incidencia = error.tipo
            break
        for p in datos["partidos"]:
            sid = p["comp"]
            if sid not in activas:
                continue
            clave = (sid,p["id"])
            if p["s"] == "incomplete" and ahora < p["t"] <= ahora+48*3600:
                partidos[clave] = p
            else:
                partidos.pop(clave, None)
        if datos.get("obsoleto") or not datos.get("completo", True):
            incidencia = datos.get("tipo", "cartelera_parcial")
    return sorted(partidos, key=lambda k: partidos[k]["t"]), activas, locales, incidencia


async def anticipar(cartel, activas, locales, presupuesto):
    calculadas = 0
    por_temporada = {}
    for sid, mid in cartel:
        liga = activas[sid]
        if sid not in por_temporada:
            temporadas = liga["temporadas"]
            pos = next(i for i, item in enumerate(temporadas) if item["id"] == sid)
            anteriores = temporadas[max(0,pos-prediccion_fs.HISTORIAL_TEMPORADAS+1):pos]
            historial = [c for t in anteriores if (c := footystats._leer_cache(t["id"], historico=True))]
            actual = locales.get(sid) or footystats._leer_cache(sid, historico=True)
            if presupuesto.usadas < presupuesto.maximo and (not actual or footystats._caducada(actual, reloj.ahora())):
                try:
                    actual = await footystats.historial_temporada(sid, antes_consulta=presupuesto.usar)
                except (entrenar_ligas.PresupuestoAgotado,footystats.FootyStatsError):
                    presupuesto.maximo = presupuesto.usadas
            por_temporada[sid] = historial+[actual] if actual else []
        datos = por_temporada[sid]
        partido = next((p for p in datos[-1]["partidos"] if p["id"] == mid), None) if datos else None
        ahora = reloj.ahora()
        if not partido or partido["t"] <= ahora or partido["s"] != "incomplete":
            continue
        try:
            respuesta = await prediccion_fs._predecir_partido(sid, mid, True, contexto=(liga,datos))
            calculadas += bool(respuesta and respuesta.get("estado") == "ok")
        except (ValueError, ImportError, OSError, sqlite3.Error):
            log.warning("No se pudo anticipar el partido %s",mid)
    return calculadas


class PresupuestoDiario(entrenar_ligas.Presupuesto):
    def __init__(self, maximo, diario):
        super().__init__(maximo)
        self.diario = diario
        self.ruta = artefactos.DIRECTORIO/"ciclo_cuota.json"

    def usar(self):
        dia = datetime.fromtimestamp(reloj.ahora(),LIMA).date().isoformat()
        persistido = artefactos.leer(self.ruta)
        usadas = persistido.get("lecturas",0) if persistido.get("dia")==dia else 0
        if usadas >= self.diario:
            raise entrenar_ligas.PresupuestoAgotado()
        super().usar()
        artefactos.escribir(self.ruta,{"dia":dia,"lecturas":usadas+1})


async def ciclo(maximo, offline, diario=36):
    ahora = reloj.ahora()
    presupuesto = PresupuestoDiario(0 if offline else maximo,diario)
    incidencia = None
    catalogo = footystats.catalogo_en_disco().get("ligas", [])
    if presupuesto.maximo:
        try:
            catalogo = await footystats.ligas_cacheadas(presupuesto.usar)
        except (footystats.FootyStatsError, entrenar_ligas.PresupuestoAgotado) as error:
            incidencia = getattr(error, "tipo", "presupuesto")
    if not catalogo:
        raise ValueError("No hay catálogo de competiciones en caché.")
    if presupuesto.usadas and footystats._cache_ligas.get("fallo"):
        incidencia = footystats._cache_ligas["fallo"][1]
    if incidencia in {"conexion","limite","credenciales"}:
        presupuesto.maximo = presupuesto.usadas
    cartel, por_sid, locales, problema_cartel = await cartelera(catalogo, ahora, presupuesto)
    incidencia = problema_cartel or incidencia
    if incidencia in {"conexion","limite","credenciales"}:
        presupuesto.maximo = presupuesto.usadas
    conocidas = {t["id"] for liga in catalogo for t in liga["temporadas"]}
    activas = [liga for liga in catalogo if modelos_liga.manifiesto(liga)]
    pendientes = seguimiento.temporadas_pendientes(ahora)
    caducadas = []
    if presupuesto.maximo and len(pendientes) < presupuesto.maximo:
        for liga in activas:
            temporada = liga["temporadas"][-1]["id"]
            if temporada in pendientes:
                continue
            datos = footystats._leer_cache(temporada, historico=True)
            if not datos or footystats._caducada(datos, ahora):
                caducadas.append(((datos or {}).get("descargado", 0), temporada))
    temporadas = pendientes + [sid for _, sid in sorted(caducadas)]
    liquidaciones = 0
    for sid in temporadas:
        datos = footystats._leer_cache(sid, historico=True)
        if datos:
            liquidaciones += seguimiento.confirmar(datos["partidos"], ahora)
        if sid not in conocidas or presupuesto.usadas >= presupuesto.maximo:
            continue
        try:
            datos = await footystats.historial_temporada(sid, antes_consulta=presupuesto.usar)
            liquidaciones += seguimiento.confirmar(datos["partidos"], ahora)
        except entrenar_ligas.PresupuestoAgotado:
            break
        except footystats.FootyStatsError as error:
            if error.tipo in ("limite","conexion","credenciales"):
                incidencia = error.tipo
                presupuesto.maximo = presupuesto.usadas
                break
    generadas = await anticipar(cartel, por_sid, locales, presupuesto)
    evaluadas = 0
    promovidas = 0
    mercados_promovidos = 0
    estado = seguimiento.resumen()
    alerta = {a["liga"] for a in estado["alertas"]}
    for liga in sorted(catalogo,key=lambda l:modelos_liga.id_liga(l) not in alerta):
        activo = modelos_liga.manifiesto(liga)
        if not activo:
            continue
        mercados_promovidos += await asyncio.to_thread(mercados_liga.promover,liga,activo)
        ruta = modelos_liga.carpeta(liga)
        candidato = artefactos.leer(ruta/"sombra.json")
        if candidato and not candidato.get("promovible"):
            liga_id = modelos_liga.id_liga(liga)
            veredicto = seguimiento.medir_sombra(liga_id,activo["version"],candidato["version"])
            if modelos_liga.diagnostico(activo)["estado"] == "bajo_referencia":
                referencia = seguimiento.medir_sombra(liga_id,"frecuencia:"+activo["version"],candidato["version"])
                veredicto["referencia"] = referencia
                veredicto["aceptada"] = veredicto["aceptada"] and referencia["aceptada"]
            try:
                with FileLock(ruta/"entrenamiento.lock", timeout=0):
                    artefactos.escribir(ruta/"seguimiento_sombra.json",veredicto)
                    mismo = (modelos_liga.manifiesto(liga).get("version") == activo["version"] and
                             artefactos.leer(ruta/"sombra.json").get("version") == candidato["version"])
                    if mismo and veredicto["aceptada"] and candidato["sha256"] == artefactos.huella(ruta/f"{candidato['version']}.joblib"):
                        promovido = {**candidato,"promovible":True,"aceptacion_real":veredicto,"vigente_desde":reloj.ahora()}
                        artefactos.escribir(ruta/f"{candidato['version']}.json",promovido)
                        artefactos.escribir(ruta/"activo.json",promovido)
                        artefactos.escribir(ruta/"sombra.json",promovido)
                        promovidas += 1
                        continue
            except (OSError,Timeout):
                pass
        hist = modelos_liga.historial(liga, ahora)
        ultimo_corte = max(activo["hasta_unix"], candidato.get("hasta_prueba", 0))
        nuevas = sum(p["t"] > ultimo_corte for p in hist.filas)
        if nuevas < modelos_liga.NOVEDADES:
            continue
        res = await entrenar_ligas.ejecutar(liga, entrenar_ligas.Presupuesto(0), avanzado=True, buscar_cortes=True)
        if res.get("estado") == "evaluado":
            try:
                with FileLock(ruta/"entrenamiento.lock",timeout=0):
                    await asyncio.to_thread(mercados_liga.evaluar,liga,hist)
            except Timeout:
                pass
            evaluadas += 1
    return {"lecturas": presupuesto.usadas, "liquidaciones": liquidaciones, "reentrenadas": evaluadas,
            "analizadas": generadas, "promovidas": promovidas, "mercados_promovidos": mercados_promovidos,
            "incidencia": incidencia}


async def esperar_proximo(ruta, estado_path, estado, instancia, inicio, intervalo_fijo):
    while artefactos.leer(ruta/"ciclo_parada.json").get("instancia") != instancia:
        proxima = inicio + (intervalo_fijo or configuracion()["intervalo"])
        if estado.get("proxima") != proxima:
            estado["proxima"] = proxima
            artefactos.escribir(estado_path,estado)
        espera = proxima - reloj.ahora()
        if espera <= 0:
            return True
        await asyncio.sleep(min(espera,5))
    return False


async def ejecutar(args):
    ruta = artefactos.DIRECTORIO
    ruta.mkdir(parents=True, exist_ok=True)
    estado_path = ruta / "ciclo_estado.json"
    instancia = uuid4().hex
    estado = {}
    try:
        with FileLock(ruta/"ciclo.lock",timeout=0):
            estado = artefactos.leer(estado_path)
            estado.update(instancia=instancia, pid=os.getpid(), proxima=None, activo=True)
            try:
                if args.periodico and estado.get("ultima_correcta") and not await esperar_proximo(
                    ruta,estado_path,estado,instancia,estado["ultima_correcta"],args.intervalo
                ):
                    return 0
                while True:
                    config = configuracion()
                    inicio = reloj.ahora()
                    estado.update(inicio=inicio, proxima=None)
                    artefactos.escribir(estado_path, estado)
                    try:
                        resultado = await ciclo(args.presupuesto if args.presupuesto is not None else config["presupuesto"],
                                                args.solo_cache,config["presupuesto_diario"])
                        estado.update(ultimo=resultado, fin=reloj.ahora(), error=None)
                        if resultado["incidencia"] is None:
                            estado["ultima_correcta"] = estado["fin"]
                        estado["lecturas_acumuladas"] = estado.get("lecturas_acumuladas",0)+resultado["lecturas"]
                        print(resultado, flush=True)
                    except Exception as error:
                        estado.update(error=type(error).__name__, fin=reloj.ahora())
                        log.exception("Falló el ciclo predictivo")
                    if not args.periodico and args.intervalo is None:
                        break
                    if not await esperar_proximo(ruta,estado_path,estado,instancia,inicio,args.intervalo):
                        break
            finally:
                estado.update(activo=False, proxima=None)
                artefactos.escribir(estado_path,estado)
    except Timeout:
        print("Ya hay un ciclo predictivo activo.", flush=True)
        return 2
    return int(bool(estado.get("error")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presupuesto",type=int,choices=range(0,31))
    parser.add_argument("--periodico",action="store_true")
    parser.add_argument("--detener",action="store_true")
    parser.add_argument("--esperar-parada", type=int, choices=range(1,901), metavar="1–900",
                        help="Espera la salida cooperativa hasta N segundos")
    parser.add_argument("--solo-cache",action="store_true")
    parser.add_argument("--intervalo",type=int,choices=range(900,86401),metavar="900–86400",
                        help="Repite el ciclo cada N segundos mientras el proceso esté activo")
    args = parser.parse_args()

    if args.detener:
        solicitar_parada()
        if args.esperar_parada:
            try:
                with FileLock(artefactos.DIRECTORIO/"ciclo.lock",timeout=args.esperar_parada):
                    pass
            except Timeout:
                parser.exit(2,"El ciclo todavía está en ejecución.\n")
    else:
        raise SystemExit(asyncio.run(ejecutar(args)))
