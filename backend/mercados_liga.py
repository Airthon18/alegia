"""Candidatos de conteo por competición y promoción con evidencia prospectiva."""
import numpy as np

import artefactos
import modelos_liga as ml
import prediccion_fs as fs
import reloj


LINEAS = {
    "corners": (8.5, 9.5, 10.5),
    "tarjetas": (2.5, 3.5, 4.5),
    "tiros": (19.5, 22.5, 25.5),
    "tiros_puerta": (6.5, 8.5, 10.5),
    "goles_1t": (.5, 1.5),
    "goles_2t": (.5, 1.5, 2.5),
}
REVISION = "conteos-poisson-2"
LINEAS_EQUIPO = {"corners": (3.5, 4.5, 5.5), "tarjetas": (0.5, 1.5, 2.5)}
VENTANAS = (380, 850, 6000)


def objetivos(hist, nombre):
    if nombre != "goles_2t":
        return hist.stat[nombre]
    h, a = hist.stat["goles_1t"]
    return np.where(hist.hg >= h, hist.hg-h, np.nan), np.where(hist.ag >= a, hist.ag-a, np.nan)


def ajustar(hist, indices, nombre):
    h,a = objetivos(hist,nombre)
    ok = np.isfinite(h[indices]) & np.isfinite(a[indices])
    if ok.mean() < fs.COBERTURA_EXTRA or ok.sum() < fs.MIN_PARTIDOS_LIGA:
        return None
    if nombre == "goles_2t":
        idx = indices[ok]
        return fs._ajustar_objetivo(hist,idx,h[idx],a[idx],fs.VIDA_EXTRA,fs.ALFA_EXTRA),None
    return fs._ajustar_conteo(hist,indices,nombre,fs.VIDA_EXTRA,fs.ALFA_EXTRA)


def probabilidades(nombre, lh, la, dispersion):
    if nombre == "goles_1t":
        conjunta = fs._matriz(lh,la)
        salida = {"resultado_1t": fs._probs_de_matriz(conjunta)[:,:3]}
        for linea in LINEAS[nombre]:
            p = conjunta[:, (fs._I+fs._J)>linea].sum(1)
            salida[f"{nombre}:{linea}"] = np.column_stack((1-p,p))
        return salida
    grupos = [(nombre,lh+la,dispersion,LINEAS[nombre])]
    if nombre in LINEAS_EQUIPO:
        grupos.extend((f"{nombre}_{lado}", v, None, LINEAS_EQUIPO[nombre]) for lado,v in (("local",lh),("visitante",la)))
    salida = {}
    for mercado, mu, r, lineas in grupos:
        for linea in lineas:
            p = fs._p_mas(mu,r,linea)
            salida[f"{mercado}:{linea}"] = np.column_stack((1-p,p))
    return salida


def verdades(hist, nombre, indices, claves):
    h, a = (x[indices] for x in objetivos(hist,nombre))
    for clave in claves:
        if clave == "resultado_1t":
            yield clave,np.where(h>a,0,np.where(h==a,1,2))
        else:
            mercado,linea = clave.split(":")
            x = h if mercado.endswith("_local") else a if mercado.endswith("_visitante") else h+a
            yield clave,(x>float(linea)).astype(int)


