import { z } from "zod";

const texto = z.string().max(200);
const id = z.number().int().positive().safe();
const fecha = z.string().regex(/^\d{4}-\d{2}-\d{2}$/).refine(v => {
  const d = new Date(v + "T12:00:00Z");
  return Number.isFinite(+d) && d.toISOString().slice(0, 10) === v;
});
const seleccion = z.object({
  id, temporada: id.nullable(), local: texto.min(1), visitante: texto.min(1), fecha,
  mercado: z.enum(["resultado", "local", "empate", "visitante", "goles", "ambos", "previo"]),
  proximos: z.object({ buscar: texto, equipo: texto, fecha: z.union([fecha, z.literal("")]) }).optional(),
  vivo: z.object({ buscar: texto, pais: texto, liga: z.string().max(420) }).optional(),
});
const agenda = z.object({
  dia: z.enum(["hoy", "manana", "vivo", "resultados"]),
  buscar: texto, pais: texto, liga: z.string().max(420), elegido: id.nullable(),
});
const retorno = z.object({
  destino: z.enum(["inicio", "prediccion", "cuenta", "historial", "noticias", "admin", "partido"]),
  tab: z.enum(["proximos", "envivo", "chat", "equipos"]).optional(),
  partido: seleccion.optional(), agenda, scroll: z.number().min(0).max(10000000),
  creado: z.number().int(), modo: z.enum(["registro", "login"]),
}).refine(v => v.destino !== "partido" || !!v.partido);

export type Seleccion = z.infer<typeof seleccion>;
export type Mercado = Seleccion["mercado"];
export type Filtros = z.infer<typeof agenda>;
export type Retorno = z.infer<typeof retorno>;
export type Accion = Pick<Retorno, "destino" | "tab" | "partido">;
export type Abrir = (accion: Accion, modo?: Retorno["modo"]) => void;

export const inicio: Filtros = { dia: "hoy", buscar: "", pais: "", liga: "", elegido: null };
const clave = "alegia_prediccion_tab";

export function guardarRetorno(valor: Retorno | null) {
  try {
    if (valor) sessionStorage.setItem(clave, JSON.stringify(valor));
    else sessionStorage.removeItem(clave);
  } catch { /* El navegador puede impedir el almacenamiento. */ }
}

export function vigente(valor: Retorno) {
  const edad = Date.now() - valor.creado;
  return edad >= 0 && edad < 20 * 60_000;
}

export function leerRetorno(): Retorno | null {
  try {
    const dato = retorno.safeParse(JSON.parse(sessionStorage.getItem(clave) ?? "null"));
    if (dato.success && vigente(dato.data)) return dato.data;
  } catch { /* Se descarta cualquier formato anterior o incompleto. */ }
  guardarRetorno(null);
  return null;
}
