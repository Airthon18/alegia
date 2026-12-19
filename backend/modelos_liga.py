"""Ajuste, evaluación temporal y artefactos independientes de FootyStats."""
from __future__ import annotations

from collections import deque
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
from datetime import datetime, timezone
import hashlib
import json
import logging
import unicodedata

import joblib
import numpy as np
from filelock import FileLock, Timeout
from sklearn import __version__ as sklearn_version

import artefactos
import footystats
import prediccion_fs as fs
from familias_modelo import clasificador, delta_elo, esperado_elo

log = logging.getLogger("prediliga.modelos_liga")
FORMATO = 1
MIN_PARTIDOS = 240
MIN_VALIDACION = 35
MIN_PRUEBA = 40
NOVEDADES = 20
MAX_PARTIDOS = 3000  # límite de la familia anterior
FORMAS = 8
NOMBRES = ("poisson", "dixon_coles", "elo", "histgradientboosting", "mezcla")


def id_liga(liga):
    nombre = [unicodedata.normalize("NFC", liga[k]).strip().casefold() for k in ("pais", "nombre")]
    return hashlib.sha256(json.dumps(nombre).encode()).hexdigest()[:24]


def carpeta(liga):
    return artefactos.DIRECTORIO / "ligas" / id_liga(liga)


def manifiesto(liga):
    return artefactos.leer(carpeta(liga) / "activo.json")


def inventario(catalogo):
    informe = {"activas":0,"pendientes":0,"evaluadas":0,"sombra":0,"mercados_activos":0,"deficientes":[]}
    for liga in catalogo:
        activo = manifiesto(liga)
        if not activo:
            informe["pendientes"] += 1
            continue
        ruta = carpeta(liga)
        informe["activas"] += 1
        informe["evaluadas"] += (ruta/"avanzado.json").is_file()
        sombra = artefactos.leer(ruta/"sombra.json")
        informe["sombra"] += bool(sombra and not sombra.get("promovible"))
        informe["mercados_activos"] += sum(1 for _ in (ruta/"mercados").glob("*_activo.json"))
        if diagnostico(activo)["estado"] in ("bajo_referencia","calibracion_deficiente"):
            informe["deficientes"].append(liga["pais"]+" · "+liga["nombre"])
    return informe


def diagnostico(activo):
    if not activo:
        return {"estado":"sin_modelo","recomendaciones":False}
    metricas = activo.get("metricas",{})
    p = metricas.get(activo.get("seleccion"),{})
    referencia = metricas.get("frecuencia")
    limitado = (referencia and "log_loss" in p and p["log_loss"] > referencia["log_loss"]
                and p["brier"] > referencia["brier"])
    descalibrado = p.get("partidos",0) >= 80 and p.get("ece",0) > .12
    estado = "bajo_referencia" if limitado else "calibracion_deficiente" if descalibrado else "observacion"
    return {"estado":estado,
            "activo":p,"frecuencia":referencia,"recomendaciones":not bool(limitado or descalibrado),
            "respaldo":"frecuencia_historica" if limitado else None}


def estado(liga):
    ruta = carpeta(liga)
    progreso = artefactos.leer(ruta / "progreso.json")
    if progreso.get("estado") == "en_curso":
        # Si el proceso terminó antes de guardar el resultado, el SO libera el candado.
        try:
            with FileLock(ruta / "entrenamiento.lock", timeout=0):
                progreso["estado"] = "interrumpido"
        except Timeout:
            pass
    activo = {k: v for k, v in manifiesto(liga).items() if k != "firmas"}
    versiones = [artefactos.leer(p) for p in ruta.glob("????????????????????????.json")]
    versiones = sorted((v for v in versiones if v.get("version")), key=lambda v:v.get("generado",""),reverse=True)
    mercado_dir = ruta/"mercados"
    return {"activo": activo or None, "progreso": progreso or {"estado": "pendiente"},
            "diagnostico": diagnostico(activo),
            "mercados_activos": [artefactos.leer(p) for p in mercado_dir.glob("*_activo.json")],
            "mercados_especializados": artefactos.leer(mercado_dir/"evaluacion.json"),
            "avanzado": artefactos.leer(ruta / "avanzado.json") or None,
            "ultimo_intento": artefactos.leer(ruta / "ultimo_intento.json") or None,
            "seguimiento_sombra": artefactos.leer(ruta / "seguimiento_sombra.json") or None,
            "versiones": [{k:v.get(k) for k in ("version","seleccion","generado","promovible")} for v in versiones[:25]]}


