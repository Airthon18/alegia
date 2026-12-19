"""Registro inmutable de pronósticos reales y liquidación con resultados confirmados."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import math
import sqlite3

import footystats
import reloj
from estados_partido import LIMA


@contextmanager
def conexion():
    ruta = footystats.CACHE_DIR / "predicciones_reales.sqlite3"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ruta, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS pronosticos (
            id TEXT PRIMARY KEY, partido INTEGER NOT NULL, temporada INTEGER NOT NULL,
            liga TEXT NOT NULL, generado REAL NOT NULL, inicio INTEGER NOT NULL,
            version TEXT NOT NULL, modelo TEXT NOT NULL, mercado TEXT NOT NULL,
            probabilidades TEXT NOT NULL, cuotas TEXT,
            CHECK (generado < inicio)
        );
        CREATE INDEX IF NOT EXISTS pronostico_partido ON pronosticos(partido);
        CREATE TABLE IF NOT EXISTS cuotas_capturadas (
            partido INTEGER NOT NULL, mercado TEXT NOT NULL, capturada REAL NOT NULL,
            inicio INTEGER NOT NULL, cuotas TEXT NOT NULL,
            PRIMARY KEY(partido,mercado,capturada), CHECK(capturada<inicio)
        );
        CREATE TABLE IF NOT EXISTS evaluaciones (
            pronostico TEXT PRIMARY KEY REFERENCES pronosticos(id),
            resultado TEXT NOT NULL, evaluado REAL NOT NULL, acierto INTEGER NOT NULL,
            perdida REAL NOT NULL, brier REAL NOT NULL, apuesta REAL, beneficio REAL,
            perdida_cuotas REAL, brier_cuotas REAL
        );
        CREATE TABLE IF NOT EXISTS comparaciones (
            partido INTEGER NOT NULL, liga TEXT NOT NULL, activo TEXT NOT NULL, candidato TEXT NOT NULL,
            inicio INTEGER NOT NULL, generado REAL NOT NULL, anterior TEXT NOT NULL, propuesta TEXT NOT NULL,
            PRIMARY KEY(partido,activo,candidato), CHECK(generado<inicio)
        );
        CREATE TABLE IF NOT EXISTS pares_mercado (
            partido INTEGER NOT NULL, liga TEXT NOT NULL, grupo TEXT NOT NULL, mercado TEXT NOT NULL,
            anterior_version TEXT NOT NULL, propuesta_version TEXT NOT NULL,
            generado REAL NOT NULL, inicio INTEGER NOT NULL, anterior TEXT NOT NULL, propuesta TEXT NOT NULL,
            PRIMARY KEY(partido,mercado,anterior_version,propuesta_version), CHECK(generado<inicio)
        );
        CREATE TABLE IF NOT EXISTS resultados_mercado (
            partido INTEGER NOT NULL, mercado TEXT NOT NULL, resultado TEXT NOT NULL,
            PRIMARY KEY(partido,mercado)
        );
        CREATE TABLE IF NOT EXISTS resultados_competicion (
            partido INTEGER PRIMARY KEY, resultado TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS pronostico_inmutable_update
        BEFORE UPDATE ON pronosticos BEGIN SELECT RAISE(ABORT,'pronostico inmutable'); END;
        CREATE TRIGGER IF NOT EXISTS pronostico_inmutable_delete
        BEFORE DELETE ON pronosticos BEGIN SELECT RAISE(ABORT,'pronostico inmutable'); END;
        """)
        with db:
            yield db
    finally:
        db.close()


def mercados(datos):
    for clave in ("resultado_1x2", "mas_2_5", "ambos_marcan"):
        if p := datos.get(clave):
            yield clave, p
    m = datos.get("mercados") or {}
    if p := m.get("doble_oportunidad"):
        for k, v in p.items():
            yield "doble:" + k, {"si": v, "no": 1-v}
    if m.get("marcadores"):
        p = {f"{x['local']}-{x['visitante']}": x["p"] for x in m["marcadores"]}
        yield "marcador", {**p, "otro": max(0, 1-sum(p.values()))}
    for d in m.get("goles_totales") or []:
        if d["linea"] != 2.5 or not datos.get("mas_2_5"):
            yield f"goles:{d['linea']}", {"si":d["mas"], "no":d["menos"]}
    for k in ("corners", "tarjetas", "tiros", "tiros_puerta", "corners_local", "corners_visitante",
              "tarjetas_local", "tarjetas_visitante", "goles_2t"):
        for d in (m.get(k) or {}).get("lineas", []):
            yield f"{k}:{d['linea']}", {"si":d["mas"], "no":d["menos"]}
    if p := m.get("primer_tiempo"):
        yield "resultado_1t", p["resultado"]
        for l, k in ((.5, "mas_0_5"), (1.5, "mas_1_5")):
            yield f"goles_1t:{l}", {"si":p[k], "no":1-p[k]}


