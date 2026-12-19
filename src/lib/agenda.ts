import { admitePrediccionEnVivo, senalDirecta, ESTADOS_EN_VIVO, normalizar, type PartidoVivo } from "./enVivo";
import type { Mercado, Seleccion } from "./retorno";

export type Partido = PartidoVivo;
export interface Agenda {
  fecha: string;
  ahora_unix: number;
  consultado_unix: number;
  intervalo_s: number;
  estado_consulta: "parcial" | "ok";
  obsoleto: boolean;
  avisos: string[];
  partidos: Partido[];
}

export interface Liga {
  pais: string;
  nombre: string;
  competicion_id: number;
}

const ALIAS_PAIS: Record<string, string> = {
  England: "Inglaterra", Scotland: "Escocia", Portugal: "Portugal", World: "Mundo", China: "China",
  USA: "Estados Unidos",
  Germany: "Alemania",
  Europe: "Europa",
  Netherlands: "Países Bajos",
  France: "Francia",
  Italy: "Italia",
  Belgium: "Bélgica",
  Brazil: "Brasil",
  Japan: "Japón",
  Mexico: "México",
  "Republic of Ireland": "Irlanda",
  "Northern Ireland": "Irlanda del Norte",
  Philippines: "Filipinas",
  Peru: "Perú",
  "South Korea": "Corea del Sur",
  "South America": "Sudamérica",
  Africa: "África",
  Panama: "Panamá",
  International: "Internacional",
  UAE: "Emiratos Árabes Unidos",
  Spain: "España",
};

export const nombrePais = (pais: string) => ALIAS_PAIS[pais] ?? pais;
export const claveLiga = (p: Partido) => p.liga ? p.liga.pais + "|" + p.liga.nombre : "otra|" + p.competicion_id;
export const enJuego = (p: Partido) => ESTADOS_EN_VIVO.includes(p.estado);
export function analizable(p: Partido) {
  if (!p.competicion_id) return false;
  if (p.estado === "proximo") return true;
  if (!admitePrediccionEnVivo(p) || p.marcador.desactualizado) return false;
  if (p.estado === "prorroga" || p.estado === "penales") return !!p.resultado_90;
  return p.minuto != null || p.fase === "descanso";
}

export function accionPartido(p: Partido) {
  if (p.estado === "finalizado") return "Ver resultado";
  if (!analizable(p)) return "Ver partido";
  return enJuego(p) ? "Analizar en vivo" : "Ver predicción";
}

const formato = new Intl.DateTimeFormat("sv-SE", { timeZone: "America/Lima", year: "numeric", month: "2-digit", day: "2-digit" });
export const fechaLima = (unix: number) => formato.format(new Date(unix * 1000));

export function elegir(p: Partido, mercado: Mercado = "resultado"): Seleccion {
  return { id: p.id, temporada: p.competicion_id, local: p.local, visitante: p.visitante, fecha: p.dia_peru, mercado };
}

export function coincide(p: Partido, texto: string) {
  if (!texto.trim()) return true;
  const pais = p.liga?.pais || "";
  return normalizar([p.local, p.visitante, p.liga?.nombre, pais, nombrePais(pais)].join(" ")).includes(normalizar(texto.trim()));
}

export function combinar(partidos: Partido[], vivos: Partido[], ahora: number, vigencia = 300): Partido[] {
  const mapa = new Map<number, Partido>();
  for (const partido of [...partidos, ...vivos]) {
    if (!partido?.id || !partido.inicio_unix) continue;
    let p: Partido = {
      ...partido, local: partido.local || "Local por definir", visitante: partido.visitante || "Visitante por definir",
      marcador: partido.marcador ?? { estado: "no_disponible", local: null, visitante: null },
    };
    const edad = ahora - p.consultado_unix;
    const atrasado = enJuego(p) && edad > (senalDirecta(p) ? vigencia : 300);
    if ((p.estado === "proximo" && p.inicio_unix <= ahora) || (atrasado && (!senalDirecta(p) || edad > 1800))) {
      p = { ...p, estado: "por_confirmar", etiqueta: "Por confirmar", minuto: null, fase: null,
        marcador: { estado: "no_disponible", local: null, visitante: null } };
    } else if (atrasado) p.senal_atrasada = true;
    const previo = mapa.get(p.id);
    if (previo) {
      const vigente = enJuego(previo) && !previo.senal_atrasada && previo.marcador.estado === "confirmado";
      if (previo.estado === "finalizado" && p.estado !== "finalizado") continue;
      if (vigente && (["por_confirmar", "proximo"].includes(p.estado) || p.senal_atrasada)) continue;
      if (previo.consultado_unix > p.consultado_unix && p.estado !== "finalizado" && !["proximo", "por_confirmar"].includes(previo.estado)
        && !(senalDirecta(p) && enJuego(p) && !p.senal_atrasada)) continue;
      p = { ...p, liga: p.liga ?? previo.liga, competicion_id: p.competicion_id ?? previo.competicion_id,
        escudo_local: p.escudo_local || previo.escudo_local, escudo_visitante: p.escudo_visitante || previo.escudo_visitante };
    }
    mapa.set(p.id, p);
  }
  return [...mapa.values()].sort((a, b) => a.inicio_unix - b.inicio_unix || a.id - b.id);
}
