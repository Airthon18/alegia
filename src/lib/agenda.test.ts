import { describe, expect, it, afterEach } from "vitest";
import { analizable, coincide, combinar, elegir, fechaLima, type Partido } from "./agenda";
import { guardarRetorno, inicio, leerRetorno, type Retorno } from "./retorno";
import { porcentajesQueSuman100 } from "./porcentajes";

const ahora = Date.parse("2026-11-20T05:00:01Z") / 1000;
const p: Partido = {
  id: 12, competicion_id: 3, local: "Atlético", visitante: "Sevilla", liga: { pais: "Spain", nombre: "La Liga" },
  inicio_unix: ahora - 40, dia_peru: "2026-11-19", estado: "proximo", minuto: null, etiqueta: "Próximo", nota: null,
  marcador: { estado: "no_disponible", local: null, visitante: null }, consultado_unix: ahora - 120,
};
const confirmado: Partido = { ...p, fuente: "API-Football", estado: "en_juego", fase: "1T", minuto: 1,
  marcador: { estado: "confirmado", local: 0, visitante: 0 }, consultado_unix: ahora };

describe("agenda pública", () => {
  it("busca equipo, país y competición sin tildes", () => {
    for (const texto of ["atletico", "Espana", "la liga"]) expect(coincide(p, texto)).toBe(true);
  });
  it("cambia de día a medianoche de Lima", () => {
    expect(fechaLima(ahora - 2)).toBe("2026-11-19");
    expect(fechaLima(ahora)).toBe("2026-11-20");
  });
  it("da prioridad al marcador vigente al cruzar medianoche y no duplica el ID", () => {
    const datos = combinar([p, p], [confirmado, p], ahora);
    expect(datos).toHaveLength(1);
    expect(datos[0].estado).toBe("en_juego");
    expect(datos[0].marcador.local).toBe(0);
    expect(analizable(datos[0])).toBe(true);
  });
  it("pasada la hora, sin confirmación, no inventa marcador ni minuto", () => {
    const [x] = combinar([p], [], ahora);
    expect(x.estado).toBe("por_confirmar");
    expect(x.marcador.local).toBeNull();
    expect(analizable(x)).toBe(false);
    expect(analizable({ ...confirmado, minuto: null })).toBe(false);
  });
  it("el final y las correcciones se imponen a una captura anterior", () => {
    const final: Partido = { ...confirmado, estado: "finalizado" };
    expect(combinar([final], [confirmado], ahora)[0].estado).toBe("finalizado");
    expect(combinar([p], [confirmado], ahora + 1900)[0].estado).toBe("por_confirmar");
  });
  it("bloquea prórrogas sin resultado a 90 minutos y marcadores anteriores", () => {
    const extra: Partido = { ...confirmado, estado: "prorroga", minuto: 110, fase: "prorroga" };
    expect(analizable(extra)).toBe(false);
    expect(analizable({ ...extra, resultado_90: { local: 1, visitante: 1 } })).toBe(true);
    expect(analizable({ ...confirmado, marcador: { ...confirmado.marcador, desactualizado: true } })).toBe(false);
  });
  it("reparte el redondeo de 1X2 hasta sumar cien", () => {
    for (const tres of [[0.3333, 0.3333, 0.3333], [0, 0.7812, 0.2187], [0.993, 0.006, 0.001]]) {
      expect(porcentajesQueSuman100(tres).reduce((a, b) => a + Math.round(b * 10), 0)).toBe(1000);
    }
  });
});

describe("retorno de la autenticación", () => {
  afterEach(() => guardarRetorno(null));
  const dato: Retorno = { destino: "partido", modo: "registro", partido: elegir(p, "goles"),
    agenda: { ...inicio, buscar: "Atletico", elegido: 12 }, scroll: 551, creado: Date.now() };
  it("conserva mercado, temporada, filtros y posición sin credenciales", () => {
    guardarRetorno(dato);
    expect(leerRetorno()).toEqual(dato);
    guardarRetorno(null);
    expect(leerRetorno()).toBeNull();
  });
  it("descarta entradas inválidas, caducadas o del futuro", () => {
    for (const valor of [{ ...dato, creado: Date.now() - 21 * 60000 }, { ...dato, creado: Date.now() + 5000 },
      { ...dato, partido: { ...dato.partido, id: -1 } }, { ...dato, destino: "https://externo.test" }]) {
      sessionStorage.setItem("alegia_prediccion_tab", JSON.stringify(valor));
      expect(leerRetorno()).toBeNull();
    }
  });
});