def registrar(partido, temporada, generado, datos, cuotas=None):
    if partido["t"] <= generado or partido.get("s") != "incomplete":
        return 0
    info = datos["modelo"]
    modalidades = {**dict(mercados(datos)),**datos.get("mercados_fijos",{})}
    if not modalidades:
        return 0
    registros = []
    capturas = []
    fuente = partido.get("q_prev", {})
    capturada = partido.get("q_t")
    referencias = {
        "resultado_1x2": dict(zip(("local","empate","visitante"), (fuente.get(k) for k in ("1","x","2")))),
        "mas_2_5": {"si": fuente.get("o25"), "no": fuente.get("u25")},
        "ambos_marcan": {"si": fuente.get("by"), "no": fuente.get("bn")},
    }
    for mercado, probabilidades in modalidades.items():
        total = sum(probabilidades.values())
        if not 0.995 <= total <= 1.005 or any(not 0 <= v <= 1 for v in probabilidades.values()):
            continue
        p = json.dumps({k:v/total for k,v in probabilidades.items()},sort_keys=True)
        identidad = json.dumps([partido["id"], mercado])
        uid = hashlib.sha256(identidad.encode()).hexdigest()
        referencia = referencias.get(mercado)
        q = None
        if capturada is not None and capturada <= generado and referencia and all(
            v is not None and math.isfinite(v) and v > 1 for v in referencia.values()
        ):
            q = json.dumps(referencia)
            capturas.append((partido["id"], mercado, capturada, partido["t"], q))
        elif cuotas and mercado == "resultado_1x2":
            q = json.dumps(cuotas)
        grupo = mercado.split(":")[0].removesuffix("_local").removesuffix("_visitante")
        if grupo == "resultado_1t":
            grupo = "goles_1t"
        version = (datos.get("versiones_mercado") or {}).get(grupo)
        registros.append((uid, partido["id"], temporada, info["competicion"], generado, partido["t"],
                          version or info["version"], "especializado" if version else info["metodo"], mercado, p, q))
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        db.executemany("INSERT OR IGNORE INTO cuotas_capturadas VALUES (?,?,?,?,?)", capturas)
        n = db.total_changes
        db.executemany("""INSERT OR IGNORE INTO pronosticos
            SELECT ?,?,?,?,?,?,?,?,?,?,? WHERE NOT EXISTS
            (SELECT 1 FROM pronosticos WHERE partido=? AND mercado=?)""",
            [(*r, r[1], r[8]) for r in registros])
        return db.total_changes - n


def _par(p, a, b):
    h, v = p.get(a), p.get(b)
    return (h, v) if h is not None and v is not None and h >= 0 and v >= 0 else None


def _resultado(mercado, p, probabilidades):
    parcial = _par(p,"h1","a1")
    h,v = p["hg"],p["ag"]
    if mercado == "resultado_1x2":
        return "local" if h>v else "visitante" if v>h else "empate"
    if mercado == "resultado_1t" and parcial:
        return "local" if parcial[0]>parcial[1] else "visitante" if parcial[1]>parcial[0] else "empate"
    if mercado == "marcador":
        real = f"{int(h)}-{int(v)}"
        return real if real in probabilidades else "otro"
    if mercado in ("mas_2_5","ambos_marcan"):
        return "si" if (h+v>2.5 if mercado=="mas_2_5" else h>0 and v>0) else "no"
    if ":" not in mercado:
        return None
    nombre, linea = mercado.split(":")
    if nombre == "doble":
        si = {"1x":h>=v, "x2":v>=h, "12":h!=v}[linea]
        return "si" if si else "no"
    partes = {"corners":("hc","ac"),"tarjetas":("hk","ak"),
              "tiros":("hs","as"),"tiros_puerta":("hq","aq")}
    base = nombre.removesuffix("_local").removesuffix("_visitante")
    par = (h,v) if base=="goles" else parcial if base=="goles_1t" else (
        (h-parcial[0], v-parcial[1]) if parcial and h>=parcial[0] and v>=parcial[1] else None
    ) if base=="goles_2t" else _par(p,*partes[base]) if base in partes else None
    if base == "tarjetas":
        par = footystats.tarjetas_disponibles(p)
    if par is None or None in par:
        return None
    valor = par[0] if nombre.endswith("_local") else par[1] if nombre.endswith("_visitante") else sum(par)
    return "si" if valor > float(linea) else "no"