def evaluar(liga, hist):
    from evaluacion_liga import bloques, medir, guardar_paquete

    ruta = ml.carpeta(liga)/"mercados"
    ruta.mkdir(parents=True, exist_ok=True)
    salida = {}
    if hist.n < ml.MIN_PARTIDOS:
        return salida
    _, conocidos = ml.rasgos(hist)
    cortes = [int(np.searchsorted(hist.t, hist.t[int(hist.n*f)])) for f in (.55,.75)]
    for nombre in LINEAS:
        from hashlib import sha256
        firma = sha256((REVISION+hist.firma(hist.n)).encode()).hexdigest()[:24]
        meta_path = ruta/f"{nombre}-{firma}.json"
        anterior = artefactos.leer(meta_path)
        if anterior:
            salida[nombre] = anterior
            continue
        h,a = objetivos(hist,nombre)
        muestras = []
        for inicio,fin in zip(cortes,(*cortes[1:],hist.n)):
            estimadas = {}
            for previo,idx in bloques(hist,conocidos,inicio,fin):
                idx = idx[np.isfinite(h[idx]) & np.isfinite(a[idx])]
                if not len(idx):
                    continue
                for ventana in VENTANAS:
                    ajuste = ajustar(hist,previo[-ventana:],nombre)
                    if not ajuste:
                        continue
                    mod,r = ajuste
                    lh,la = fs._lambdas(mod,hist,hist.h[idx],hist.a[idx])
                    p = probabilidades(nombre,lh,la,None if ventana != VENTANAS[-1] else r)
                    estimadas.setdefault(ventana,[]).append((idx,p))
            muestras.append(estimadas)

        def medir_bloque(bloque, ventana):
            lote = bloque.get(ventana,[])
            if not lote or sum(len(idx) for idx,_ in lote)<40:
                return {}
            idx = np.concatenate([i for i,_ in lote])
            if ventana != VENTANAS[-1]:
                base = np.concatenate([i for i,_ in bloque.get(VENTANAS[-1],[])])
                if not np.array_equal(idx,base):
                    return {}
            p = {k:np.concatenate([p[k] for _,p in lote]) for k in lote[0][1]}
            return {k:medir(y,p[k]) for k,y in verdades(hist,nombre,idx,p)}

        validacion, prueba = [{v:medir_bloque(b,v) for v in VENTANAS} for b in muestras]
        candidatos = [v for v in VENTANAS if validacion[v]]
        meta = {"mercado":nombre, "version":firma, "estado":"insuficiente",
                "validacion":validacion,"prueba":prueba,"respaldo":"modelo_competicion",
                "aceptacion":{"partidos":80,"ece_tolerancia":.01}}
        if candidatos:
            ventana = min(candidatos,key=lambda v:np.mean([x["log_loss"] for x in validacion[v].values()]))
            meta.update(ventana=ventana)
            previo = hist.antes_de(hist.t[cortes[-1]])
            ajuste = ajustar(hist,previo[-ventana:],nombre)
            if ventana != VENTANAS[-1] and prueba[ventana] and ajuste:
                archivo = meta_path.with_suffix(".joblib")
                guardar_paquete({"equipos": hist.equipos, "ajuste": (ajuste[0],None)},archivo)
                meta.update(estado="sombra" if nombre != "goles_2t" else "evaluado_sin_referencia_activa",
                            sha256=artefactos.huella(archivo), sklearn=ml.sklearn_version, generado=reloj.ahora(),
                            corte=int(hist.t[previo[-1]]), partidos=len(previo[-ventana:]))
            elif prueba[ventana]:
                meta.update(estado="respaldo_conservado")
        artefactos.escribir(meta_path,meta)
        salida[nombre] = meta
        if meta["estado"] == "sombra":
            artefactos.escribir(ruta/f"{nombre}_sombra.json",meta)
    artefactos.escribir(ruta/"evaluacion.json",salida)
    return salida


def cargar(liga, nombre, partido, modo="activo"):
    ruta = ml.carpeta(liga)/"mercados"
    meta = artefactos.leer(ruta/f"{nombre}_{modo}.json")
    version = meta.get("version","")
    ahora = min(reloj.ahora(),partido["t"])
    if (not meta or len(version)!=24 or any(c not in "0123456789abcdef" for c in version)
        or meta.get("sklearn") != ml.sklearn_version or meta["generado"] > ahora
        or meta.get("vigente_desde",0) > ahora or meta["corte"] >= ahora-fs.footystats.MARGEN_PARTIDO_S):
        return None
    try:
        paquete = ml._cargar(ruta/f"{nombre}-{version}.joblib",meta["sha256"])
    except (OSError, ValueError, ImportError, EOFError):
        return None
    if not all(partido[k] in paquete["equipos"] for k in ("h","a")):
        return None
    return meta,paquete