def restaurar(liga, version):
    if len(version) != 24 or any(c not in "0123456789abcdef" for c in version):
        raise ValueError("Versión inválida")
    ruta = carpeta(liga)
    with FileLock(ruta / "entrenamiento.lock", timeout=0):
        meta = artefactos.leer(ruta / f"{version}.json")
        if (not meta or meta.get("version") != version or meta.get("promovible") is False
                or meta.get("formato") != FORMATO or meta.get("sklearn") != sklearn_version):
            raise ValueError("Versión no disponible o incompatible")
        try:
            if artefactos.esperado(ruta / f"{version}.joblib") != meta["sha256"] or artefactos.huella(ruta / f"{version}.joblib") != meta["sha256"]:
                raise ValueError("Artefacto inválido")
        except OSError as error:
            raise ValueError("Artefacto no disponible") from error
        anterior = manifiesto(liga)
        if anterior.get("version") == version:
            return version
        artefactos.escribir(ruta / "activo.json", meta)
        artefactos.escribir(ruta / "restauracion.json", {"version":version,"anterior":anterior.get("version"),
                              "fecha":datetime.now(timezone.utc).isoformat()})
        return version


def huellas(hist):
    claves = ("id", "t", "h", "a", "hg", "ag", "hx", "ax")
    return {str(p["id"]): hashlib.sha256(json.dumps([p.get(k) for k in claves]).encode()).hexdigest()
            for p in hist.filas}


def historial(liga, ahora, limite=MAX_PARTIDOS):
    previos = {}
    corte = ahora - footystats.MARGEN_PARTIDO_S
    for temporada in liga["temporadas"]:
        copia = footystats._leer_cache(temporada["id"], historico=True)
        if not copia:
            continue
        for p in copia["partidos"]:
            if p["s"] == "complete" and p["t"] < corte:
                previos[p["id"]] = {**p, "sid": temporada["id"], "hx": p.get("hx"), "ax": p.get("ax")}
    # La deduplicación precede al límite. Los partidos no válidos no cuentan en los mínimos.
    filas = sorted((p for p in previos.values() if p.get("hg") is not None and p.get("ag") is not None
                    and p["hg"] >= 0 and p["ag"] >= 0), key=lambda p: (p["t"], p["id"]))[-limite:]
    return fs.Historial(filas)


class FormaElo:
    def __init__(self):
        self.elo = {}
        self.forma = {}
        self.partidos = {}

    def actualizar(self, p):
        h, a, gl, gv = p["h"], p["a"], p["hg"], p["ag"]
        rh, ra = self.elo.get(h, 1500), self.elo.get(a, 1500)
        delta = delta_elo(esperado_elo(rh - ra), gl, gv)
        self.elo.update({h: rh + delta, a: ra - delta})
        xh = p.get("hx")
        xa = p.get("ax")
        gh, ga = (xh, xa) if xh is not None and xa is not None else (gl, gv)
        for equipo, favor, contra in ((h, gh, ga), (a, ga, gh)):
            self.partidos[equipo] = self.partidos.get(equipo, 0) + 1
            self.forma.setdefault(equipo, deque(maxlen=FORMAS)).append((favor, contra))

    def vector(self, h, a):
        hl, hv = self.forma.get(h), self.forma.get(a)
        hf, hc = np.mean(hl, axis=0) if hl else (np.nan, np.nan)
        vf, vc = np.mean(hv, axis=0) if hv else (np.nan, np.nan)
        return self.elo.get(h, 1500) - self.elo.get(a, 1500), hf - vf, hc - vc, hf + vc, vf + hc


def rasgos(hist):
    """Cada fila observa solo partidos cuyo inicio precede por tres horas su propio inicio."""
    forma = FormaElo()
    cursor = 0
    vectores, elegibles = [], []
    for p in hist.filas:
        corte = p["t"] - footystats.MARGEN_PARTIDO_S
        while hist.filas[cursor]["t"] < corte:
            forma.actualizar(hist.filas[cursor])
            cursor += 1
        vectores.append(forma.vector(p["h"], p["a"]))
        elegibles.append(min(forma.partidos.get(p["h"], 0), forma.partidos.get(p["a"], 0)) >= fs.MIN_PARTIDOS_EQUIPO)
    return np.asarray(vectores), np.asarray(elegibles)


def ajustar(hist, idx, X, y, conocidos, extras=False):
    base = fs._ajustar(hist, idx, fs.DEFECTO["vida_media_dias"], fs.DEFECTO["alfa"], "goles")
    entreno = idx[conocidos[idx]]
    hgb = clasificador().fit(X[entreno], y[entreno]) if len(entreno) >= 90 and len(np.unique(y[entreno])) == 3 else None
    frecuencia = (np.bincount(y[idx], minlength=3) + 1) / (len(idx) + 3)
    conteos = {k: fs._ajustar_conteo(hist, idx, k, fs.VIDA_EXTRA, fs.ALFA_EXTRA) for k in fs.ESTADISTICAS} if extras else {}
    return {"base": base, "clasificador": hgb, "frecuencia": frecuencia, "conteos": conteos}


