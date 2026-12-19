"""Límites transaccionales compartidos por FastAPI y los procesos locales."""
import asyncio
from contextlib import asynccontextmanager, closing
from contextvars import ContextVar
import hashlib
import hmac
import ipaddress
import os
from pathlib import Path
import secrets
import sqlite3
from time import time

from starlette.responses import JSONResponse

from configuracion_segura import DIRECTORIO_PRIVADO

# (minuto, día, simultáneas). Las ventanas diarias se reinician a las 00:00 UTC.
DEFAULTS = {
    "http": (360, 30000, 32), "ip": (100, 2400, 8), "admin-ip": (45, 1200, 4),
    "auth-ip": (30, 500, 4), "usuario": (60, 480, 0), "ia-usuario": (8, 50, 0),
    "admin-usuario": (30, 600, 0), "ia": (35, 400, 8), "ia-proveedor": (25, 250, 4),
    "ia-cliente": (12, 120, 0), "footystats": (30, 550, 5), "api-football": (20, 90, 4),
    "serpapi": (8, 45, 3), "proveedor-cliente": (8, 30, 0),
}
usuario_actual = ContextVar("usuario_actual", default=None)
RUTAS_IA = {"/chat_ia","/prediccion_debate"}
RUTAS_AUTH = {"/chat_ia","/prediccion_debate","/prediccion_equipos","/mis_predicciones"}


class Limite(Exception):
    def __init__(self, segundos=1):
        self.segundos = max(1, segundos)


def ruta_admin(path):
    return path == "/api/en-vivo/cobertura" or path == "/api/admin" or path.startswith("/api/admin/")


def _config(nombre):
    llave = "ALEGIA_LIMITE_" + nombre.upper().replace("-","_")
    valores = os.environ.get(llave)
    if not valores:
        return DEFAULTS[nombre]
    partes = tuple(int(x) for x in valores.split(","))
    if len(partes) != 3 or min(partes[:2]) < 1 or partes[2] < 0:
        raise ValueError("Límite de seguridad inválido")
    return partes


