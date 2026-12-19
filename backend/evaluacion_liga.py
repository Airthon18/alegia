"""Comparación walk-forward, calibración y métricas de candidatos por competición."""
from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile

import joblib
from time import monotonic
import hashlib
import json

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import softmax
from scipy.stats import poisson
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import artefactos
import modelos_liga as ml
import prediccion_fs as fs
import rasgos_liga

PROTOCOLO = 3
MIN_CALIBRACION = 45
MIN_RED = 1800
OPCIONALES = ("xgboost", "lightgbm", "catboost", "tensorflow")
ATENCION = {n: find_spec(n) is not None for n in OPCIONALES}
MERCADOS_AVANZADOS = ("ambos_marcan","doble_1x","doble_x2","doble_12","marcador_exacto",
    "corners","corners_local","corners_visitante","tarjetas","tarjetas_local","tarjetas_visitante",
    "tiros","tiros_puerta","resultado_1t","goles_1t","goles_2t",*(f"goles_{l}" for l in (.5,1.5,2.5,3.5,4.5)))
ESTIMADORES = (("logistica", 0.2), ("logistica", 1.5), ("random_forest", 4), ("random_forest", 8),
               ("xgboost", 3), ("lightgbm", 4), ("catboost", 4), ("lstm", 24), ("gru", 24))


def modelo(nombre, parametro):
    if nombre == "logistica":
        # Las columnas sin datos se excluyen. El ajuste numérico usa únicamente el bloque previo.
        return make_pipeline(SimpleImputer(add_indicator=True), StandardScaler(),
                             LogisticRegression(C=parametro, max_iter=250))
    if nombre == "random_forest":
        return RandomForestClassifier(n_estimators=100, max_depth=parametro, min_samples_leaf=10,
                                      random_state=17, n_jobs=1)
    if nombre == "xgboost":
        return import_module(nombre).XGBClassifier(n_estimators=90, max_depth=parametro, learning_rate=.045,
                                                   reg_lambda=4, n_jobs=1, random_state=17, verbosity=0)
    if nombre == "lightgbm":
        return import_module(nombre).LGBMClassifier(n_estimators=90, max_depth=parametro, num_leaves=15,
                                                   learning_rate=.045, reg_lambda=4, n_jobs=1, random_state=17, verbosity=-1)
    if nombre == "catboost":
        return import_module(nombre).CatBoostClassifier(iterations=90, depth=parametro, learning_rate=.045,
                                                        l2_leaf_reg=4, thread_count=1, verbose=False,
                                                        allow_writing_files=False, random_seed=17)
    raise ValueError(nombre)


def secuencias(X, hist, indices):
    # Cada equipo ve únicamente sus propios vectores previos al encuentro.
    por_equipo = {}
    for i, fila in enumerate(hist.filas):
        for equipo in (fila["h"], fila["a"]):
            por_equipo.setdefault(equipo, []).append(i)
    sal = np.full((len(indices), 5, X.shape[1] * 2), np.nan, dtype=np.float32)
    for n, i in enumerate(indices):
        p = hist.filas[i]
        for lado, equipo in enumerate((p["h"], p["a"])):
            candidatos = np.asarray(por_equipo[equipo])
            previos = candidatos[hist.t[candidatos] < p["t"] - fs.footystats.MARGEN_PARTIDO_S][-5:]
            if len(previos):
                sal[n, -len(previos):, lado*X.shape[1]:(lado+1)*X.shape[1]] = X[previos]
    return sal


def red(nombre, ancho, X, y, prueba):
    tf = import_module("tensorflow")
    tf.keras.backend.clear_session()
    tf.keras.utils.set_random_seed(17)
    imp = SimpleImputer(add_indicator=True, keep_empty_features=True)
    escala = StandardScaler()
    def transformar(a, ajustar=False):
        n, pasos, f = a.shape
        plano = a.reshape(n * pasos, f)
        plano = imp.fit_transform(plano) if ajustar else imp.transform(plano)
        plano = escala.fit_transform(plano) if ajustar else escala.transform(plano)
        return plano.reshape(n, pasos, -1)
    xx = transformar(X, True)
    capa = tf.keras.layers.LSTM if nombre == "lstm" else tf.keras.layers.GRU
    m = tf.keras.Sequential([tf.keras.Input(shape=xx.shape[1:]), capa(ancho),
                             tf.keras.layers.Dense(3, activation="softmax")])
    m.compile(optimizer=tf.keras.optimizers.Adam(.001), loss="sparse_categorical_crossentropy")
    m.fit(xx, y, epochs=10, batch_size=64, shuffle=False, verbose=0)
    return np.asarray(m(transformar(prueba), training=False))