def candidatos(modelos, X, lh, la):
    poisson = fs._probs_de_matriz(fs._matriz(lh, la, rho=0))[:, :3]
    dixon = fs._probs_de_matriz(fs._matriz(lh, la))[:, :3]
    empate = modelos["frecuencia"][1]
    local = np.clip(esperado_elo(X[:, 0]) - empate / 2, 0.005, 0.995 - empate)
    salida = {"poisson": poisson, "dixon_coles": dixon,
              "elo": np.column_stack((local, np.full(len(X), empate), 1 - empate - local))}
    if modelos["clasificador"] is not None:
        hgb = modelos["clasificador"].predict_proba(X)
        salida.update({"histgradientboosting": hgb, "mezcla": (dixon + hgb) / 2})
    return salida


def metricas(y, p):
    esperadas = np.eye(p.shape[1])[y]
    return {"log_loss": float(-np.log(np.clip(p[np.arange(len(y)), y], 1e-9, 1)).mean()),
            "brier": float(np.square(p - esperadas).sum(axis=1).mean()),
            "aciertos_pct": float((p.argmax(axis=1) == y).mean() * 100), "partidos": len(y)}


def _muestra(hist, conocidos, inicio, fin):
    previos = hist.antes_de(hist.t[inicio])
    equipos = np.bincount(np.r_[hist.h[previos], hist.a[previos]], minlength=len(hist.equipos))
    indices = np.arange(inicio, fin)
    idx = indices[conocidos[indices] & (equipos[hist.h[indices]] > 0) & (equipos[hist.a[indices]] > 0)]
    return previos, idx if len(previos) >= fs.MIN_PARTIDOS_LIGA else idx[:0]


def cortes(hist):
    return tuple(int(np.searchsorted(hist.t, hist.t[int(frac * hist.n)])) for frac in (.57, .79))


def muestra_suficiente(hist):
    if hist.n < MIN_PARTIDOS:
        return False
    _, conocidos = rasgos(hist)
    inicio, prueba = cortes(hist)
    return (len(_muestra(hist, conocidos, inicio, prueba)[1]) >= MIN_VALIDACION
            and len(_muestra(hist, conocidos, prueba, hist.n)[1]) >= MIN_PRUEBA)


def _medir(hist, X, y, conocidos, inicio, fin):
    previos, idx = _muestra(hist, conocidos, inicio, fin)
    if not len(idx):
        return idx, {}
    modelos = ajustar(hist, previos, X, y, conocidos)
    lh, la = fs._lambdas(modelos["base"], hist, hist.h[idx], hist.a[idx])
    pred = candidatos(modelos, X[idx], np.clip(lh, .05, 8), np.clip(la, .05, 8))
    pred["frecuencia"] = np.tile(modelos["frecuencia"], (len(idx), 1))
    return idx, {k: metricas(y[idx], p) for k, p in pred.items()}


