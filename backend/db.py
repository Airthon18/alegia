"""
Base de datos en Supabase (Postgres) a través de su API REST. Solo usa httpx.

Variables de entorno (en Render y en backend/.env):
    SUPABASE_URL          https://<proyecto>.supabase.co
    SUPABASE_SERVICE_KEY  clave "service_role" (SECRETA: solo en el servidor, nunca en el frontend)

El frontend inicia sesión con Supabase y manda su token en la cabecera Authorization: Bearer <token>.
Aquí se valida ese token con Supabase para saber qué usuario es, y se guardan sus predicciones.
Las operaciones privadas requieren verificación remota antes de cada cálculo.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
from time import time
from uuid import UUID
import logging
import os
import re

import httpx

import operacion

log = logging.getLogger("prediliga.db")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()

TABLA = "predicciones"


class ServicioAuthNoDisponible(Exception):
    """La comprobación remota falló. No se autoriza la operación."""


def configurada() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SERVICE_KEY)


def _cabeceras(extra: dict | None = None) -> dict:
    h = {"apikey": SUPABASE_SERVICE_KEY, "Content-Type": "application/json"}
    # Las claves antiguas son JWT y se envían también como Bearer; las nuevas (sb_secret_...) solo como apikey.
    if SUPABASE_SERVICE_KEY.startswith("eyJ"):
        h["Authorization"] = f"Bearer {SUPABASE_SERVICE_KEY}"
    if extra:
        h.update(extra)
    return h


def _cliente() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=8.0)


def _token_de(authorization: str | None) -> str | None:
    if not authorization:
        return None
    partes = authorization.split(None, 1)
    if len(partes) != 2 or partes[0].lower() != "bearer":
        return None
    token = partes[1].strip()
    return token if len(token) <= 8192 and re.fullmatch(r"[A-Za-z0-9_.-]+", token) else None


async def usuario_desde_token(authorization: str | None) -> dict | None:
    """Devuelve {"id": uuid, "email": correo} del usuario de Supabase dueño del token, o None si no es válido."""
    token = _token_de(authorization)
    if not token:
        return None
    if not configurada():
        raise ServicioAuthNoDisponible

    try:
        async with _cliente() as c:
            r = await c.get(
                f"{SUPABASE_URL}/auth/v1/user",
                headers={"apikey": SUPABASE_SERVICE_KEY, "Authorization": f"Bearer {token}"},
            )
        if r.status_code in (400, 401, 403):
            return None
        if r.status_code != 200:
            raise ServicioAuthNoDisponible
        datos = r.json()
        if not isinstance(datos, dict) or not datos.get("id") or datos.get("is_anonymous") or not datos.get("email_confirmed_at"):
            return None
        return {"id": datos["id"], "email": (datos.get("email") or "").strip().lower() or None}
    except (httpx.HTTPError, ValueError) as e:
        raise ServicioAuthNoDisponible from e


async def es_admin(usuario: dict, authorization: str) -> bool:
    try:
        async with _cliente() as c:
            r = await c.post(
                f"{SUPABASE_URL}/rest/v1/rpc/has_role",
                headers=_cabeceras({"Authorization": authorization}),
                json={"_user_id": usuario["id"], "_role": "admin"},
            )
        if r.status_code in (401, 403):
            return False
        if r.status_code != 200:
            raise ServicioAuthNoDisponible
        return r.json() is True
    except (httpx.HTTPError, ValueError):
        raise ServicioAuthNoDisponible from None


def aal2_verificado(usuario, authorization):
    """La firma ya se comprobó con Supabase para este mismo Bearer en exigir_sesion."""
    try:
        token = _token_de(authorization)
        _, contenido, _ = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(contenido+"="*(-len(contenido)%4)))
        return (claims["aal"]=="aal2" and claims["sub"]==usuario["id"]
                and type(claims["exp"]) is int and claims["exp"]>time()
                and UUID(claims["session_id"]).int!=0)
    except (AttributeError,KeyError,ValueError,TypeError,binascii.Error):
        return False


def revocacion_estricta():
    return os.environ.get("ALEGIA_ADMIN_REVOCACION_ESTRICTA") == "1"


async def sesion_admin_vigente(authorization):
    try:
        async with _cliente() as c:
            r = await c.post(f"{SUPABASE_URL}/rest/v1/rpc/alegia_sesion_admin_vigente",
                             headers=_cabeceras({"Authorization":authorization}),json={})
        if r.status_code in (401,403):
            return False
        if r.status_code != 200:
            raise ServicioAuthNoDisponible
        return r.json() is True
    except (httpx.HTTPError,ValueError):
        raise ServicioAuthNoDisponible from None


async def registros_admin(pagina: int) -> dict:
    async def leer(ruta, params, campo=None):
        try:
            async with _cliente() as c:
                r = await c.get(f"{SUPABASE_URL}/{ruta}", headers=_cabeceras(), params=params)
            if r.status_code != 200:
                return None
            datos = r.json()
            return datos.get(campo) if campo else datos
        except (httpx.HTTPError, ValueError):
            return None

    usuarios, historial = await asyncio.gather(
        leer("auth/v1/admin/users", {"page": pagina, "per_page": 25}, "users"),
        leer(f"rest/v1/{TABLA}", {
            "select": "id,user_id,origen,consulta,created_at", "order": "created_at.desc,id.desc",
            "limit": 25, "offset": (pagina - 1) * 25,
        }),
    )
    if usuarios is not None:
        usuarios = [{k: u.get(k) for k in ("id", "email", "created_at", "email_confirmed_at")} for u in usuarios]
    return {"usuarios": usuarios, "historial": historial}


def _num(x, nd: int = 4):
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return None


async def guardar_prediccion(usuario: dict, res: dict, origen: str, debate: dict | None = None, consulta: str | None = None) -> bool:
    """Guarda una predicción del usuario ({"id","email"}). Nunca lanza excepciones: devuelve True/False."""
    if not (configurada() and usuario and usuario.get("id")):
        return False
    goles = res.get("goles_esperados") or {}
    fila = {
        "user_id": usuario["id"],
        "user_email": usuario.get("email"),
        "origen": origen if origen in ("chat", "equipos") else "chat",
        "consulta": (consulta or None) and consulta[:500],
        "equipo_local": res.get("equipo_local"),
        "equipo_visitante": res.get("equipo_visitante"),
        "prob_local": _num(res.get("prob_local")),
        "prob_empate": _num(res.get("prob_empate")),
        "prob_visitante": _num(res.get("prob_visitante")),
        "marcador_probable": res.get("marcador_probable"),
        "goles_esperados_local": _num(goles.get("local"), 2),
        "goles_esperados_visitante": _num(goles.get("visitante"), 2),
        "ambos_marcan": _num(res.get("ambos_marcan")),
        "over_2_5": _num(res.get("over_2_5")),
        "recomendacion": res.get("recomendacion"),
    }
    if debate:
        fila["apuesta_sugerida"] = (debate.get("apuesta_recomendada") or None)
        fila["confianza"] = (debate.get("confianza") or None)
        fila["veredicto"] = (debate.get("conclusion_comentarista") or None)
    try:
        async with _cliente() as c:
            r = await c.post(
                f"{SUPABASE_URL}/rest/v1/{TABLA}",
                headers=_cabeceras({"Prefer": "return=minimal"}),
                json=fila,
            )
        if r.status_code >= 300:
            operacion.error("Supabase", f"Guardar predicción · HTTP {r.status_code}")
            log.error("Supabase rechazó la predicción (HTTP %s)", r.status_code)
            return False
        return True
    except Exception as e:
        log.warning("No se pudo guardar la predicción en Supabase (%s)", type(e).__name__)
        return False


async def guardar_consulta(usuario: dict, origen: str, consulta: str, respuesta: str | None = None, debate: dict | None = None) -> bool:
    """Guarda una consulta sin datos del modelo (mensaje normal del chat o partido fuera de LaLiga)."""
    if not (configurada() and usuario and usuario.get("id")):
        return False
    fila = {
        "user_id": usuario["id"],
        "user_email": usuario.get("email"),
        "origen": origen if origen in ("chat_libre", "mensaje", "partido", "vivo") else "mensaje",
        "consulta": (consulta or "")[:500],
        "respuesta": (respuesta or None) and respuesta[:4000],
    }
    if debate:
        fila["apuesta_sugerida"] = debate.get("apuesta_recomendada") or None
        fila["confianza"] = debate.get("confianza") or None
        fila["veredicto"] = debate.get("conclusion_comentarista") or None
    try:
        async with _cliente() as c:
            r = await c.post(f"{SUPABASE_URL}/rest/v1/{TABLA}", headers=_cabeceras({"Prefer": "return=minimal"}), json=fila)
        if r.status_code >= 300:
            operacion.error("Supabase", f"Guardar consulta · HTTP {r.status_code}")
            log.error("Supabase rechazó la consulta (HTTP %s)", r.status_code)
            return False
        return True
    except Exception as e:
        log.warning("No se pudo guardar la consulta en Supabase (%s)", type(e).__name__)
        return False


async def listar_predicciones(user_id: str, limite: int) -> list[dict] | None:
    """Últimas predicciones del usuario (None si falla la consulta)."""
    if not (configurada() and user_id):
        return None
    try:
        async with _cliente() as c:
            r = await c.get(
                f"{SUPABASE_URL}/rest/v1/{TABLA}",
                headers=_cabeceras(),
                params={
                    "select": "id,created_at,consulta,respuesta,veredicto,equipo_local,equipo_visitante",
                    "user_id": f"eq.{user_id}",
                    "order": "created_at.desc",
                    "limit": str(max(1, min(int(limite), 100))),
                },
            )
        if r.status_code != 200:
            log.error("Supabase no devolvió el historial (HTTP %s)", r.status_code)
            return None
        return r.json()
    except Exception as e:
        log.warning("No se pudo leer el historial (%s)", type(e).__name__)
        return None