def _perdidas(y, p):
    return -np.log(np.clip(p[np.arange(len(y)), y], 1e-9, 1))


def medir(y, p, temporadas=None):
    m = ml.metricas(y, p)
    k = p.shape[1]
    clase = p.argmax(1)
    precision, recall, f1, soporte = precision_recall_fscore_support(y, clase, labels=np.arange(k), zero_division=0)
    m.update(precision=precision.tolist(), recall=recall.tolist(), f1=f1.tolist(), soporte=soporte.tolist(),
             confusion=confusion_matrix(y, clase, labels=np.arange(k)).tolist())
    conf = p.max(1)
    acierto = clase == y
    bandas = np.minimum((conf * 10).astype(int), 9)
    m["calibracion"] = [{"intervalo": int(i), "n": int((bandas == i).sum()),
                          "predicho": float(conf[bandas == i].mean()), "observado": float(acierto[bandas == i].mean())}
                         for i in np.unique(bandas)]
    m["ece"] = sum(b["n"] * abs(b["predicho"] - b["observado"]) for b in m["calibracion"]) / len(y)
    # Bootstrap por bloques consecutivos para respetar dependencia local entre partidos.
    rng = np.random.default_rng(17)
    longitud = min(10, len(y))
    inicios = rng.integers(0, len(y), size=(250, int(np.ceil(len(y)/longitud))))
    indices = ((inicios[..., None] + np.arange(longitud)) % len(y)).reshape(250, -1)[:, :len(y)]
    m["ic95"] = {nombre: np.quantile(v[indices].mean(1), [.025, .975]).tolist()
                 for nombre, v in (("log_loss", _perdidas(y, p)), ("aciertos_pct", 100 * acierto))}
    if temporadas is not None:
        m["temporadas"] = {str(s): ml.metricas(y[temporadas == s], p[temporadas == s]) for s in np.unique(temporadas)}
    return m


def calibrar(nombre, p, y):
    logits = np.log(np.clip(p, 1e-8, 1))
    if nombre == "temperatura":
        t = minimize_scalar(lambda x: _perdidas(y, softmax(logits / x, axis=1)).mean(),
                            bounds=(.5, 3), method="bounded").x
        return float(t)
    reales = np.eye(p.shape[1])[y]
    if nombre == "isotonica":
        return [IsotonicRegression(out_of_bounds="clip").fit(p[:, i], reales[:, i]) for i in range(p.shape[1])]
    return LogisticRegression(C=1, max_iter=200).fit(logits, y)


def aplicar(nombre, ajuste, p):
    if nombre == "ninguna":
        return p
    if nombre == "temperatura":
        return softmax(np.log(np.clip(p, 1e-8, 1)) / ajuste, axis=1)
    if nombre == "platt":
        return ajuste.predict_proba(np.log(np.clip(p, 1e-8, 1)))
    q = np.clip(np.column_stack([m.predict(p[:, i]) for i, m in enumerate(ajuste)]), 1e-8, 1)
    return q / q.sum(1, keepdims=True)


def bivariada(lh, la, compartida):
    comun = np.minimum(compartida, .95 * np.minimum(lh, la))
    k = np.arange(fs.MAX_GOLES + 1)
    h = poisson.pmf(k[None, :], (lh-comun)[:, None])
    a = poisson.pmf(k[None, :], (la-comun)[:, None])
    c = poisson.pmf(k[None, :], comun[:, None])
    matriz = np.zeros((len(lh), len(k), len(k)))
    for i in k:
        matriz[:, i:, i:] += (h[:, :len(k)-i, None] * a[:, None, :len(k)-i]) * c[:, i, None, None]
    return matriz / matriz.sum((1, 2), keepdims=True)