def promover(liga, vigente):
    import seguimiento
    from filelock import FileLock, Timeout

    ruta = ml.carpeta(liga)
    directorio = ruta/"mercados"
    promociones = 0
    for grupo in LINEAS:
        candidato = artefactos.leer(directorio/f"{grupo}_sombra.json")
        if not candidato or candidato.get("estado") != "sombra":
            continue
        activo = artefactos.leer(directorio/f"{grupo}_activo.json")
        version_base = activo.get("version",vigente["version"])
        comparacion = seguimiento.medir_mercado(ml.id_liga(liga),grupo,version_base,candidato["version"])
        claves = probabilidades(grupo,np.array([1.]),np.array([1.]),None)
        if comparacion.keys() != claves.keys() or not all(x["aceptada"] for x in comparacion.values()):
            continue
        try:
            with FileLock(ruta/"entrenamiento.lock",timeout=0):
                if (ml.manifiesto(liga).get("version") != vigente["version"] or
                    artefactos.leer(directorio/f"{grupo}_activo.json") != activo or
                    artefactos.leer(directorio/f"{grupo}_sombra.json") != candidato):
                    continue
                if artefactos.huella(directorio/f"{grupo}-{candidato['version']}.joblib") != candidato["sha256"]:
                    continue
                nuevo = {**candidato,"estado":"activo","vigente_desde":reloj.ahora(),
                         "respaldo":activo or {"version":vigente["version"],"tipo":"competicion"},
                         "aceptacion_real":comparacion}
                artefactos.escribir(directorio/f"{grupo}_activo.json",nuevo)
                artefactos.escribir(directorio/f"{grupo}_sombra.json",nuevo)
                promociones += 1
        except (OSError,Timeout):
            continue
    return promociones


def medias(paquete, partido):
    from types import SimpleNamespace

    mod, r = paquete["ajuste"]
    equipos = paquete["equipos"]
    l,v = fs._lambdas(mod,SimpleNamespace(equipos=equipos),
                       np.array([equipos[partido["h"]]]),np.array([equipos[partido["a"]]]))
    return l,v,r


def evaluar_ventanas(hist):
    from evaluacion_liga import bloques, cortes, medir

    if hist.n < ml.MIN_PARTIDOS:
        return {}
    _, conocidos = ml.rasgos(hist)
    inicio = cortes(hist)[-2]
    bloques_prueba = list(bloques(hist,conocidos,inicio,hist.n))
    if sum(len(idx) for _,idx in bloques_prueba) < 40:
        return {}
    salida = {}
    for ventana in VENTANAS:
        preds, clases = [], []
        for previo, idx in bloques_prueba:
            fit = previo[-ventana:]
            modelo = fs._ajustar(hist,fit,fs.DEFECTO["vida_media_dias"],fs.DEFECTO["alfa"],"goles")
            lh,la = fs._lambdas(modelo,hist,hist.h[idx],hist.a[idx])
            preds.append(fs._probs_de_matriz(fs._matriz(np.clip(lh,.05,8),np.clip(la,.05,8)))[:,:3])
            clases.append(fs._resultados(hist,idx)[:,0])
        salida[ventana] = medir(np.concatenate(clases),np.concatenate(preds))
    return salida


if __name__ == "__main__":
    import argparse
    import time
    from filelock import FileLock, Timeout
    from threadpoolctl import threadpool_limits

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temporada",type=int,action="append")
    parser.add_argument("--solo-ventanas",action="store_true")
    args = parser.parse_args()
    ligas = fs.footystats.catalogo_en_disco().get("ligas",[])
    for liga in ligas:
        if not ml.manifiesto(liga) or (args.temporada and not
                any(t["id"] in args.temporada for t in liga["temporadas"])):
            continue
        ruta = ml.carpeta(liga)
        try:
            with FileLock(ruta/"entrenamiento.lock",timeout=2), threadpool_limits(limits=1):
                inicio = time.monotonic()
                hist = ml.historial(liga,reloj.ahora(),6000)
                if args.solo_ventanas:
                    resultado = evaluar_ventanas(hist)
                    artefactos.escribir(ruta/"ventanas_fase42.json",{"partidos":hist.n,"metricas":resultado})
                else:
                    resultado = evaluar(liga,hist)
                print(liga["pais"],liga["nombre"],len(resultado),round(time.monotonic()-inicio,2),flush=True)
        except Timeout:
            print(liga["pais"],liga["nombre"],"ocupada",flush=True)
