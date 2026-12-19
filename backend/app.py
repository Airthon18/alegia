"""
PrediLiga API — multi-agente híbrida.

Archivos esperados en la misma carpeta:
    ia.py     -> panel multiagente (debatir_prediccion, conversar_general)
    model.py  -> modelo ML de La Liga (predecir_partidos, obtener_equipos) + laliga_es_final.csv
    .env      -> claves y configuración (ver .env.example)
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import csv
import difflib
import logging
import os
import re
import unicodedata
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal
from importlib.util import find_spec, module_from_spec, spec_from_file_location
from threading import Lock

from configuracion_segura import cargar

cargar()

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import agenda
import artefactos
import operacion
import presentacion
import proteccion
import admin_operaciones
import db
from estados_partido import dia_lima, EN_VIVO
import api_football
import en_vivo
import footystats
import prediccion_fs
import pronosticos_previos
import reloj
import vinculos
from footystats import FootyStatsError
from ia import conversar_general, debatir_prediccion, estado_proveedores
import vivo_modelo
from noticias import obtener_noticias

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("prediliga")

# ─────────────────────────────────────────────
#  CONFIGURACIÓN (todo por variables de entorno)
# ─────────────────────────────────────────────
PRODUCCION = os.environ.get("ALEGIA_ENTORNO")=="produccion"
CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ORIGINS",
        "https://alegia.site" if PRODUCCION else
        "http://localhost:8080,http://127.0.0.1:8080,http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if o.strip()
]

if PRODUCCION and (not CORS_ORIGINS or any(
    not re.fullmatch(r"https://[a-zA-Z0-9.-]+",o) or o.lower().endswith("localhost")
    for o in CORS_ORIGINS
)):
    raise ValueError("Configura orígenes HTTPS exactos para producción")

ERROR_INTERNO = "Error interno del servidor"

# ─────────────────────────────────────────────
#  MODELOS DE ENTRADA
# ─────────────────────────────────────────────
class ChatIARequest(BaseModel):
    user_id: int = 0  # ya no se usa: el usuario se identifica por el token de Supabase
    mensaje: str = Field(min_length=1, max_length=2000)
    historial: list = Field(default_factory=list,max_length=20)  # Se admite el formato anterior.


class EquiposRequest(BaseModel):
    local: str = Field(min_length=1, max_length=60)
    visitante: str = Field(min_length=1, max_length=60)


class DebateRequest(BaseModel):
    local: str = Field(min_length=1, max_length=60)
    visitante: str = Field(min_length=1, max_length=60)
    user_id: int = 0  # ya no se usa: el usuario se identifica por el token de Supabase


# ─────────────────────────────────────────────
#  RESOLUCIÓN DE EQUIPOS DE LA LIGA
# ─────────────────────────────────────────────
_STOP = {"fc", "cf", "cd", "ud", "de", "la", "el", "club", "sad"}


def _norm(texto: str) -> str:
    """Minúsculas, sin tildes ni signos: 'Atlético  de Madrid!' -> 'atletico de madrid'."""
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


_modelo_lock = Lock()
_modelo_cargado = None
_version_cargada = None


def predecir_partidos(local: str, visitante: str):
    global _modelo_cargado, _version_cargada
    with _modelo_lock:
        version = artefactos.activo().get("version")
        if _modelo_cargado is None or version != _version_cargada:
            spec = spec_from_file_location("alegia_modelo_activo", Path(__file__).with_name("model.py"))
            modulo = module_from_spec(spec)
            spec.loader.exec_module(modulo)
            _modelo_cargado, _version_cargada = modulo, version
        return _modelo_cargado.predecir_partidos(local, visitante)


def resolver_equipo(nombre: str) -> str | None:
    """
    Devuelve el nombre oficial del equipo de La Liga, o None si no es de La Liga o es ambiguo
    (en ese caso el endpoint pasa al modo libre, p. ej. selecciones o Champions).

    Antes, cualquier palabra suelta ("real", "de", "fc") coincidía con el primer equipo que la
    contuviera. Ahora una palabra solo vale si identifica a un único equipo.
    """
    q = _norm(nombre)
    if not q:
        return None
    norm = {eq: _norm(eq) for eq in equipos()}

    # 1. nombre completo exacto
    for eq, n in norm.items():
        if n == q:
            return eq

    # 2. los términos significativos de la consulta identifican a un único equipo
    tokens = [t for t in q.split() if t not in _STOP and len(t) >= 3]
    if tokens:
        candidatos = [eq for eq, n in norm.items() if all(t in n.split() for t in tokens)]
        if len(candidatos) == 1:
            return candidatos[0]
        if len(candidatos) > 1:
            return None  # ambiguo ("real", "madrid"...)

    # 3. error tipográfico, con umbral alto para no cruzar nombres ajenos (Francia -> Valencia)
    cercano = difflib.get_close_matches(q, list(norm.values()), n=1, cutoff=0.75)
    if cercano:
        return next(eq for eq, n in norm.items() if n == cercano[0])
    return None


# Tareas de guardado en segundo plano (se guarda referencia para que no las recoja el recolector)
_tareas: set = set()


def _en_segundo_plano(coro) -> None:
    t = asyncio.create_task(coro)
    _tareas.add(t)
    t.add_done_callback(_tareas.discard)


# ─────────────────────────────────────────────
#  APP
# ─────────────────────────────────────────────
@asynccontextmanager
async def vida_aplicacion(_app):
    proceso = None
    if os.environ.get("ALEGIA_RENDER_MODO") == "inferencia":
        candidatos = (await run_in_threadpool(equipos_liga))["equipos"]
        if len(candidatos) < 2:
            raise RuntimeError("La instantánea no dispone de equipos para inferencia.")
        muestra = await run_in_threadpool(predecir_partidos, *candidatos[:2])
        if "error" in muestra:
            raise RuntimeError("El modelo activo no complet? la comprobación inicial.")
    elif os.environ.get("ALEGIA_CICLO_AUTOARRANQUE")=="1":
        proceso = await asyncio.to_thread(admin_operaciones.iniciar_ciclo_local)
    try:
        yield
    finally:
        if proceso is not None and proceso.poll() is None:
            from ciclo_predictivo import solicitar_parada
            await asyncio.to_thread(solicitar_parada)


app = FastAPI(title="alegIA", version="4.6.0", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=vida_aplicacion)

app.add_middleware(proteccion.SeguridadHTTP)
if PRODUCCION:
    host_api = os.environ.get("ALEGIA_HOST_API","api.alegia.site")
    hosts = [host_api]
    if os.environ.get("RENDER")=="true":
        if render_host := os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
            hosts.append(render_host)
    if any(not re.fullmatch(r"[a-zA-Z0-9.-]+",host) or "." not in host for host in hosts):
        raise ValueError("Configura el dominio público de la API")
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=hosts,www_redirect=False)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(RequestValidationError)
async def solicitud_invalida(_request, _error):
    await proteccion.evento("rechazada:422")
    return JSONResponse({"detail":"Los datos de la solicitud no son válidos."},422)


@app.exception_handler(proteccion.Limite)
async def solicitud_limitada(_request, error):
    return proteccion.respuesta_limite(error.segundos)


@app.exception_handler(Exception)
async def fallo_no_controlado(_request, error):
    operacion.error("Backend",type(error).__name__)
    return JSONResponse({"detail":ERROR_INTERNO},500,headers={"Cache-Control":"no-store"})


@app.middleware("http")
async def registrar_resultado(request, call_next):
    try:
        response = await call_next(request)
    except Exception as e:
        operacion.error("Backend", type(e).__name__)
        raise
    if response.status_code >= 500:
        ruta = request.scope.get("route")
        operacion.error(getattr(ruta, "path", "Backend"), f"HTTP {response.status_code}")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if proteccion.ruta_admin(request.url.path) or request.headers.get("authorization"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.api_route("/health",methods=["GET","HEAD"])
def health():
    return {"ok": True}


@lru_cache(maxsize=1)
def _catalogo_laliga():
    """El mismo CSV y corte de julio de model.py, sin importar ni entrenar el modelo."""
    ruta = Path(os.environ.get("LALIGA_CSV", Path(__file__).with_name("laliga_es_final.csv")))
    temporadas: dict[int, set[str]] = {}
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        for fila in csv.DictReader(archivo):
            fecha = date.fromisoformat(fila["fecha"][:10])
            temporada = fecha.year if fecha.month >= 7 else fecha.year - 1
            temporadas.setdefault(temporada, set()).update((fila["local"], fila["visitante"]))
    return sorted(set().union(*temporadas.values())), sorted(temporadas[max(temporadas)]) if temporadas else []


@app.get("/equipos")
def equipos():
    return _catalogo_laliga()[0]


@app.get("/noticias")
async def noticias():
    """Últimas noticias de fútbol (RSS público, en caché 10 min)."""
    try:
        return await obtener_noticias()
    except Exception:
        log.exception("Error en /noticias")
        return {"error": ERROR_INTERNO}


@app.get("/equipos_liga")
def equipos_liga():
    """Equipos de la temporada actual (para el selector de la pestaña 'Por equipos')."""
    return {"liga": "LaLiga", "equipos": _catalogo_laliga()[1]}


# Estado HTTP por causa de fallo de FootyStats: así el frontend distingue credenciales, conexión y límite.
_ESTADO_FOOTYSTATS = {"credenciales": 502, "conexion": 503, "limite": 429, "respuesta": 502}


def _error_footystats(e: FootyStatsError) -> JSONResponse:
    if e.tipo=="limite":
        return proteccion.respuesta_limite(60)
    return JSONResponse({"error": "El calendario deportivo no está disponible en este momento.", "tipo": e.tipo}, status_code=_ESTADO_FOOTYSTATS.get(e.tipo, 502))


@app.get("/api/ligas")
async def api_ligas():
    """Competiciones activas de la cuenta de FootyStats."""
    try:
        return {"ligas": [{"pais": l["pais"], "nombre": l["nombre"], "competicion_id": l.get("temporada_reciente_id") or l["temporadas"][-1]["id"]}
                          for l in await footystats.ligas_cacheadas()]}
    except FootyStatsError as e:
        return _error_footystats(e)
    except Exception:
        log.exception("Error en /api/ligas")
        return JSONResponse({"error": ERROR_INTERNO, "tipo": "interno"}, status_code=500)


@app.get("/api/competiciones/{season_id}/proximos")
@app.get("/api/temporadas/{season_id}/partidos", include_in_schema=False)
async def api_partidos_temporada(season_id: int):
    """Próximos partidos de una temporada, ordenados por fecha (lista vacía si no hay pendientes)."""
    try:
        ligas = await footystats.ligas_cacheadas()
        if not any((liga.get("temporada_reciente_id") or liga["temporadas"][-1]["id"]) == season_id for liga in ligas):
            return JSONResponse({"error": "Competición no disponible", "tipo": "no_encontrado"}, status_code=404)
        return {"competicion_id": season_id, "partidos": await footystats.proximos_partidos(season_id)}
    except FootyStatsError as e:
        return _error_footystats(e)
    except Exception:
        log.exception("Error en /api/temporadas/%s/partidos", season_id)
        return JSONResponse({"error": ERROR_INTERNO, "tipo": "interno"}, status_code=500)


@app.get("/api/agenda", response_model=agenda.Agenda)
async def api_agenda(fecha: str):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", fecha):
            raise ValueError
        dia = date.fromisoformat(fecha)
    except ValueError:
        raise HTTPException(422, "Usa una fecha válida en formato AAAA-MM-DD.") from None
    await reloj.asegurar()
    hoy = date.fromisoformat(dia_lima(reloj.ahora()))
    if abs((dia - hoy).days) > 1:
        raise HTTPException(422, "La agenda admite ayer, hoy y mañana en Perú.")
    try:
        return await agenda.consultar(dia)
    except FootyStatsError as e:
        return _error_footystats(e)


@app.get("/api/reloj")
async def api_reloj():
    """Diagnóstico: reloj del servidor frente a la hora UTC de referencia (cabecera Date de FootyStats)."""
    await reloj.asegurar()
    return {"ahora_utc_unix": int(reloj.ahora())}


@app.get("/api/en-vivo")
async def api_en_vivo():
    """
    Partidos en curso (y los que están por empezar o acaban de terminar) de TODAS las competiciones de la cuenta.
    Una consulta global compartida entre usuarios (caché de 60 s). Si FootyStats falla, responde con el tipo de error
    (credenciales, conexión, límite) en lugar de una lista vacía: "falló la consulta" no es "no hay partidos".
    """
    try:
        datos = await en_vivo.en_vivo(ids_con_pronostico=pronosticos_previos.ids_guardados)
        salida = presentacion.campos(datos, "consultado_unix ahora_unix estado_consulta en_vivo_total por_confirmar_total proximos_cercanos")
        fuente = datos.get("fuente_vivo") or {}
        salida["fuente_vivo"] = presentacion.campos(fuente, "estado intervalo_s")
        salida["avisos"] = ["Algunos marcadores pueden estar pendientes de actualización."] if datos.get("avisos") else []
        salida["partidos"] = [
            {**presentacion.campos(p, "id local visitante escudo_local escudo_visitante inicio_unix dia_peru estado etiqueta minuto nota marcador competicion_id liga jornada consultado_unix estado_desde_unix pronostico_previo fase minuto_extra resultado_90 prorroga penales ronda senal_atrasada"),
             "nota": presentacion.texto(p.get("nota")),
             "senal_directa": p.get("fuente") == "API-Football"}
            for p in datos["partidos"]
        ]
        return salida
    except FootyStatsError as e:
        return _error_footystats(e)
    except Exception:
        log.exception("Error en /api/en-vivo")
        return JSONResponse({"error": ERROR_INTERNO, "tipo": "interno"}, status_code=500)


_cobertura_cache: dict = {"t": 0.0, "ligas_af": None}
_cobertura_lock = asyncio.Lock()



async def api_cobertura_en_vivo():
    """
    Cobertura de tus competiciones en la fuente en vivo (API-Football): "confirmada" si ya se emparejó un partido real,
    "probable" si existe una liga equivalente, "sin_equivalente" o "sin_verificar" (sin clave). Una consulta al día como mucho.
    """
    try:
        ligas = await footystats.ligas_cacheadas()
    except FootyStatsError as e:
        return _error_footystats(e)
    if not api_football.configurada():
        return {"fuente_vivo": "pendiente_configurar", "detalle": "Proveedor sin configurar.", "ligas": vinculos.cobertura(ligas, None)}
    try:
        async with _cobertura_lock:
            if _cobertura_cache["ligas_af"] is None or reloj.ahora() - _cobertura_cache["t"] > 24 * 3600:
                _cobertura_cache.update({"ligas_af": await api_football.ligas_actuales(), "t": reloj.ahora()})
    except api_football.APIFootballError as e:
        return {"fuente_vivo": "desconectada", "detalle": e.mensaje, "tipo": e.tipo, "ligas": vinculos.cobertura(ligas, None)}
    return {"fuente_vivo": "conectada", "consultado_unix": int(_cobertura_cache["t"]), "ligas": vinculos.cobertura(ligas, _cobertura_cache["ligas_af"])}


async def exigir_sesion(request: Request, authorization: str | None = Header(default=None)) -> dict:
    try:
        usuario = await db.usuario_desde_token(authorization)
    except db.ServicioAuthNoDisponible:
        raise HTTPException(503, "No se pudo verificar la sesión. Inténtalo de nuevo.") from None
    if not usuario:
        await proteccion.evento("admin:sin_sesion" if proteccion.ruta_admin(request.url.path) else "rechazada:401")
        raise HTTPException(401, "Inicia sesión para continuar.", headers={"WWW-Authenticate": "Bearer"})
    await proteccion.admitir_usuario(usuario["id"],request.url.path)
    return usuario


async def exigir_rol_admin(
    usuario: dict = Depends(exigir_sesion), authorization: str = Header(default=""),
):
    try:
        permitido = await db.es_admin(usuario, authorization)
    except db.ServicioAuthNoDisponible:
        raise HTTPException(503, "No se pudo verificar el rol de administrador.") from None
    if not permitido:
        await proteccion.evento("admin:rol_denegado")
        raise HTTPException(403, "Se requiere un rol de administrador.")
    return usuario


async def exigir_admin(usuario: dict = Depends(exigir_rol_admin), authorization: str = Header(default="")):
    if not db.aal2_verificado(usuario,authorization):
        await proteccion.evento("admin:mfa_requerido")
        raise HTTPException(403,"Verifica tu segundo factor para continuar.")
    if PRODUCCION or db.revocacion_estricta():
        try:
            vigente = await db.sesion_admin_vigente(authorization)
        except db.ServicioAuthNoDisponible:
            raise HTTPException(503,"No se pudo validar la sesión administrativa.") from None
        if not vigente:
            await proteccion.evento("admin:sesion_inactiva")
            raise HTTPException(401,"Vuelve a iniciar sesión.")


@app.get("/api/sesion/mfa-administrativa")
async def nivel_admin(usuario: dict = Depends(exigir_rol_admin), authorization: str = Header(default="")):
    # El alta del segundo factor necesita comprobar el rol bajo AAL1.
    return {"aal2":db.aal2_verificado(usuario,authorization)}


@app.get("/api/admin/seguridad",dependencies=[Depends(exigir_admin)])
async def seguridad_admin():
    revision = await asyncio.to_thread(artefactos.auditar_activos)
    return {"uso":await asyncio.to_thread(proteccion.resumen),"fuentes":operacion.FUENTES,
            "errores":list(operacion.ERRORES),"modelos":revision,
            "mfa":{"nivel":"aal2","revocacion_estricta":PRODUCCION or db.revocacion_estricta()}}


@app.get("/api/admin/esquema", dependencies=[Depends(exigir_admin)], include_in_schema=False)
async def esquema_admin():
    return app.openapi()


@app.get("/api/admin/cobertura", dependencies=[Depends(exigir_admin)])
@app.get("/api/en-vivo/cobertura", dependencies=[Depends(exigir_admin)], include_in_schema=False)
async def diagnostico_cobertura():
    return await api_cobertura_en_vivo()


@app.get("/api/admin/ligas", dependencies=[Depends(exigir_admin)])
async def catalogo_admin():
    try:
        return {"ligas": await footystats.ligas_cacheadas()}
    except FootyStatsError as e:
        return _error_footystats(e)


@app.get("/api/admin/validaciones/{season_id}", dependencies=[Depends(exigir_admin)])
async def validacion_admin(season_id: int):
    def buscar():
        rutas = [p for p in footystats.CACHE_DIR.glob("validacion_*.json")
                 if p.stem.split("_")[-1] == str(season_id)]
        rutas.sort(key=lambda p: p.name.count("_"), reverse=True)
        for ruta in rutas:
            if datos := artefactos.leer(ruta):
                return datos
        return None

    return {"validacion": await asyncio.to_thread(buscar)}


@app.get("/api/admin/pronosticos/{match_id}", dependencies=[Depends(exigir_admin)])
async def diagnostico_pronostico(match_id: int):
    datos = await asyncio.to_thread(pronosticos_previos.obtener, match_id)
    if not datos:
        raise HTTPException(404, "No hay pronóstico guardado para este encuentro.")
    return datos


@app.get("/api/admin/modelos-liga/{season_id}", dependencies=[Depends(exigir_admin)])
async def estado_modelo_liga(season_id: int):
    import modelos_liga
    from evaluacion_liga import MERCADOS_AVANZADOS

    try:
        liga = await prediccion_fs._liga_de_temporada(season_id)
    except FootyStatsError as e:
        return _error_footystats(e)
    if liga is None:
        raise HTTPException(404, "Competición no disponible.")
    estado = await asyncio.to_thread(modelos_liga.estado, liga)
    return {**estado, "mercados_disponibles": MERCADOS_AVANZADOS}


def exigir_estado_local():
    if os.environ.get("ALEGIA_SOLO_INFERENCIA") == "1":
        raise HTTPException(409, "Esta operación est? disponible en el equipo de entrenamiento.")


@app.get("/api/admin/seguimiento", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)])
async def seguimiento_admin():
    import seguimiento
    informe = await asyncio.to_thread(seguimiento.resumen)
    informe["ultimas"] = await asyncio.to_thread(seguimiento.ultimas)
    import ciclo_predictivo
    import modelos_liga
    informe["ciclo"] = await asyncio.to_thread(ciclo_predictivo.estado_ciclo)
    catalogo = footystats.catalogo_en_disco().get("ligas", [])
    informe["inventario"] = await asyncio.to_thread(modelos_liga.inventario,catalogo)
    return informe


class ConfiguracionCiclo(BaseModel):
    intervalo: int = Field(ge=900,le=86400)
    presupuesto: int = Field(ge=0,le=30)
    presupuesto_diario: int = Field(ge=0,le=240)


@app.post("/api/admin/ciclo/configuracion", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)])
async def configurar_ciclo(datos: ConfiguracionCiclo):
    await asyncio.to_thread(artefactos.escribir,artefactos.DIRECTORIO/"ciclo_config.json",datos.model_dump())
    return datos


@app.post("/api/admin/ciclo/iniciar", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)], status_code=202)
async def iniciar_ciclo():
    from ciclo_predictivo import estado_ciclo
    if (await asyncio.to_thread(estado_ciclo))["estado"].get("activo"):
        raise HTTPException(409,"El proceso periódico ya está en ejecución.")
    await asyncio.to_thread(admin_operaciones.iniciar_ciclo_local)
    return {"estado":"inicio_solicitado"}


@app.post("/api/admin/ciclo/detener", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)])
async def detener_ciclo():
    from ciclo_predictivo import solicitar_parada
    await asyncio.to_thread(solicitar_parada)
    return {"estado":"parada_solicitada"}


@app.get("/api/admin/modelos-liga/{season_id}/mercados/{mercado}", dependencies=[Depends(exigir_admin)])
async def evaluacion_mercado_admin(season_id: int, mercado: str):
    from evaluacion_liga import MERCADOS_AVANZADOS
    import modelos_liga
    if mercado not in MERCADOS_AVANZADOS:
        raise HTTPException(404,"Mercado no disponible.")
    liga = await prediccion_fs._liga_de_temporada(season_id)
    if not liga:
        raise HTTPException(404,"Competición no disponible.")
    return {"evaluacion": await asyncio.to_thread(artefactos.leer,modelos_liga.carpeta(liga)/f"mercado_{mercado}.json") or None}


class RestauracionAdmin(BaseModel):
    version: str = Field(pattern="^[a-f0-9]{24}$")


@app.post("/api/admin/modelos-liga/{season_id}/restaurar", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)])
async def restaurar_admin(season_id: int, datos: RestauracionAdmin):
    from filelock import Timeout
    import modelos_liga
    liga = await prediccion_fs._liga_de_temporada(season_id)
    if not liga:
        raise HTTPException(404,"Competición no disponible.")
    try:
        version = await asyncio.to_thread(modelos_liga.restaurar,liga,datos.version)
    except ValueError as e:
        raise HTTPException(422,str(e)) from None
    except Timeout:
        raise HTTPException(409,"Hay un entrenamiento en curso.") from None
    return {"version":version}


@app.post("/api/admin/modelos-liga/{season_id}/pausar", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)])
async def pausar_admin(season_id: int):
    import modelos_liga
    liga = await prediccion_fs._liga_de_temporada(season_id)
    if not liga:
        raise HTTPException(404,"Competición no disponible.")
    estado = admin_operaciones.estado
    if estado.get("accion") != "evaluar_avanzado" or estado.get("estado") != "en_curso" or estado.get("temporada") != season_id:
        raise HTTPException(409,"No hay una evaluación avanzada en curso para esa liga.")
    ruta = modelos_liga.carpeta(liga)
    ruta.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread((ruta / "pausa").touch)
    return {"estado":"pausa_solicitada"}


class OperacionAdmin(BaseModel):
    accion: Literal["entrenar", "evaluar", "evaluar_lstm", "actualizar", "entrenar_liga", "evaluar_avanzado", "ciclo_predictivo"]
    mercado: str | None = Field(default=None,max_length=30)
    temporada: int | None = Field(default=None, gt=0)


@app.post("/api/admin/operaciones", dependencies=[Depends(exigir_admin), Depends(exigir_estado_local)], status_code=202)
async def operacion_admin(datos: OperacionAdmin):
    if datos.accion in ("actualizar", "entrenar_liga", "evaluar_avanzado") and datos.temporada is None:
        raise HTTPException(422, "Selecciona una competición o temporada.")
    if datos.accion in ("entrenar_liga", "evaluar_avanzado"):
        try:
            liga = await prediccion_fs._liga_de_temporada(datos.temporada)
        except FootyStatsError as e:
            return _error_footystats(e)
        if liga is None:
            raise HTTPException(404, "Competición no disponible.")
    argumentos = (datos.accion, datos.temporada)
    if datos.mercado is not None:
        from evaluacion_liga import MERCADOS_AVANZADOS
        if datos.accion != "evaluar_avanzado" or datos.mercado not in MERCADOS_AVANZADOS:
            raise HTTPException(422,"Mercado no disponible para esta operación.")
        argumentos += (datos.mercado,)
    if not admin_operaciones.iniciar(*argumentos):
        raise HTTPException(409, "Ya hay una operación en curso.")
    return {"operacion": admin_operaciones.estado}


@app.post("/api/admin/equipos", dependencies=[Depends(exigir_admin)])
async def diagnostico_equipos(datos: EquiposRequest):
    local, visita = resolver_equipo(datos.local), resolver_equipo(datos.visitante)
    if not local or not visita or local == visita:
        raise HTTPException(422, "Indica dos equipos distintos de LaLiga.")
    if not artefactos.activo():
        raise HTTPException(503, "No hay un modelo activo de LaLiga.")
    resultado = await run_in_threadpool(predecir_partidos, local, visita)
    if "error" in resultado:
        raise HTTPException(503, "No se pudo cargar la evaluación del modelo.")
    return resultado


@app.get("/api/admin", dependencies=[Depends(exigir_admin)])
async def api_admin(pagina: int = Query(default=1, ge=1, le=1000)):
    registros, modelos = await asyncio.gather(db.registros_admin(pagina), asyncio.to_thread(artefactos.estado))
    proveedores = {}
    for nombre, configurada in (("FootyStats", footystats.configurada()), ("API-Football", api_football.configurada())):
        proveedores[nombre] = operacion.FUENTES.get(nombre, {"estado": "sin_consultar" if configurada else "sin_configurar"})
    proveedores["Supabase"] = {"estado": "ok" if registros["usuarios"] is not None and registros["historial"] is not None else "parcial"}
    return {**registros, "proveedores": proveedores, "modelos": modelos, "errores": list(operacion.ERRORES), "operacion": admin_operaciones.estado,
            "ia": estado_proveedores(), "lstm_disponible": find_spec("tensorflow") is not None}


@app.get("/api/partidos/{match_id}/prediccion-en-vivo")
async def api_prediccion_en_vivo(match_id: int, usuario: dict = Depends(exigir_sesion)):
    """
    Predicción con el marcador y el minuto CONFIRMADOS por la fuente en vivo. Parte de la fuerza previa de los equipos y de
    lo que queda de los 90 minutos. Incluye el pronóstico previo por separado para compararlos.
    """
    try:
        estado = en_vivo.ULTIMO.get(match_id)
        if estado is None or reloj.ahora() - estado["consultado_unix"] >= footystats.TTL_DIA_S:
            await en_vivo.en_vivo(ids_con_pronostico=pronosticos_previos.ids_guardados)  # usa la caché compartida
            estado = en_vivo.ULTIMO.get(match_id)
        if estado is None:
            return JSONResponse({"error": "Ese partido no figura entre los partidos de hoy", "tipo": "no_encontrado"}, status_code=404)
        marcador = estado.get("marcador") or {}
        if (estado["estado"] not in EN_VIVO or estado.get("fuente") != "API-Football"
                or not estado.get("comp") or marcador.get("estado") != "confirmado" or marcador.get("desactualizado")
                or vivo_modelo.posicion(estado.get("fase"), estado.get("minuto")) is None
                or (estado.get("fase") in vivo_modelo.FASES_CERRADAS_90 and not estado.get("resultado_90"))):
            return JSONResponse({"error": "No hay marcador y minuto confirmados en vivo para este partido", "tipo": "sin_datos_confirmados"}, status_code=409)
        vivo = {
            "fase": estado.get("fase"),
            "minuto": estado.get("minuto"),
            "minuto_extra": estado.get("minuto_extra"),
            "marcador": {"local": marcador["local"], "visitante": marcador["visitante"]},
            "resultado_90": estado.get("resultado_90"),
            "prorroga": estado.get("prorroga"),
            "penales": estado.get("penales"),
            "dato_unix": marcador.get("recibido_unix"),
            "consultado_unix": estado.get("consultado_unix"),
        }
        res = await prediccion_fs.prediccion_en_vivo(estado["comp"], match_id, vivo)
        if res is None:
            return JSONResponse({"error": "No hay datos suficientes para este encuentro", "tipo": "no_encontrado"}, status_code=404)
        partido = res.get("partido") or {}
        _en_segundo_plano(db.guardar_consulta(usuario, "vivo", f"{partido.get('local', match_id)} vs {partido.get('visitante', '')}"))
        return {**presentacion.vivo(res), "estado_partido": estado["estado"], "senal_atrasada": estado.get("senal_atrasada", False)}
    except FootyStatsError as e:
        return _error_footystats(e)
    except Exception:
        log.exception("Error en /api/partidos/%s/prediccion-en-vivo", match_id)
        return JSONResponse({"error": ERROR_INTERNO, "tipo": "interno"}, status_code=500)


@app.get("/api/partidos/{match_id}/pronostico-previo")
async def api_pronostico_previo(match_id: int, usuario: dict = Depends(exigir_sesion)):
    """Pronóstico que se mostró antes del inicio del partido (no se recalcula)."""
    guardado = pronosticos_previos.obtener(match_id)
    if not guardado:
        return JSONResponse({"error": "No hay un pronóstico guardado antes del inicio de este partido", "tipo": "sin_pronostico"}, status_code=404)
    return {k: presentacion.previa(guardado[k]) for k in ("resumen", "detalle") if guardado.get(k)}


@app.get("/api/competiciones/{season_id}/partidos/{match_id}/pronostico")
@app.get("/api/temporadas/{season_id}/partidos/{match_id}/prediccion", include_in_schema=False)
async def api_prediccion_partido(season_id: int, match_id: int, detalle: bool = False, usuario: dict = Depends(exigir_sesion)):
    """Predicción de un partido real con el historial de FootyStats: resumen, o todos los mercados con ?detalle=true."""
    try:
        res = await prediccion_fs.predecir_partido(season_id, match_id, detalle)
        if res is None:
            return JSONResponse({"error": "Partido no encontrado en esta competición", "tipo": "no_encontrado"}, status_code=404)
        if not detalle and res.get("estado") == "ok" and res.get("partido"):
            partido = res["partido"]
            _en_segundo_plano(db.guardar_consulta(usuario, "partido", f"{partido['local']} vs {partido['visitante']}"))
        return presentacion.previa(res)
    except FootyStatsError as e:
        return _error_footystats(e)
    except Exception:
        log.exception("Error en /api/temporadas/%s/partidos/%s/prediccion", season_id, match_id)
        return JSONResponse({"error": ERROR_INTERNO, "tipo": "interno"}, status_code=500)


@app.post("/prediccion_equipos")
async def prediccion_equipos(req: EquiposRequest, usuario: dict = Depends(exigir_sesion)):
    """Predicción solo con el modelo (sin agentes de IA): rápida y sin consumir claves."""
    try:
        local = await run_in_threadpool(resolver_equipo, req.local)
        visitante = await run_in_threadpool(resolver_equipo, req.visitante)
        if not local or not visitante:
            return {"error": "Equipo no encontrado en LaLiga"}
        if local == visitante:
            return {"error": "Elige dos equipos distintos"}
        if not artefactos.activo():
            return JSONResponse({"error": "El análisis por equipos no está disponible en este momento"}, status_code=503)
        res = await run_in_threadpool(predecir_partidos, local, visitante)
        if "error" in res:
            log.error("Fallo en el modelo ML: %s", res["error"])
            return {"error": "No se pudo completar el análisis"}
        _en_segundo_plano(db.guardar_prediccion(usuario, res, "equipos", consulta=f"{local} vs {visitante}"))
        return {"estado": "exito", "datos_matematicos": presentacion.equipos(res)}
    except Exception:
        log.exception("Error en /prediccion_equipos")
        return {"error": ERROR_INTERNO}


# --- CEREBRO MULTI-AGENTE ---
@app.post("/prediccion_debate")
async def prediccion_debate(req: DebateRequest, usuario: dict = Depends(exigir_sesion)):
    try:
        local_txt, visita_txt = req.local.strip(), req.visitante.strip()
        if not local_txt or not visita_txt:
            return {"error": "Debes indicar equipo local y visitante"}
        texto_usuario = f"{local_txt} vs {visita_txt}"

        local_oficial = await run_in_threadpool(resolver_equipo, local_txt)
        visitante_oficial = await run_in_threadpool(resolver_equipo, visita_txt)

        if local_oficial and visitante_oficial and local_oficial != visitante_oficial and artefactos.activo():
            log.info("MODO MATEMÁTICO: %s vs %s", local_oficial, visitante_oficial)
            # El modelo es síncrono: fuera del event loop para no bloquear otras peticiones
            resultado_ml = await run_in_threadpool(predecir_partidos, local_oficial, visitante_oficial)

            if "error" in resultado_ml:
                log.error("Fallo en el modelo ML: %s", resultado_ml["error"])
                resultado_ml = {"error": "Fallo en modelo interno"}
            else:
                resultado_ml.setdefault("goles_esperados", {"local": 0, "visitante": 0, "total": 0})
                resultado_ml.setdefault("recomendacion", "Sin datos")
                resultado_ml.setdefault("ambos_marcan", 0.0)
        else:
            # Plan B automático: Mundiales, Champions, selecciones...
            log.info("Modo IA libre")
            resultado_ml = {"error": "Modo IA Libre Activo"}

        respuesta = await debatir_prediccion(resultado_ml, texto_usuario)

        debate = respuesta.get("debate_agentes") or {}
        if "error" not in resultado_ml:
            _en_segundo_plano(db.guardar_prediccion(usuario, resultado_ml, "chat", debate, consulta=texto_usuario))
        else:  # partido fuera de LaLiga (selecciones, Champions...): se guarda la consulta y el veredicto
            _en_segundo_plano(db.guardar_consulta(usuario, "chat_libre", texto_usuario, debate=debate))

        return {
            "estado": "exito",
            "modo": respuesta.get("modo", "matematico"),
            "datos_matematicos": presentacion.equipos(respuesta.get("datos_matematicos") or {}),
            "debate_agentes": presentacion.debate(debate),
        }
    except proteccion.Limite:
        raise
    except Exception:
        log.warning("Error en debate")
        return {"error": ERROR_INTERNO}


@app.post("/chat_ia")
async def chat_ia_endpoint(data: ChatIARequest, usuario: dict = Depends(exigir_sesion)):
    try:
        respuesta = presentacion.texto(await conversar_general(data.mensaje)) or "Puedo ayudarte con partidos, equipos y estadísticas deportivas."
        if isinstance(respuesta, str):
            _en_segundo_plano(db.guardar_consulta(usuario, "mensaje", data.mensaje, respuesta))
        return {"respuesta": respuesta}
    except proteccion.Limite:
        raise
    except Exception:
        log.warning("Error en chat")
        return {"error": ERROR_INTERNO}


@app.get("/mis_predicciones")
async def obtener_mis_predicciones(limite: int = 20, usuario: dict = Depends(exigir_sesion)):
    """Historial del usuario con sesión iniciada (token de Supabase en Authorization: Bearer ...)."""
    filas = await db.listar_predicciones(usuario["id"], limite)
    if filas is None:
        return {"error": ERROR_INTERNO}
    return {"predicciones": [
        {**presentacion.campos(f, "id created_at consulta equipo_local equipo_visitante"),
         "respuesta": presentacion.texto(f.get("respuesta")), "veredicto": presentacion.texto(f.get("veredicto"))}
        for f in filas
    ]}


if __name__ == "__main__":
    # La carga de model.py se difiere hasta la primera consulta de LaLiga.
    # Para desarrollo con recarga automática usa:  python -m uvicorn app:app --reload --port 8001
    import uvicorn

import utils.transport
import utils.session
    uvicorn.run(app, host=os.environ.get("API_HOST", "127.0.0.1"), port=int(os.environ.get("API_PORT", 8001)))