def _puntuacion(p, y):
    return -math.log(max(p[y], 1e-9)), sum((v - float(k == y))**2 for k,v in p.items())


def confirmar(partidos, ahora):
    ruta = footystats.CACHE_DIR / "predicciones_reales.sqlite3"
    if not ruta.exists():
        return 0
    final = {p["id"]: p for p in partidos
             if p.get("s") == "complete" and p["t"] < ahora and _par(p,"hg","ag")}
    if not final:
        return 0
    registros = []
    with conexion() as db:
        lista = list(final)
        for i in range(0,len(lista),400):
            ids = lista[i:i+400]
            sql = "SELECT p.* FROM pronosticos p LEFT JOIN evaluaciones e ON e.pronostico=p.id WHERE e.pronostico IS NULL AND p.partido IN ("+",".join("?" for _ in ids)+")"
            for row in db.execute(sql,ids):
                p = json.loads(row["probabilidades"])
                y = _resultado(row["mercado"],final[row["partido"]],p)
                if y is None:
                    continue
                perdida, brier = _puntuacion(p,y)
                apuesta = beneficio = perdida_q = brier_q = None
                if row["cuotas"]:
                    q = json.loads(row["cuotas"])
                    inv = {k:1/v for k,v in q.items()}
                    inv = {k:v/sum(inv.values()) for k,v in inv.items()}
                    perdida_q,brier_q = _puntuacion(inv,y)
                    opcion = max(q,key=lambda k:p[k]*q[k]-1)
                    if p[opcion]*q[opcion] > 1.05:
                        apuesta, beneficio = 1.0, q[opcion]-1 if y==opcion else -1.0
                registros.append((row["id"],y,ahora,int(max(p,key=p.get)==y),perdida,brier,
                                  apuesta,beneficio,perdida_q,brier_q))
            resultados_mercado = []
            for row in db.execute("SELECT DISTINCT partido,mercado FROM pares_mercado WHERE partido IN ("+
                                  ",".join("?" for _ in ids)+")",ids):
                y = _resultado(row["mercado"],final[row["partido"]],{})
                if y is not None:
                    resultados_mercado.append((row["partido"],row["mercado"],y))
            db.executemany("INSERT OR IGNORE INTO resultados_mercado VALUES (?,?,?)",resultados_mercado)
        resultados = [(pid,"local" if p["hg"]>p["ag"] else "visitante" if p["hg"]<p["ag"] else "empate") for pid,p in final.items()]
        db.executemany("INSERT OR IGNORE INTO resultados_competicion VALUES (?,?)",resultados)
        n = db.total_changes
        db.executemany("INSERT OR IGNORE INTO evaluaciones VALUES (?,?,?,?,?,?,?,?,?,?)",registros)
        return db.total_changes - n


def comparar_sombra(partido, generado, anterior, candidato, p):
    if generado >= partido["t"] or partido.get("s") != "incomplete":
        return
    a = json.dumps(anterior["resultado_1x2"])
    b = json.dumps(dict(zip(("local","empate","visitante"),map(float,p))))
    with conexion() as db:
        db.execute("INSERT OR IGNORE INTO comparaciones VALUES (?,?,?,?,?,?,?,?)",
                   (partido["id"],anterior["modelo"]["competicion"],anterior["modelo"]["version"],
                    candidato,partido["t"],generado,a,b))


def medir_sombra(liga, version_activa, version_candidata):
    if not (footystats.CACHE_DIR / "predicciones_reales.sqlite3").exists():
        return {"n":0,"aceptada":False}
    with conexion() as db:
        filas = list(db.execute("SELECT c.*,r.resultado FROM comparaciones c JOIN resultados_competicion r ON r.partido=c.partido "
                                "WHERE c.liga=? AND c.activo=? AND c.candidato=? ORDER BY c.inicio,c.partido",
                                (liga,version_activa,version_candidata)))
    return evaluar_pares(filas, ("local","empate","visitante"))