def cortes(hist):
    return [int(np.searchsorted(hist.t, hist.t[int(hist.n * f)])) for f in (.55, .68, .80)] + [hist.n]


def cortes_por_cobertura(hist, conocidos):
    """Fija los cortes con calendario y elegibilidad de equipos, sin consultar marcadores de prueba."""
    preferidos = cortes(hist)
    candidatos = []
    for ini in (.40,.45,.50,.55):
        for cal in (.56,.60,.64,.68):
            for prueba in (.70,.75,.80,.83):
                puntos = [int(np.searchsorted(hist.t,hist.t[int(hist.n*f)])) for f in (ini,cal,prueba)]+[hist.n]
                tramos = [np.concatenate([idx for _,idx in parte]) if parte else np.array([],dtype=int)
                          for parte in (list(bloques(hist,conocidos,a,b)) for a,b in zip(puntos,puntos[1:]))]
                if len(tramos[0]) < 35 or len(tramos[1]) < 35 or len(tramos[2]) < 40:
                    continue
                centro = np.searchsorted(hist.t[tramos[1]],hist.t[tramos[1][len(tramos[1])//2]])
                if centro >= 20 and len(tramos[1])-centro >= 15:
                    distancia = sum(abs(x-y) for x,y in zip(puntos,preferidos))
                    candidatos.append((distancia,puntos))
    return min(candidatos)[1] if candidatos else preferidos


def bloques(hist, conocidos, inicio, fin):
    for i in range(inicio, fin, 100):
        previo, muestra = ml._muestra(hist, conocidos, i, min(i + 100, fin))
        if len(muestra):
            yield previo, muestra


def _fold(hist, X, clasicos, y, conocidos, previo, muestra, candidatos, plazo, mercado=None):
    base = ml.ajustar(hist, previo, clasicos, y, conocidos)
    lh, la = fs._lambdas(base["base"], hist, hist.h[muestra], hist.a[muestra])
    lh, la = np.clip(lh, .05, 8), np.clip(la, .05, 8)
    p = ml.candidatos(base, clasicos[muestra], lh, la)
    p["frecuencia"] = np.tile(base["frecuencia"], (len(muestra), 1))
    lamh, lama = fs._lambdas(base["base"], hist, hist.h[previo], hist.a[previo])
    compartida = float(np.clip(np.mean((hist.hg[previo]-lamh) * (hist.ag[previo]-lama)), 0, .5))
    matriz = bivariada(lh, la, compartida)
    p["poisson_bivariado"] = fs._probs_de_matriz(matriz)[:, :3]
    # Dos ajustes predefinidos cubren regularización y decaimiento dentro del presupuesto.
    alterno = fs._ajustar(hist, previo, 365, .1, "xg" if np.isfinite(hist.hx[previo]).mean() >= .7 else "goles")
    ph, pa = fs._lambdas(alterno, hist, hist.h[muestra], hist.a[muestra])
    p["dixon_coles_largo"] = fs._probs_de_matriz(fs._matriz(np.clip(ph,.05,8), np.clip(pa,.05,8)))[:, :3]
    tr = previo[conocidos[previo]]
    if len(np.unique(y[tr])) == 3:
        for nombre, parametro in candidatos:
            if monotonic() > plazo:
                raise TimeoutError("Se agotó el tiempo de evaluación")
            if nombre in ("lstm", "gru"):
                if len(tr) < MIN_RED or not ATENCION["tensorflow"]:
                    continue
                sec = secuencias(X, hist, np.r_[tr, muestra])
                probs = red(nombre, parametro, sec[:len(tr)], y[tr], sec[len(tr):])
            else:
                if nombre in ATENCION and not ATENCION[nombre]:
                    continue
                ajuste = modelo(nombre, parametro).fit(X[tr], y[tr])
                probs = ajuste.predict_proba(X[muestra])
            p[f"{nombre}:{parametro}"] = probs
    # Mercados deportivos coherentes, calculados sobre la distribución conjunta.
    mercados = {"dixon_coles": fs._matriz(lh, la), "poisson_bivariado": matriz,
                "poisson": fs._matriz(lh, la, rho=0)}
    conteos = {}
    objetivos = (*fs.ESTADISTICAS, "goles_2t")
    if mercado:
        raiz = raiz_mercado(mercado)
        objetivos = (raiz,) if raiz in objetivos else ()
    for nombre in objetivos:
        ajuste = ajustar_conteo(hist, previo, nombre)
        if ajuste:
            mod, dispersion, linea = ajuste
            h, v = fs._lambdas(mod, hist, hist.h[muestra], hist.a[muestra])
            conteos[nombre] = (h, v, dispersion, linea)
    return p, mercados, conteos


def raiz_mercado(mercado):
    if mercado == "resultado_1t":
        return "goles_1t"
    return mercado.removesuffix("_local").removesuffix("_visitante")


def ajustar_conteo(hist, previo, nombre):
    a, b = _objetivo_conteo(hist, nombre)
    ok = np.isfinite(a[previo]) & np.isfinite(b[previo])
    validos = previo[ok]
    if ok.mean() < fs.COBERTURA_EXTRA or len(validos) < fs.MIN_PARTIDOS_LIGA:
        return None
    if nombre == "goles_2t":
        ajuste = (fs._ajustar_objetivo(hist,validos,a[validos],b[validos],fs.VIDA_EXTRA,fs.ALFA_EXTRA), None)
    else:
        ajuste = fs._ajustar_conteo(hist, previo, nombre, fs.VIDA_EXTRA, fs.ALFA_EXTRA)
    if ajuste:
        modelo, dispersion = ajuste
        return modelo, dispersion, float(np.median(a[validos] + b[validos]))
    return None


def _objetivo_conteo(hist, nombre):
    if nombre != "goles_2t":
        return hist.stat[nombre]
    h1, a1 = hist.stat["goles_1t"]
    h2, a2 = hist.hg - h1, hist.ag - a1
    ok = (h2 >= 0) & (a2 >= 0)
    return np.where(ok,h2,np.nan), np.where(ok,a2,np.nan)


def _mercados(hist, folds, umbral=40):
    acum = {}
    def guardar(nombre, candidato, y, p):
        if len(y):
            acum.setdefault(nombre, {}).setdefault(candidato, []).append((y, p))
    for idx, _, matrices, conteos in folds:
        h, a = hist.hg[idx].astype(int), hist.ag[idx].astype(int)
        for candidato, M in matrices.items():
            probs = fs._probs_de_matriz(M)
            y = fs._resultados(hist, idx)
            for nombre, verdad, p in (
                ("ambos_marcan", y[:, 2], probs[:, 4]),
                ("doble_1x", y[:, 5], probs[:, 7]), ("doble_x2", y[:, 6], probs[:, 8]),
                ("doble_12", y[:, 7], probs[:, 9]),
                *((f"goles_{l}", (h+a > l).astype(int), M[:, (fs._I+fs._J)>l].sum(1)) for l in (.5,1.5,2.5,3.5,4.5)),
            ):
                guardar(nombre, candidato, verdad, np.column_stack((1-p, p)))
            k = fs.MAX_GOLES + 1
            guardar("marcador_exacto", candidato, np.minimum(h,k-1)*k + np.minimum(a,k-1), M.reshape(len(h), -1))
        for nombre, (lh, la, r, linea) in conteos.items():
            a, b = (v[idx] for v in _objetivo_conteo(hist,nombre))
            ok = np.isfinite(a) & np.isfinite(b)
            if nombre == "goles_1t":
                matriz = fs._matriz(lh, la)
                guardar("resultado_1t", "poisson", np.where(a[ok]>b[ok], 0, np.where(a[ok]==b[ok], 1, 2)),
                        fs._probs_de_matriz(matriz)[ok, :3])
                # El modelo de segundo tiempo se ajusta con los goles reales del segundo tiempo más abajo.
            guardar(nombre, "poisson_conteo", (a[ok]+b[ok] > linea).astype(int),
                    _bin(fs._p_mas((lh+la)[ok], r, linea)))
            if nombre in ("corners", "tarjetas"):
                for suf, real, esperado in (("local", a, lh), ("visitante", b, la)):
                    guardar(nombre+"_"+suf, "poisson_conteo", (real[ok] > linea/2).astype(int),
                            _bin(fs._p_mas(esperado[ok], None, linea/2)))
    salida = {}
    esperados = ("ambos_marcan", "doble_1x", "doble_x2", "doble_12", "marcador_exacto", "goles_1t",
                 "resultado_1t", "goles_2t", "corners", "corners_local", "corners_visitante", "tarjetas",
                 "tarjetas_local", "tarjetas_visitante", "tiros", "tiros_puerta", *(f"goles_{l}" for l in (.5,1.5,2.5,3.5,4.5)))
    total = sum(len(f[0]) for f in folds)
    for nombre in esperados:
        salida[nombre] = {"estado": "insuficiente", "muestra": 0, "cobertura": 0.0, "metricas": {}}
        for candidato, partes in acum.get(nombre, {}).items():
            y, p = (np.concatenate(v) for v in zip(*partes))
            salida[nombre].update(muestra=len(y), cobertura=len(y)/total if total else 0)
            if len(y) >= umbral:
                salida[nombre]["estado"] = "evaluado"
                salida[nombre]["metricas"][candidato] = ml.metricas(y, p)
    return salida


def _bin(p):
    return np.column_stack((1-p, p))


def evaluar(liga, hist, ruta, intentos=9, segundos=180, informar=lambda *_a, **_k: None,
            mercado=None, buscar_cortes=False):
    if hist.n < ml.MIN_PARTIDOS:
        return {"estado": "datos_insuficientes", "partidos": hist.n}
    clasicos, conocidos = ml.rasgos(hist)
    X = rasgos_liga.construir(hist)
    y = fs._resultados(hist, np.arange(hist.n))[:, 0]
    limites = cortes_por_cobertura(hist, conocidos) if buscar_cortes else cortes(hist)
    opciones = () if mercado else ESTIMADORES[:intentos]
    firmas = [(p.get("sid"), *(p.get(k) for k in ("id","t","h","a","hg","ag","h1","a1","ct")),
               *(p.get(k) for par in rasgos_liga.ESTADISTICAS for k in par)) for p in hist.filas]
    identificadores = [PROTOCOLO, opciones, ATENCION, firmas]
    if mercado:
        identificadores.append(mercado)
    if buscar_cortes and limites != cortes(hist):
        identificadores.append(limites)
    firma = hashlib.sha256(json.dumps(identificadores, default=str).encode()).hexdigest()[:24]
    reporte = ruta / "avanzado" / f"{firma}.json"
    previo = artefactos.leer(reporte)
    if previo.get("artefacto"):
        artefactos.escribir(ruta / ("mercado_" + mercado + ".json" if mercado else "avanzado.json"), previo)
        return previo
    plazo = monotonic() + segundos
    fases = ("seleccion", "calibracion", "prueba")
    tramos = []
    for fase, inicio, fin in zip(fases, limites, limites[1:]):
        if (ruta / "pausa").exists():
            return {"estado":"pausado","partidos":hist.n,"fase":fase}
        informar(fase, {"seleccion": 30, "calibracion": 52, "prueba": 74}[fase], partidos=hist.n)
        guardar = ruta / "avanzado" / f"{firma}-{fase}.json"
        checkpoint = artefactos.leer(guardar)
        guardados = checkpoint.get("folds", [])
        for numero, (entreno, muestra) in enumerate(bloques(hist, conocidos, inicio, fin)):
            if numero < len(guardados):
                continue
            if (ruta / "pausa").exists() or monotonic() > plazo:
                return {"estado": "pausado", "partidos": hist.n, "fase": fase}
            try:
                pred, mat, conteos = _fold(hist,X,clasicos,y,conocidos,entreno,muestra,opciones,plazo,mercado)
            except TimeoutError:
                return {"estado": "pausado", "partidos": hist.n, "fase": fase}
            guardados.append([muestra.tolist(), {k:v.tolist() for k,v in pred.items()},
                              {k:v.tolist() for k,v in mat.items()},
                              {k:[h.tolist(),a.tolist(),r,l] for k,(h,a,r,l) in conteos.items()}])
            artefactos.escribir(guardar, {"folds": guardados})
        tramos.append([(np.asarray(r[0]), {k: np.asarray(v) for k,v in r[1].items()},
                        {k: np.asarray(v) for k,v in r[2].items()},
                        {k: (np.asarray(v[0]),np.asarray(v[1]),v[2],v[3]) for k,v in r[3].items()})
                       for r in guardados])
    if any(not f for f in tramos):
        return {"estado": "datos_insuficientes", "partidos": hist.n}

    def agregar(folds):
        claves = set.intersection(*(set(f[1]) for f in folds))
        return np.concatenate([f[0] for f in folds]), {k: np.concatenate([f[1][k] for f in folds]) for k in sorted(claves)}

    (i_sel, sel), (i_cal, cal), (i_fin, fin) = (agregar(t) for t in tramos)
    if min(len(i_sel),len(i_cal)) < 35 or len(i_fin) < 40:
        return {"estado": "datos_insuficientes", "partidos": hist.n,
                "seleccion_n": len(i_sel), "calibracion_n": len(i_cal), "prueba_n": len(i_fin)}
    candidatos = sorted((set(sel) & set(cal)) - {"frecuencia"}, key=lambda k: (_perdidas(y[i_sel],sel[k]).mean(),k))
    mejores = candidatos[:3]
    peso = pila = None
    if len(mejores) >= 2:
        for k, fn in (("soft_voting", lambda p: np.mean([p[n] for n in mejores], axis=0)),):
            cal[k] = fn(cal)
            if all(n in fin for n in mejores):
                fin[k] = fn(fin)
        a, b = mejores[:2]
        peso = float(minimize_scalar(lambda w: _perdidas(y[i_sel],w*sel[a]+(1-w)*sel[b]).mean(),
                                     bounds=(0,1),method="bounded").x)
        pila = LogisticRegression(C=.3, max_iter=200).fit(np.hstack([sel[n] for n in mejores]),y[i_sel])
        cal["ponderado"] = peso*cal[a]+(1-peso)*cal[b]
        cal["stacking"] = pila.predict_proba(np.hstack([cal[n] for n in mejores]))
        if all(n in fin for n in mejores):
            fin["ponderado"] = peso*fin[a]+(1-peso)*fin[b]
            fin["stacking"] = pila.predict_proba(np.hstack([fin[n] for n in mejores]))
    # Ajuste de calibrador en la primera mitad de su tramo; decisión en la segunda.
    corte = int(np.searchsorted(hist.t[i_cal], hist.t[i_cal[len(i_cal)//2]]))
    if corte < 20 or len(i_cal)-corte < 15:
        return {"estado":"datos_insuficientes","partidos":hist.n,"calibracion_n":len(i_cal)}
    eleccion = []
    for k in (*mejores, "soft_voting", "ponderado", "stacking"):
        if k not in cal:
            continue
        opciones_cal = ["ninguna", "temperatura"]
        if corte >= MIN_CALIBRACION and len(np.unique(y[i_cal[:corte]])) == 3:
            opciones_cal += ["platt", "isotonica"]
        for nombre in opciones_cal:
            ajuste = None if nombre=="ninguna" else calibrar(nombre, cal[k][:corte], y[i_cal[:corte]])
            p = aplicar(nombre,ajuste,cal[k][corte:])
            eleccion.append((float(_perdidas(y[i_cal[corte:]],p).mean()),k,nombre,ajuste))
    _, candidato, metodo, ajuste = min(eleccion,key=lambda a:a[:3])
    if candidato in fin:
        fin["seleccion_calibrada"] = aplicar(metodo, ajuste, fin[candidato])
    activo = ml.manifiesto(liga)
    res = {"estado":"evaluado","firma":firma,"competicion":liga["nombre"],"partidos":hist.n,
           "candidato":candidato,"calibracion":metodo,"activo":activo.get("seleccion"),
           "decision":"conservado" if activo else "sin_activo",
           "motivo":"La prueba retrospectiva no autoriza reemplazar un artefacto activo. Se necesita evidencia posterior a su corte.",
           "cortes_unix":[int(hist.t[min(i,hist.n-1)]) for i in limites],
           "seleccion_n":len(i_sel),"calibracion_n":len(i_cal),"prueba_n":len(i_fin),
           "metricas":{k:medir(y[i_fin],p,hist.sid[i_fin]) for k,p in fin.items()},
           "mercados":_mercados(hist,tramos[-1]),
           "disponibilidad":{**ATENCION,"neuronales_minimo_bloque":MIN_RED},
           "cuotas":{"estado":"sin_fecha_verificable","motivo":"La caché histórica no contiene el instante de captura de las cuotas."}}
    eleccion_mercado = _mercados(hist,tramos[0])
    for nombre, resultados in res["mercados"].items():
        validas = eleccion_mercado[nombre]["metricas"]
        if validas:
            resultados["candidato"] = min(validas,key=lambda k:validas[k]["log_loss"])
    if mercado:
        res["mercados"] = {mercado:res["mercados"][mercado]}
        res["candidato"] = res["mercados"][mercado].get("candidato","sin evidencia")
        if res["candidato"] in res["mercados"][mercado]["metricas"] and monotonic() <= plazo:
            res["artefacto"] = persistir_mercado(hist, clasicos, y, conocidos, limites[2], mercado, res["candidato"], reporte)
    if not mercado and monotonic() <= plazo and "seleccion_calibrada" in res["metricas"]:
        receta = {"candidato":candidato,"miembros":mejores,"peso":peso,"pila":pila,
                  "calibracion":metodo,"calibrador":ajuste}
        res["artefacto"] = persistir_candidato(liga,hist,X,clasicos,y,conocidos,limites[2],receta,res,ruta)
    artefactos.escribir(reporte,res)
    artefactos.escribir(ruta / ("mercado_" + mercado + ".json" if mercado else "avanzado.json"),res)
    return res



def persistir_mercado(hist, clasicos, y, conocidos, corte, mercado, candidato, reporte):
    previo = hist.antes_de(hist.t[corte])
    raiz = raiz_mercado(mercado)
    paquete = {"mercado": mercado, "candidato": candidato, "equipos": hist.equipos, "sklearn": ml.sklearn_version}
    if raiz in (*fs.ESTADISTICAS, "goles_2t"):
        ajuste = ajustar_conteo(hist, previo, raiz)
        if not ajuste:
            return {"estado": "datos_insuficientes"}
        paquete["ajuste"] = ajuste
    else:
        modelo = ml.ajustar(hist, previo, clasicos, y, conocidos)["base"]
        paquete["ajuste"] = modelo
        if candidato == "poisson_bivariado":
            local, visita = fs._lambdas(modelo, hist, hist.h[previo], hist.a[previo])
            paquete["compartida"] = float(np.clip(np.mean((hist.hg[previo]-local) * (hist.ag[previo]-visita)),0,.5))
    path = reporte.with_suffix(".joblib")
    guardar_paquete(paquete, path)
    return {"estado": "guardado_para_evaluacion", "version": reporte.stem, "partidos": len(previo),
            "hasta_unix": int(hist.t[previo[-1]]), "sha256": artefactos.huella(path)}


def guardar_paquete(paquete, path):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporal = Path(f.name)
    try:
        joblib.dump(paquete, temporal, compress=3)
        temporal.replace(path)
        artefactos.aprobar_generado(path)
    finally:
        temporal.unlink(missing_ok=True)


def persistir_candidato(liga,hist,X,clasicos,y,conocidos,corte,receta,res,ruta):
    elegido = receta["candidato"]
    componentes = receta["miembros"] if elegido in ("soft_voting","ponderado","stacking") else [elegido]
    if any(n.startswith(("lstm:", "gru:")) for n in componentes):
        return {"estado":"solo_evaluacion_neuronal"}
    previo = hist.antes_de(hist.t[corte])
    modelos = ml.ajustar(hist,previo,clasicos,y,conocidos,extras=True)
    entreno = previo[conocidos[previo]]
    aprendidos = {}
    for nombre in componentes:
        familia, sep, parametro = nombre.partition(":")
        if sep:
            valor = float(parametro) if familia == "logistica" else int(parametro)
            aprendidos[nombre] = modelo(familia,valor).fit(X[entreno],y[entreno])
    forma = ml.FormaElo()
    filas = [hist.filas[i] for i in previo]
    for p in filas:
        forma.actualizar(p)
    paquete = {"modelos":modelos,"equipos":hist.equipos,"forma":forma.__dict__,
               "cobertura":{k:float((np.isfinite(a[previo])&np.isfinite(b[previo])).mean()) for k,(a,b) in hist.stat.items()},
               "avanzado":{"receta":receta,"estimadores":aprendidos,"filas":filas}}
    if "dixon_coles_largo" in componentes:
        paquete["avanzado"]["alterno"] = fs._ajustar(hist,previo,365,.1,"xg" if np.isfinite(hist.hx[previo]).mean()>=.7 else "goles")
    if "poisson_bivariado" in componentes:
        lh,la = fs._lambdas(modelos["base"],hist,hist.h[previo],hist.a[previo])
        paquete["avanzado"]["compartida"] = float(np.clip(np.mean((hist.hg[previo]-lh)*(hist.ag[previo]-la)),0,.5))
    version = res["firma"]
    path = ruta / f"{version}.joblib"
    guardar_paquete(paquete, path)
    meta = {"version":version,"formato":ml.FORMATO,"sklearn":ml.sklearn_version,"sha256":artefactos.huella(path),
            "seleccion":"seleccion_calibrada","candidato":elegido,"promovible":False,"partidos":len(previo),
            "generado":fs.reloj.ahora(),"desde_unix":int(hist.t[previo[0]]),"hasta_unix":int(hist.t[previo[-1]]),
            "desde_prueba":int(hist.t[corte]),"hasta_prueba":int(hist.t[-1]),"metricas":res["metricas"],
            "temporadas":sorted(set(int(hist.sid[i]) for i in previo)),"vigente_desde":fs.reloj.ahora(),
            "firmas":ml.huellas(fs.Historial(filas))}
    from datetime import datetime, timezone
    meta["generado"] = datetime.now(timezone.utc).isoformat()
    artefactos.escribir(ruta/f"{version}.json",meta)
    artefactos.escribir(ruta/"sombra.json",meta)
    return {"estado":"sombra","version":version}


def pronosticar_avanzado(paquete,hist,partido,forma,eq,local,visita,lh,la):
    datos = paquete["avanzado"]
    receta = datos["receta"]
    filas = {p["id"]:p for p in datos["filas"]}
    filas.update({p["id"]:p for p in hist.filas})
    X = rasgos_liga.para_partido(sorted(filas.values(),key=lambda p:(p["t"],p["id"])),partido)
    candidatos = ml.candidatos(paquete["modelos"],np.array([forma.vector(partido["h"],partido["a"])]),lh,la)
    if "alterno" in datos:
        a,b = fs._lambdas(datos["alterno"],eq,local,visita)
        candidatos["dixon_coles_largo"] = fs._probs_de_matriz(fs._matriz(np.clip(a,.05,8),np.clip(b,.05,8)))[:,:3]
    if "compartida" in datos:
        candidatos["poisson_bivariado"] = fs._probs_de_matriz(bivariada(lh,la,datos["compartida"]))[:,:3]
    candidatos.update({k:m.predict_proba(X) for k,m in datos["estimadores"].items()})
    elegido = receta["candidato"]
    miembros = receta["miembros"]
    if elegido == "soft_voting":
        p = np.mean([candidatos[n] for n in miembros],axis=0)
    elif elegido == "ponderado":
        p = receta["peso"]*candidatos[miembros[0]]+(1-receta["peso"])*candidatos[miembros[1]]
    elif elegido == "stacking":
        p = receta["pila"].predict_proba(np.hstack([candidatos[n] for n in miembros]))
    else:
        p = candidatos[elegido]
    return aplicar(receta["calibracion"],receta["calibrador"],p)[0]
