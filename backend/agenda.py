"""Cartelera pública. Los campos ajenos al calendario se quedan en el servidor."""
from datetime import date
from typing import Literal

from pydantic import BaseModel

import en_vivo
import footystats
import presentacion
import reloj
from estados_partido import clasificar, dia_lima, evaluar_marcador


class Competicion(BaseModel):
    pais: str
    nombre: str


class Marcador(BaseModel):
    estado: Literal["confirmado", "provisional", "no_disponible"]
    local: int | None
    visitante: int | None
    recibido_unix: int | None = None


class PartidoAgenda(BaseModel):
    id: int
    competicion_id: int | None
    liga: Competicion | None
    local: str
    visitante: str
    escudo_local: str | None
    escudo_visitante: str | None
    inicio_unix: int
    dia_peru: str
    estado: Literal["proximo", "por_confirmar", "en_juego", "descanso", "prorroga", "penales",
                    "finalizado", "suspendido", "cancelado", "aplazado"]
    etiqueta: str
    minuto: int | None
    nota: str | None
    marcador: Marcador
    consultado_unix: int


class Agenda(BaseModel):
    fecha: str
    ahora_unix: int
    consultado_unix: int
    intervalo_s: int
    estado_consulta: Literal["ok", "parcial"]
    obsoleto: bool
    avisos: list[str]
    partidos: list[PartidoAgenda]


async def consultar(fecha: date) -> Agenda:
    ahora = reloj.ahora()
    dia = fecha.isoformat()
    cuerpo = await footystats.partidos_del_dia(dia)
    consultado = int(cuerpo["consultado"])
    avisos = []
    if not cuerpo.get("completo", True):
        avisos.append("Cobertura parcial. Faltan partidos del calendario.")
    if cuerpo.get("obsoleto"):
        causa = "Se alcanzó el límite de consultas." if cuerpo.get("tipo") == "limite" else "Falló la actualización."
        avisos.append(f"Datos atrasados. {causa}")
    try:
        mapa = en_vivo.mapa_ligas(await footystats.ligas_cacheadas())
    except footystats.FootyStatsError:
        mapa = {}
        avisos.append("No se pudo actualizar la lista de competiciones.")

    unicos: dict[int, PartidoAgenda] = {}
    incompletos = False
    for m in cuerpo["partidos"]:
        if dia_lima(m["t"]) != dia:
            continue
        estado = clasificar(m["s"], m["t"], ahora, m.get("min"), edad_dato_s=ahora - consultado)
        estado["nota"] = presentacion.texto(estado["nota"])
        goles = evaluar_marcador(estado["estado"], m["hg"], m["ag"])
        if goles["estado"] != "no_disponible":
            goles["recibido_unix"] = consultado
        if not m["hn"] or not m["an"] or m["comp"] not in mapa:
            incompletos = True
        anterior = unicos.get(m["id"])
        if anterior and (anterior.estado == "finalizado" or
                         (anterior.marcador.estado == "confirmado" and goles["estado"] != "confirmado")):
            continue
        unicos[m["id"]] = PartidoAgenda(
            id=m["id"], competicion_id=m["comp"], liga=mapa.get(m["comp"]),
            local=m["hn"] or "Local por definir", visitante=m["an"] or "Visitante por definir",
            escudo_local=m.get("escudo_local"), escudo_visitante=m.get("escudo_visitante"),
            inicio_unix=m["t"], dia_peru=dia, consultado_unix=consultado, marcador=goles, **estado,
        )
    if incompletos:
        avisos.append("Faltan datos de algunos equipos o competiciones.")
    return Agenda(
        fecha=dia, ahora_unix=int(ahora), consultado_unix=consultado,
        intervalo_s=footystats.TTL_DIA_S if dia <= dia_lima(ahora) else 5 * footystats.TTL_DIA_S, estado_consulta="parcial" if avisos else "ok",
        obsoleto=cuerpo.get("obsoleto", False), avisos=avisos,
        partidos=sorted(unicos.values(), key=lambda p: (p.inicio_unix, p.id)),
    )