def registrar_pares_mercado(partido, generado, liga, grupo, anterior, propuesta, base, candidato):
    if partido["t"] <= generado or partido.get("s") != "incomplete":
        return
    registros = []
    for mercado in base.keys() & candidato.keys():
        claves = ("local","empate","visitante") if mercado == "resultado_1t" else ("no","si")
        a,b = (json.dumps(dict(zip(claves,map(float,m[mercado][0])))) for m in (base,candidato))
        registros.append((partido["id"],liga,grupo,mercado,anterior,propuesta,generado,partido["t"],a,b))
    with conexion() as db:
        db.executemany("INSERT OR IGNORE INTO pares_mercado VALUES (?,?,?,?,?,?,?,?,?,?)",registros)


def medir_mercado(liga, grupo, anterior, propuesta):
    if not (footystats.CACHE_DIR / "predicciones_reales.sqlite3").exists():
        return {}
    with conexion() as db:
        filas = list(db.execute("""SELECT p.*, r.resultado FROM pares_mercado p JOIN resultados_mercado r
            ON r.partido=p.partido AND r.mercado=p.mercado WHERE p.liga=? AND p.grupo=? AND
            p.anterior_version=? AND p.propuesta_version=? ORDER BY p.inicio,p.partido""",
            (liga,grupo,anterior,propuesta)))
    por_mercado = {}
    for fila in filas:
        por_mercado.setdefault(fila["mercado"],[]).append(fila)
    return {k:evaluar_pares(v, ("local","empate","visitante") if k=="resultado_1t" else ("no","si"))
            for k,v in por_mercado.items()}


