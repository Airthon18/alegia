"""
Servidor de pruebas para el navegador: la aplicación REAL (app.py) con un FootyStats simulado y un reloj controlado.

    python tests/harness_e2e.py          # escucha en el puerto 8002

El reloj del "equipo" se fija 5 h por delante de la hora real, igual que en el error observado (la hora UTC mostrada como si
fuera la de Lima), y la cabecera Date simulada de FootyStats dice la hora UTC real: así se comprueba que el backend usa la
referencia y no el reloj local. Los escenarios se cambian con GET /__escenario/{nombre}.
Los equipos y marcadores son los de las capturas del usuario y solo existen aquí.
"""
import email.utils
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Todo el arnés usa datos locales, incluso si el desarrollador tiene un .env real.
_tmp = tempfile.TemporaryDirectory()
os.environ.pop("ALEGIA_ENV_FILE", None)
os.environ["ALEGIA_ENTORNO"] = "desarrollo"
os.environ["ALEGIA_SEGURIDAD_DB"] = str(Path(_tmp.name) / "seguridad.sqlite3")
# Todos los navegadores de esta suite comparten la IP de loopback.
# Los topes de producción se prueban aparte en test_seguridad.py.
os.environ["ALEGIA_LIMITE_IP"] = "500,2400,8"
os.environ["ALEGIA_REGISTRO_MODELOS"] = str(Path(_tmp.name) / "modelos_aprobados.json")
os.environ["FOOTYSTATS_CACHE"] = _tmp.name
os.environ["CORS_ORIGINS"] = "http://127.0.0.1:5173,http://localhost:5173"
os.environ["API_FOOTBALL_KEY"] = "simulada"
os.environ["SUPABASE_SERVICE_KEY"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["PYTHON_DOTENV_DISABLED"] = "1"

import app as app_mod  # noqa: E402
import footystats  # noqa: E402
import marcadores  # noqa: E402
import reloj  # noqa: E402
from estados_partido import LIMA, dia_lima  # noqa: E402


def lima(dia, hora, minuto=0):
    return datetime(2026, 11, dia, hora, minuto, tzinfo=LIMA).timestamp()


SYDNEY = lima(20, 3, 40)  # viernes 20 03:40 Lima (08:40 UTC, date_unix 1795164000)
SEATTLE = lima(19, 22, 0)  # jueves 19 22:00 Lima (viernes 03:00 UTC)
A_LEAGUE, MLS, LA_LIGA = 17326, 16504, 17199
SESGO_RELOJ_S = 5 * 3600  # el equipo va 5 h adelantado

ESTADO = {"real": lima(19, 23, 35), "escenario": "capturas"}
marcadores.CON_DISCO = False


def partido(id_, comp, local, visita, inicio, status="incomplete", goles=(0, 0), extra=None):
    m = {"id": id_, "homeID": id_ * 10, "awayID": id_ * 10 + 1, "home_name": local, "away_name": visita, "date_unix": int(inicio), "status": status,
         "homeGoalCount": goles[0], "awayGoalCount": goles[1], "competition_id": comp, "game_week": 5}
    m.update(extra or {})
    return m


def escenario():
    n = ESTADO["escenario"]
    sydney = partido(8597530, A_LEAGUE, "Western Sydney Wanderers", "Adelaide United", SYDNEY)
    if n in ("agenda", "agenda_final"):
        return [
            partido(11, 151, "Sporting Cristal", "Melgar", lima(19, 13, 30), "inprogress", (2, 1), {"minute": 68}),
            partido(12, 151, "Alianza Lima", "Universitario", lima(19, 17, 30)),
            partido(13, 151, "Cienciano", "Sport Huancayo", lima(19, 20)),
            partido(14, LA_LIGA, "Real Sociedad", "Valencia", lima(19, 14, 30), "halftime", (0, 0)),
            partido(15, LA_LIGA, "Barcelona", "Athletic Club", lima(19, 15, 45)),
            partido(16, LA_LIGA, "Sevilla", "Real Betis", lima(19, 18)),
            partido(17, 161, "River Plate", "Estudiantes", lima(19, 19)),
            partido(18, 161, "Boca Juniors", "Talleres", lima(19, 21, 30)),
            partido(19, 171, "Palmeiras", "Flamengo", lima(19, 19, 30)),
            partido(20, 181, "Arsenal", "Chelsea", lima(19, 19, 45)),
            partido(21, 151, "Sport Boys", "ADT", lima(19, 22)),
            partido(22, 151, "Cusco FC", "Alianza Atlético", lima(20, 16)),
            partido(23, LA_LIGA, "Atlético de Madrid", "Real Madrid", lima(20, 15), "complete" if n == "agenda_final" else "incomplete", (2, 0)),
            partido(24, 161, "Vélez Sarsfield", "Lanús", lima(20, 18)),
            partido(25, 161, "Independiente", "Racing Club", lima(18, 20), "complete", (1, 2)),
            partido(26, 171, "Santos", "Grêmio", lima(18, 21), "complete", (2, 2)),
        ]
    if n == "capturas":  # 23:35 del jueves en Lima
        return [sydney, partido(8749311, MLS, "Seattle Sounders", "Real Salt Lake", SEATTLE)]
    if n == "seattle_en_vivo":  # respuesta que confirma 1-0 al minuto 60
        return [sydney, partido(8749311, MLS, "Seattle Sounders", "Real Salt Lake", SEATTLE, "inprogress", (1, 0), {"minute": 60})]
    if n == "vacia":  # el proveedor responde sin confirmar (0-0 por defecto)
        return [sydney, partido(8749311, MLS, "Seattle Sounders", "Real Salt Lake", SEATTLE)]
    if n == "variados":
        return [
            sydney,
            partido(8749311, MLS, "Seattle Sounders", "Real Salt Lake", SEATTLE, "inprogress", (0, 0), {"minute": 60}),  # en vivo con 0-0
            partido(9000001, LA_LIGA, "FC Barcelona", "Villarreal", lima(19, 21, 0), "halftime", (1, 1)),  # descanso
            partido(9000002, LA_LIGA, "Real Madrid", "Celta de Vigo", lima(19, 20, 0), "postponed"),  # aplazado
            partido(9000003, LA_LIGA, "Sevilla FC", "Real Betis", lima(19, 19, 30), "complete", (2, 1)),  # finalizado
            partido(9000004, LA_LIGA, "Valencia CF", "Rayo Vallecano", lima(19, 21, 30)),  # sin confirmar
        ]
    return []


def ligas_json():
    def liga(pais, nombre, sid):
        return {"country": pais, "name": f"{pais} {nombre}", "league_name": None, "season": [{"id": sid, "year": 2026}]}

    espana = liga("Spain", "La Liga", LA_LIGA)
    espana["season"].append({"id": 17198, "year": 2025})
    return [liga("Australia", "A-League", A_LEAGUE), liga("USA", "MLS", MLS), espana,
            liga("Peru", "Liga 1", 151), liga("Argentina", "Liga Profesional", 161),
            liga("Brazil", "Brasileirão", 171), liga("England", "Premier League", 181)]


async def _get_falso(endpoint, **params):
    if endpoint == "league-list":
        return {"success": True, "data": ligas_json(), "pager": {"max_page": 1}}
    if endpoint == "todays-matches":
        d = params["date"]
        return {"success": True, "data": [m for m in escenario() if dia_lima(m["date_unix"]) == d], "pager": {"max_page": 1}}
    if endpoint == "league-matches":
        return {"success": True, "data": [m for m in escenario() if m["competition_id"] == params["season_id"]], "pager": {"max_page": 1}}
    raise footystats.FootyStatsError("respuesta", "endpoint no simulado")


async def _asegurar_falso():
    # Lo que haría una respuesta real de FootyStats: la cabecera Date trae la hora UTC verdadera
    local = reloj.hora_local()
    reloj.registrar(email.utils.formatdate(ESTADO["real"], usegmt=True), local, local, "simulación")


footystats._get = _get_falso
reloj.hora_local = lambda: ESTADO["real"] + SESGO_RELOJ_S
reloj.asegurar = _asegurar_falso


@app_mod.app.get("/__escenario/{nombre}")
async def cambiar(nombre: str, real: float | None = None, reiniciar: bool = False):
    ESTADO["escenario"] = nombre
    hora = lima(19, 15, 5) if nombre.startswith("agenda") else lima(19, 23, 35) if nombre == "capturas" else lima(19, 23)
    ESTADO["real"] = real if real is not None else hora
    await _asegurar_falso()
    en_vivo.ULTIMO.clear()
    footystats._cache_dia.clear()
    if reiniciar:
        marcadores.reiniciar()
    return {"escenario": nombre, "real_utc": ESTADO["real"], "reloj_local": reloj.hora_local()}


# ───────── API-Football simulada + historial sintético (todo es simulación, nada viene de proveedores reales) ─────────

import numpy as np  # noqa: E402

import api_football  # noqa: E402
import en_vivo  # noqa: E402
import prediccion_fs  # noqa: E402
import pronosticos_previos  # noqa: E402
import vinculos  # noqa: E402

vinculos.CON_DISCO = False
AF = {"escenario": "ninguno"}


def fx(goles, corto, elapsed, extra=None, **kw):
    nulo = (None, None)
    return {
        "fixture": {"id": 111, "timestamp": int(SEATTLE), "status": {"long": "x", "short": corto, "elapsed": elapsed, "extra": extra}},
        "league": {"id": 253, "name": "Major League Soccer", "country": "USA", "season": 2026, "round": kw.get("ronda", "Play-offs - Round 1")},
        "teams": {"home": {"id": 1, "name": "Seattle Sounders"}, "away": {"id": 2, "name": "Real Salt Lake"}},
        "goals": {"home": goles[0], "away": goles[1]},
        "score": {"halftime": {"home": 0, "away": 0}, "fulltime": {"home": kw.get("ft", nulo)[0], "away": kw.get("ft", nulo)[1]},
                  "extratime": {"home": kw.get("et", nulo)[0], "away": kw.get("et", nulo)[1]}, "penalty": {"home": kw.get("pen", nulo)[0], "away": kw.get("pen", nulo)[1]}},
    }


def fixtures_af():
    n = AF["escenario"]
    if n == "peru":
        partido = fx((2, 1), "2H", 68)
        partido["fixture"].update(id=222, timestamp=int(lima(19, 13, 30)))
        partido["league"].update(id=281, name="Liga 1", country="Peru", round="Clausura - 8")
        partido["teams"] = {"home": {"id": 10, "name": "Sporting Cristal"}, "away": {"id": 11, "name": "Melgar"}}
        return [partido]
    if n == "seattle_76":
        return [fx((1, 1), "2H", 76)]
    if n == "seattle_79":
        return [fx((2, 1), "2H", 79)]
    if n == "seattle_80_corregido":
        return [fx((1, 1), "2H", 80)]
    if n == "penales":
        return [fx((2, 2), "P", 120, ft=(1, 1), et=(1, 1), pen=(4, 3))]
    return []


async def _af_get(endpoint, **params):
    if AF["escenario"] == "desconectada":
        raise api_football.APIFootballError("credenciales", "API-Football rechazó la clave")
    if endpoint == "leagues":
        return {"response": [{"league": {"id": 253, "name": "Major League Soccer", "type": "League"}, "country": {"name": "USA"}, "seasons": [{"year": 2026, "current": True, "coverage": {"fixtures": {"events": True}}}]}]}, {}
    return {"response": fixtures_af()}, {"dia_restantes": 7000, "dia_limite": 7500}


api_football._get = _af_get


@app_mod.app.get("/__af/{nombre}")
async def cambiar_af(nombre: str):
    """Cambia lo que 'responde' la API-Football simulada. 'sin_clave' quita la clave."""
    AF["escenario"] = nombre
    if nombre == "sin_clave":
        os.environ.pop("API_FOOTBALL_KEY", None)
    else:
        os.environ["API_FOOTBALL_KEY"] = "clave-simulada"
    api_football.reiniciar()
    return {"af": nombre, "clave": api_football.configurada()}


# Historial sintético: 320 partidos con minutos de gol, para que la validación con estados históricos corra
_rng = np.random.default_rng(7)
_partidos = []
for i in range(320):
    gl, gv = int(_rng.poisson(1.5)), int(_rng.poisson(1.1))
    _partidos.append({"id": i, "h": i % 8, "a": (i + 3) % 8, "hn": f"E{i % 8}", "an": f"E{(i + 3) % 8}", "t": 1_700_000_000 + i * 43200, "s": "complete", "hg": gl, "ag": gv, "hx": None, "ax": None,
                      "ml": sorted(float(x) for x in _rng.uniform(1, 90, gl)), "mv": sorted(float(x) for x in _rng.uniform(1, 90, gv)), "sid": 1})
_hist = prediccion_fs.Historial(_partidos)
_objetivo = {"id": 8749311, "h": 100, "a": 101, "hn": "Seattle Sounders", "an": "Real Salt Lake", "t": int(SEATTLE), "s": "incomplete", "hg": 0, "ag": 0, "hx": None, "ax": None}


async def _previa(season_id, match_id, detalle=False):
    if ESTADO["escenario"].startswith("agenda"):
        partido_elegido = next((m for m in escenario() if m["id"] == match_id and m["competition_id"] == season_id), None)
        if not partido_elegido:
            return None
        if match_id == 22:
            return {"estado": "historial_insuficiente", "mensaje": "Historial insuficiente para este partido",
                    "detalle": ["Cusco FC tiene 4 partidos previos en esta competición (mínimo 8)."]}
        p = partido_elegido
        resumen = {
            "estado": "ok", "partido": {"id": match_id, "local": p["home_name"], "visitante": p["away_name"], "liga": "España · La Liga"},
            "resultado_1x2": {"local": 0.3463, "empate": 0.2653, "visitante": 0.3884},
            "goles_esperados": {"local": 1.31, "visitante": 1.54},
            "mas_2_5": {"si": 0.541, "no": 0.459}, "ambos_marcan": {"si": 0.593, "no": 0.407},
            "historial": {"partidos": 732, "temporadas": ["2025", "2026"], "desde": "2025-01-11", "hasta": "2026-11-18",
                          "partidos_local": 70, "partidos_visitante": 71, "desactualizado": False},
            "modelo": {"variante": "xg"},
            "calidad": {"estado": "medida", "n_historial": 732, "partidos_entrenamiento": 585, "partidos_prueba": 147,
                        "prueba_desde": "2026-05-10", "prueba_hasta": "2026-11-18",
                        "mercados": {"resultado_1x2": {"veredicto": "similar_a_referencia", "logloss_modelo": 1.03, "logloss_referencia": 1.04}}},
        }
        if detalle:
            resumen["mercados"] = prediccion_fs._mercados_goles(prediccion_fs._matriz(np.array([1.31]), np.array([1.54]))[0])
            resumen["cuotas"] = prediccion_fs._bloque_cuotas({"1": 2.78, "x": 3.4, "2": 2.5})
        return resumen
    return {"estado": "ok", "partido": {"id": match_id, "local": "Seattle Sounders", "visitante": "Real Salt Lake"}, "goles_esperados": {"local": 1.6, "visitante": 1.1},
            "resultado_1x2": {"local": 0.48, "empate": 0.27, "visitante": 0.25}, "mas_2_5": {"si": 0.52, "no": 0.48}, "ambos_marcan": {"si": 0.55, "no": 0.45}}


async def _contexto(season_id, match_id):
    return {"pais": "USA", "nombre": "MLS"}, [1], _hist, _objetivo


prediccion_fs.predecir_partido = _previa
prediccion_fs._contexto = _contexto
pronosticos_previos.obtener = lambda match_id: None  # el pronóstico previo sale de _previa


async def _usuario_local(authorization):
    if authorization == "Bearer sesion-de-prueba":
        return {"id": "prueba", "email": None}
    return None


async def _chat(mensaje):
    return "Respuesta local"


app_mod.db.usuario_desde_token = _usuario_local
app_mod.conversar_general = _chat


async def _historial_vacio(*args):
    return []


async def _sin_escrituras(*args, **kwargs):
    return True


async def _debate(res, texto):
    return {"modo": "libre", "datos_matematicos": {},
            "debate_agentes": {"conclusion_comentarista": "Análisis local", "analisis_tactico": "Prueba táctica"}}


app_mod.db.listar_predicciones = _historial_vacio
app_mod.db.guardar_consulta = _sin_escrituras
app_mod.db.guardar_prediccion = _sin_escrituras
app_mod.debatir_prediccion = _debate


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app_mod.app, host="127.0.0.1", port=8002)