def entrenar(liga, hist, informar):
    ruta = carpeta(liga)
    anterior = manifiesto(liga)
    n = hist.n
    if n < MIN_PARTIDOS:
        return {"estado": "datos_insuficientes", "partidos": n, "minimo": MIN_PARTIDOS}
    firmas = huellas(hist)
    nuevas = sum(anterior.get("firmas", {}).get(k) != v for k, v in firmas.items())
    retiradas = len(anterior.get("firmas", {}).keys() - firmas.keys())
    compatible = anterior.get("formato") == FORMATO and anterior.get("sklearn") == sklearn_version
    ultimo = artefactos.leer(ruta / "ultimo_intento.json")
    identidad = hashlib.sha256(json.dumps([FORMATO, sklearn_version, firmas], sort_keys=True).encode()).hexdigest()
    if compatible and (max(nuevas, retiradas) < NOVEDADES or ultimo.get("identidad") == identidad):
        return {"estado": "sin_novedades", "partidos": n, "nuevos": nuevas, "minimo_nuevos": NOVEDADES}

    informar("validacion", 45, partidos=n)
    X, conocidos = rasgos(hist)
    y = fs._resultados(hist, np.arange(n))[:, 0]
    ini_val, ini_test = cortes(hist)
    val, m_val = _medir(hist, X, y, conocidos, ini_val, ini_test)
    if len(val) < MIN_VALIDACION:
        return {"estado": "datos_insuficientes", "partidos": n, "validacion": len(val)}
    elegibles = [k for k in NOMBRES if k in m_val]
    elegido = min(elegibles, key=lambda k: (m_val[k]["log_loss"], m_val[k]["brier"]))
    # La aceptación solo usa validación cronológica nueva para el artefacto activo.
    aceptacion = None
    if anterior:
        umbral = anterior["hasta_unix"] + footystats.MARGEN_PARTIDO_S
        nuevos_val = val[hist.t[val] > umbral]
        if len(nuevos_val) >= 60:
            previo = hist.antes_de(hist.t[ini_val])
            m = ajustar(hist, previo, X, y, conocidos)
            lh, la = fs._lambdas(m["base"], hist, hist.h[nuevos_val], hist.a[nuevos_val])
            proba = candidatos(m, X[nuevos_val], np.clip(lh,.05,8), np.clip(la,.05,8))[elegido]
            previas, indices, nuevas_probs = [], [], []
            for j, idx in enumerate(nuevos_val):
                objetivo = hist.filas[idx]
                cargado = cargar_para(liga, objetivo)
                if not cargado or cargado[0]["version"] != anterior["version"]:
                    continue
                hist_previo = fs.Historial(hist.filas[:int(np.searchsorted(hist.t, objetivo["t"] - footystats.MARGEN_PARTIDO_S))])
                matriz = predecir(cargado, hist_previo, objetivo)[2]
                previas.append(fs._probs_de_matriz(matriz)[0,:3])
                indices.append(idx)
                nuevas_probs.append(proba[j])
            if len(indices) >= 60:
                reales = y[indices]
                vieja, nueva = metricas(reales,np.asarray(previas)), metricas(reales,np.asarray(nuevas_probs))
                antes = -np.log(np.clip(np.asarray(previas)[np.arange(len(reales)),reales],1e-9,1))
                despues = -np.log(np.clip(np.asarray(nuevas_probs)[np.arange(len(reales)),reales],1e-9,1))
                d = antes-despues
                rng = np.random.default_rng(17)
                ix = ((rng.integers(0,len(d),(300,(len(d)+9)//10))[...,None]+np.arange(10))%len(d)).reshape(300,-1)[:,:len(d)]
                ic_inferior = float(np.quantile(d[ix].mean(1),.025))
                aceptacion = {"previo":vieja,"candidato":nueva,"ic_inferior":ic_inferior,
                              "aceptada":ic_inferior>0 and nueva["brier"] < vieja["brier"]}
        if not aceptacion or not aceptacion["aceptada"]:
            informe = {"estado":"conservado", "partidos":n, "candidato":elegido, "aceptacion":aceptacion,
                       "motivo":"No hay evidencia temporal posterior suficiente para reemplazar el activo."}
            artefactos.escribir(ruta / "ultimo_intento.json", {**informe,"identidad":identidad})
            return informe

    informar("prueba", 68, partidos=n)
    prueba, m_test = _medir(hist, X, y, conocidos, ini_test, n)
    if len(prueba) < MIN_PRUEBA or elegido not in m_test:
        return {"estado": "datos_insuficientes", "partidos": n, "prueba": len(prueba)}

    informar("ajuste_final", 85, partidos=n)
    modelos = ajustar(hist, np.arange(n), X, y, conocidos, extras=True)
    forma = FormaElo()
    for p in hist.filas:
        forma.actualizar(p)
    # Solo estructuras estándar en el artefacto, incluso al invocar el entrenador como CLI.
    paquete = {"modelos": modelos, "equipos": hist.equipos, "forma": forma.__dict__,
               "cobertura": hist.cobertura}
    version = hashlib.sha256(json.dumps([FORMATO, sklearn_version, firmas, elegido], sort_keys=True).encode()).hexdigest()[:24]
    destino = ruta / f"{version}.joblib"
    with NamedTemporaryFile(dir=ruta, delete=False) as archivo:
        temporal = Path(archivo.name)
    try:
        joblib.dump(paquete, temporal, compress=3)
        temporal.replace(destino)
        artefactos.aprobar_generado(destino)
    finally:
        temporal.unlink(missing_ok=True)
    meta = {"formato": FORMATO, "sklearn": sklearn_version, "version": version,
            "sha256": artefactos.huella(destino), "seleccion": elegido, "partidos": n,
            "hasta_unix": int(hist.t[-1]), "desde_unix": int(hist.t[0]),
            "desde_prueba": int(hist.t[prueba[0]]), "hasta_prueba": int(hist.t[prueba[-1]]),
            "temporadas": sorted(map(int, np.unique(hist.sid))),
            "generado": datetime.now(timezone.utc).isoformat(), "metricas": m_test, "validacion": m_val,
            "aceptacion": aceptacion, "promovible": True}
    artefactos.escribir(ruta / f"{version}.json", {**meta, "firmas": firmas})
    artefactos.escribir(ruta / "activo.json", {**meta, "firmas": firmas})
    return {"estado": "entrenada", "partidos": n, "version": version, "nuevos": nuevas}


@lru_cache(maxsize=16)
def _cargar(ruta, hash_):
    return artefactos.cargar_joblib(ruta,hash_)


def cargar_para(liga, objetivo):
    ruta = carpeta(liga)
    activo = manifiesto(liga)
    if not activo:
        return None
    corte = min(objetivo["t"], fs.reloj.ahora()) - footystats.MARGEN_PARTIDO_S
    alternativas = [activo] if activo["hasta_unix"] < corte and activo.get("vigente_desde",0) <= min(objetivo["t"],fs.reloj.ahora()) else sorted(
        (artefactos.leer(p) for p in ruta.glob("????????????????????????.json")),
        key=lambda x: x.get("hasta_unix", 0), reverse=True,
    )
    for meta in alternativas:
        if meta.get("promovible") is False or meta.get("formato") != FORMATO or meta.get("sklearn") != sklearn_version or meta["hasta_unix"] >= corte or meta.get("vigente_desde",0) > min(objetivo["t"],fs.reloj.ahora()):
            continue
        version = meta["version"]
        if len(version) != 24 or any(c not in "0123456789abcdef" for c in version):
            continue
        try:
            paq = _cargar(ruta / f"{version}.joblib", meta["sha256"])
        except (OSError, ValueError, EOFError, ImportError):
            log.warning("No se pudo cargar el artefacto de la liga %s", id_liga(liga))
            continue
        if all(paq["forma"]["partidos"].get(objetivo[lado], 0) >= fs.MIN_PARTIDOS_EQUIPO for lado in ("h", "a")):
            return meta, paq
    return None


def sombra(liga, objetivo):
    ruta = carpeta(liga)
    meta = artefactos.leer(ruta / "sombra.json")
    if not meta or meta.get("promovible") is True or meta["vigente_desde"] > fs.reloj.ahora():
        return None
    version = meta["version"]
    try:
        paquete = _cargar(ruta/f"{version}.joblib",meta["sha256"])
        if all(paquete["forma"]["partidos"].get(objetivo[k],0)>=fs.MIN_PARTIDOS_EQUIPO for k in ("h","a")):
            return meta,paquete
    except (OSError, ValueError, ImportError):
        log.warning("Artefacto de sombra no disponible para %s",id_liga(liga))
    return None


def predecir(cargado, hist, partido):
    meta, paquete = cargado
    forma = FormaElo()
    forma.elo = paquete["forma"]["elo"].copy()
    forma.partidos = paquete["forma"]["partidos"].copy()
    forma.forma = {k: deque(seq, maxlen=FORMAS) for k, seq in paquete["forma"]["forma"].items()}
    for p in hist.filas:
        if meta["hasta_unix"] < p["t"] < partido["t"] - footystats.MARGEN_PARTIDO_S:
            forma.actualizar(p)
    eq = SimpleNamespace(equipos=paquete["equipos"], cobertura=paquete["cobertura"])
    h, a = partido["h"], partido["a"]
    modelos = paquete["modelos"]
    local, visita = np.array([eq.equipos[h]]), np.array([eq.equipos[a]])
    lh, la = fs._lambdas(modelos["base"], eq, local, visita)
    lh, la = np.clip(lh, .05, 8), np.clip(la, .05, 8)
    elegido = meta["seleccion"]
    matriz = fs._matriz(lh, la, rho=0 if elegido == "poisson" else fs.DC_RHO)
    p = None
    if paquete.get("avanzado"):
        from evaluacion_liga import pronosticar_avanzado
        p = pronosticar_avanzado(paquete,hist,partido,forma,eq,local,visita,lh,la)
    elif elegido in ("elo", "histgradientboosting", "mezcla"):
        p = candidatos(modelos, np.array([forma.vector(h, a)]), lh, la)[elegido][0]
    if p is not None:
        actual = fs._probs_de_matriz(matriz)[0, :3]
        for k, region in enumerate((fs._I > fs._J, fs._I == fs._J, fs._I < fs._J)):
            matriz[0, region] *= p[k] / actual[k]
    return float(lh[0]), float(la[0]), matriz, eq, modelos["conteos"]