def _abrir():
    ruta = Path(os.environ.get("ALEGIA_SEGURIDAD_DB", DIRECTORIO_PRIVADO/"seguridad.sqlite3"))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(ruta, timeout=3, isolation_level=None)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS sal (id INTEGER PRIMARY KEY CHECK(id=1), valor BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS contador (regla TEXT, sujeto TEXT, vence INTEGER, n INTEGER,
      PRIMARY KEY(regla,sujeto,vence));
    CREATE INDEX IF NOT EXISTS contador_vence ON contador(vence);
    CREATE TABLE IF NOT EXISTS reserva (id TEXT, clave TEXT, vence INTEGER, PRIMARY KEY(id,clave));
    CREATE INDEX IF NOT EXISTS reserva_clave ON reserva(clave,vence);
    CREATE TABLE IF NOT EXISTS evento (dia INTEGER, categoria TEXT, n INTEGER, PRIMARY KEY(dia,categoria));
    """)
    return c


def _anotar(c, evento, ahora):
    c.execute("INSERT INTO evento VALUES(?,?,1) ON CONFLICT(dia,categoria) DO UPDATE SET n=n+1",
              (ahora//86400,evento))
    c.execute("DELETE FROM evento WHERE dia<?", (ahora//86400-14,))


def _evento(evento):
    with closing(_abrir()) as c:
        _anotar(c,evento,int(time()))


async def evento(nombre):
    try:
        await asyncio.to_thread(_evento,nombre)
    except (OSError,sqlite3.Error):
        return


def _reservar(reglas, duplicado):
    ahora = int(time())
    token = secrets.token_hex(16)
    with closing(_abrir()) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT OR IGNORE INTO sal VALUES(1,?)",(secrets.token_bytes(32),))
        sal = c.execute("SELECT valor FROM sal WHERE id=1").fetchone()[0]
        c.execute("DELETE FROM contador WHERE vence<=?", (ahora,))
        c.execute("DELETE FROM reserva WHERE vence<=?", (ahora,))
        contadores, reservas = [], {}
        if duplicado:
            reservas["dup:"+hmac.digest(sal,duplicado,"sha256").hex()] = 1
        for regla,sujeto in reglas:
            minuto,dia,simultaneas = _config(regla)
            sujeto = hmac.digest(sal,sujeto.encode(),"sha256").hex()
            for ventana,maximo in ((60,minuto),(86400,dia)):
                vence = (ahora//ventana+1)*ventana
                previo = c.execute("SELECT n FROM contador WHERE regla=? AND sujeto=? AND vence=?",
                                   (f"{regla}:{ventana}",sujeto,vence)).fetchone()
                if previo and previo[0]>=maximo:
                    _anotar(c,"limitada:"+regla,ahora)
                    c.commit()
                    raise Limite(vence-ahora)
                contadores.append((f"{regla}:{ventana}",sujeto,vence))
            if simultaneas:
                reservas[regla+":"+sujeto] = simultaneas
        for clave,maximo in reservas.items():
            if c.execute("SELECT count(*) FROM reserva WHERE clave=? AND vence>?",(clave,ahora)).fetchone()[0]>=maximo:
                _anotar(c,"limitada:concurrencia",ahora)
                c.commit()
                raise Limite(3)
        c.executemany("INSERT INTO contador VALUES(?,?,?,1) ON CONFLICT(regla,sujeto,vence) DO UPDATE SET n=n+1",contadores)
        c.executemany("INSERT INTO reserva VALUES(?,?,?)",[(token,k,ahora+600) for k in reservas])
        for regla,_ in reglas:
            _anotar(c,"admitida:"+regla,ahora)
        c.commit()
    return token if reservas else None


def _liberar(token):
    with closing(_abrir()) as c:
        c.execute("DELETE FROM reserva WHERE id=?", (token,))


async def _admitir(reglas, duplicado=None):
    return await asyncio.to_thread(_reservar,reglas,duplicado)


@asynccontextmanager
async def reservar(reglas, duplicado=None):
    token = await _admitir(reglas,duplicado)
    try:
        yield
    finally:
        if token:
            try:
                await asyncio.to_thread(_liberar,token)
            except (OSError,sqlite3.Error):
                # La reserva caduca por sí sola si falla la limpieza.
                pass


def proveedor(nombre, cuenta=None):
    reglas = [(nombre, cuenta or "global")]
    if nombre == "ia-proveedor":
        reglas.append(("ia","global"))
    if uid := usuario_actual.get():
        reglas.append(("ia-cliente" if nombre=="ia-proveedor" else "proveedor-cliente",uid+":"+nombre))
    return reservar(reglas)


async def admitir_usuario(uid, path):
    usuario_actual.set(uid)
    regla = "admin-usuario" if ruta_admin(path) else "ia-usuario" if path in RUTAS_IA else "usuario"
    await _admitir([(regla,uid)])


def resumen():
    with closing(_abrir()) as c:
        hoy = int(time())//86400
        filas = c.execute("SELECT categoria,n FROM evento WHERE dia=? ORDER BY categoria",(hoy,))
        return {"dia_utc":hoy,"eventos":dict(filas),"limites":{k:_config(k) for k in DEFAULTS}}


def respuesta_limite(segundos):
    return JSONResponse({"detail":"Demasiadas solicitudes. Intenta más tarde.","tipo":"limite"},429,
                        headers={"Retry-After":str(segundos),"Cache-Control":"no-store"})


class SeguridadHTTP:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"]!="http" or scope["method"]=="OPTIONS" or scope["path"]=="/health":
            await self.app(scope,receive,send)
            return
        ambiente = usuario_actual.set(None)
        try:
            await self.procesar(scope,receive,send)
        finally:
            usuario_actual.reset(ambiente)

    async def procesar(self, scope, receive, send):
        cabeceras = scope["headers"]
        if len(scope["query_string"])>2048 or sum(len(k)+len(v) for k,v in cabeceras)>16000:
            await self.rechazar(scope,receive,send,431,"Solicitud demasiado grande.")
            return
        direccion = (scope.get("client") or ("desconocida",))[0]
        try:
            ip = ipaddress.ip_address(direccion)
            direccion = str(ip.ipv4_mapped or ip) if ip.version==6 else str(ip)
        except ValueError:
            direccion = "desconocida"
        usuario_actual.set("ip:"+direccion)
        path = scope["path"]
        regla = "admin-ip" if ruta_admin(path) else "auth-ip" if path in RUTAS_AUTH else "ip"
        try:
            async with reservar([("http","global"),(regla,direccion)]):
                buffer = bytearray()
                if scope["method"] in {"POST","PUT","PATCH","DELETE"}:
                    maximo = int(os.environ.get("ALEGIA_CUERPO_MAX_BYTES","32768"))
                    largos = [v for k,v in cabeceras if k==b"content-length"]
                    if largos and (len(largos)!=1 or not largos[0].isdigit() or len(largos[0])>12):
                        await self.rechazar(scope,receive,send,400,"Solicitud inválida.")
                        return
                    if largos and int(largos[0])>maximo:
                        await self.rechazar(scope,receive,send,413,"Solicitud demasiado grande.")
                        return
                    async with asyncio.timeout(10):
                        while True:
                            msg = await receive()
                            if msg["type"]=="http.disconnect":
                                return
                            parte = msg.get("body",b"")
                            if len(buffer)+len(parte)>maximo:
                                await self.rechazar(scope,receive,send,413,"Solicitud demasiado grande.")
                                return
                            buffer.extend(parte)
                            if not msg.get("more_body"):
                                break
                    original = receive
                    async def cuerpo():
                        nonlocal buffer
                        if buffer is None:
                            return await original()
                        contenido = bytes(buffer)
                        buffer = None
                        return {"type":"http.request","body":contenido,"more_body":False}
                    receive = cuerpo
                if buffer and path in RUTAS_IA:
                    auth = next((v for k,v in cabeceras if k==b"authorization"),b"")
                    clave = path.encode()+b"\0"+hashlib.sha256(auth).digest()+hashlib.sha256(buffer).digest()
                    async with reservar([],clave):
                        await self.app(scope,receive,send)
                else:
                    await self.app(scope,receive,send)
        except Limite as e:
            await respuesta_limite(e.segundos)(scope,receive,send)
        except TimeoutError:
            await self.rechazar(scope,receive,send,408,"Se agotó el tiempo de la solicitud.")
        except (OSError,sqlite3.Error):
            await self.rechazar(scope,receive,send,503,"Servicio temporalmente no disponible.")

    @staticmethod
    async def rechazar(scope,receive,send,codigo,mensaje):
        await evento(f"rechazada:{codigo}")
        await JSONResponse({"detail":mensaje},codigo,headers={"Cache-Control":"no-store"})(scope,receive,send)