def evaluar_pares(filas, clases):
    n = len(filas)
    if n < 80:
        return {"n":n,"aceptada":False}
    import numpy as np
    from evaluacion_liga import medir
    y = np.array([clases.index(r["resultado"]) for r in filas])
    matrices = [np.array([[json.loads(r[k])[c] for c in clases] for r in filas]) for k in ("anterior","propuesta")]
    antes,nuevo = (medir(y,m) for m in matrices)
    p,q = (np.clip(m[np.arange(n),y],1e-9,1) for m in matrices)
    d = np.log(q)-np.log(p)
    rng = np.random.default_rng(17)
    iid = ((rng.integers(0,n,(350,(n+9)//10))[...,None]+np.arange(10))%n).reshape(350,-1)[:,:n]
    inferior = float(np.quantile(d[iid].mean(1),.025))
    aceptada = (inferior>0 and nuevo["brier"]<antes["brier"] and nuevo["ece"]<=antes["ece"]+.01
                and all(v.mean()>0 for v in np.array_split(d,2)))
    return {"n":n,"aceptada":bool(aceptada),"ic_inferior":inferior,"activo":antes,"candidato":nuevo}


def temporadas_pendientes(ahora):
    if not (footystats.CACHE_DIR / "predicciones_reales.sqlite3").exists():
        return []
    with conexion() as db:
        return [r[0] for r in db.execute(
            "SELECT DISTINCT p.temporada FROM pronosticos p LEFT JOIN evaluaciones e ON e.pronostico=p.id "
            "WHERE e.pronostico IS NULL AND p.inicio BETWEEN ? AND ? ORDER BY p.temporada",
            (ahora-30*86400,ahora-3*3600),
        )]


def ultimas(limite=50):
    if not (footystats.CACHE_DIR / "predicciones_reales.sqlite3").exists():
        return []
    with conexion() as db:
        filas = db.execute("SELECT p.*,e.resultado,e.acierto,e.perdida,e.brier,e.evaluado "
                           "FROM pronosticos p LEFT JOIN evaluaciones e ON e.pronostico=p.id "
                           "ORDER BY p.generado DESC LIMIT ?",(limite,))
        return [{**dict(r),"probabilidades":json.loads(r["probabilidades"]),
                 "cuotas":json.loads(r["cuotas"]) if r["cuotas"] else None,
                 "estado":"evaluada" if r["evaluado"] else "pendiente"} for r in filas]


def comparar_cuotas(filas):
    import numpy as np
    from evaluacion_liga import medir

    por_mercado = {}
    for fila in filas:
        por_mercado.setdefault(fila["mercado"],[]).append(fila)
    comparacion = {}
    for mercado,eventos in por_mercado.items():
        clases = sorted(json.loads(eventos[0]["cuotas"]))
        y = np.array([clases.index(f["resultado"]) for f in eventos])
        modelo = np.array([[json.loads(f["probabilidades"])[k] for k in clases] for f in eventos])
        precios = np.array([[json.loads(f["cuotas"])[k] for k in clases] for f in eventos])
        implicitas = 1/precios
        implicitas /= implicitas.sum(1,keepdims=True)
        comparacion[mercado] = {"n":len(y),"modelo":medir(y,modelo),"mercado":medir(y,implicitas),
                                "valor_esperado_maximo_medio":float(np.mean((modelo*precios-1).max(1)))}
    return comparacion


def resumen(dias=90):
    if not (footystats.CACHE_DIR / "predicciones_reales.sqlite3").exists():
        return {"registradas":0,"evaluadas":0,"partidos_hoy":0,"acertadas":0,
                "ligas":[],"mercados":[],"evolucion":{},"alertas":[],"cuotas":None}
    with conexion() as db:
        total = db.execute("SELECT COUNT(*) FROM pronosticos").fetchone()[0]
        evaluadas, acertadas = db.execute("SELECT COUNT(*),COALESCE(SUM(acierto),0) FROM evaluaciones").fetchone()
        inicio_hoy = datetime.fromtimestamp(reloj.ahora(),LIMA).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
        partidos_hoy = db.execute("SELECT COUNT(DISTINCT partido) FROM pronosticos WHERE generado>=? AND mercado='resultado_1x2'",
                                  (inicio_hoy,)).fetchone()[0]
        cols = "count(*) n, sum(e.acierto) aciertos, avg(e.perdida) log_loss, avg(e.brier) brier"
        tabla = " FROM pronosticos p JOIN evaluaciones e ON e.pronostico=p.id"
        grupos = {nombre:[dict(r) for r in db.execute(f"SELECT p.{campo} clave,{cols}"+tabla+
                  f" GROUP BY p.{campo} ORDER BY n DESC")] for nombre,campo in (("ligas","liga"),("mercados","mercado"))}
        filas = [dict(r) for r in db.execute("SELECT p.generado,e.acierto,e.perdida,e.brier,p.liga,p.mercado"+tabla+
                                            " WHERE p.generado >= unixepoch('now',?)",(f"-{dias} days",))]
        cuotas_pareadas = list(db.execute("SELECT p.mercado,p.probabilidades,p.cuotas,e.resultado"+tabla+
                                         " WHERE e.perdida_cuotas IS NOT NULL ORDER BY p.generado"))
        cuotas = dict(db.execute("SELECT count(e.perdida_cuotas) n,avg(e.perdida_cuotas) log_loss,avg(e.brier_cuotas) brier,"
                                 "avg(CASE WHEN e.perdida_cuotas IS NOT NULL THEN e.perdida END) log_loss_modelo,"
                                 "avg(CASE WHEN e.brier_cuotas IS NOT NULL THEN e.brier END) brier_modelo,"
                                 "sum(e.apuesta) unidades,sum(e.beneficio) beneficio,min(e.beneficio) peor,"
                                 "avg(e.beneficio*e.beneficio)-avg(e.beneficio)*avg(e.beneficio) varianza"+tabla).fetchone())
    if cuotas_pareadas:
        cuotas["comparacion_por_mercado"] = comparar_cuotas(cuotas_pareadas)
    evolucion = {"diaria":{},"semanal":{},"mensual":{}}
    por_liga = {}
    for r in filas:
        t = datetime.fromtimestamp(r["generado"],LIMA)
        for periodo, clave in zip(evolucion,(t.strftime("%Y-%m-%d"),f"{t.isocalendar().year}-W{t.isocalendar().week:02d}",t.strftime("%Y-%m"))):
            s = evolucion[periodo].setdefault(clave,{"n":0,"aciertos":0,"log_loss":0.0,"brier":0.0})
            s["n"]+=1
            s["aciertos"]+=r["acierto"]
            s["log_loss"]+=r["perdida"]
            s["brier"]+=r["brier"]
        if r["mercado"] == "resultado_1x2":
            por_liga.setdefault(r["liga"],[]).append(r)
    for grupos_tiempo in evolucion.values():
        for v in grupos_tiempo.values():
            for k in ("log_loss","brier"):
                v[k]/=v["n"]
    alertas = []
    for liga, eventos in por_liga.items():
        eventos.sort(key=lambda r:r["generado"])
        if len(eventos)>=60:
            previo,reciente = (sum(r["perdida"] for r in tramo)/30 for tramo in (eventos[-60:-30],eventos[-30:]))
            if reciente-previo >= .08:
                alertas.append({"liga":liga,"previo":previo,"reciente":reciente,"muestra_por_bloque":30})
    return {"registradas":total,"evaluadas":evaluadas,"partidos_hoy":partidos_hoy,"acertadas":acertadas,**grupos,"evolucion":evolucion,"alertas":alertas,"cuotas":cuotas}
