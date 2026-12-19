import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useReloj } from "@/hooks/useAgenda";
import { publico } from "@/lib/api";
import { fechaLima, coincide, elegir, nombrePais, type Liga, type Partido } from "@/lib/agenda";
import { normalizar } from "@/lib/enVivo";
import type { Abrir, Seleccion } from "@/lib/retorno";
import { Buscador, Listado, VentanaPartido } from "./Partidos";
import { useAuth } from "@/hooks/useAuth";
import { Analisis } from "./Analisis";

interface Proximo {
  id: number;
  local: string;
  visitante: string;
  fecha_unix: number;
  escudo_local?: string;
  escudo_visitante?: string;
}

interface Props {
  seleccion?: Seleccion;
  seleccionar: (s?: Seleccion) => void;
  irEnVivo: () => void;
  solicitar?: Abrir;
}

export function Proximos({ seleccion, seleccionar, irEnVivo, solicitar }: Props) {
  const { ahora, visible } = useReloj();
  const { user } = useAuth();
  const [ficha, setFicha] = useState<number>();
  const [buscar, setBuscar] = useState(seleccion?.proximos?.buscar ?? "");
  const [equipo, setEquipo] = useState(seleccion?.proximos?.equipo ?? "");
  const [fecha, setFecha] = useState(seleccion?.proximos?.fecha ?? "");
  const [competicion, setCompeticion] = useState(seleccion?.temporada);
  const [elegido, setElegido] = useState(seleccion?.id);
  const ligas = useQuery({
    queryKey: ["ligas"], queryFn: ({ signal }) => publico<{ ligas: Liga[] }>("/api/ligas", signal),
    staleTime: 600000, enabled: visible,
  });
  const opciones = (ligas.data?.ligas ?? []).filter(l =>
    normalizar([l.pais, nombrePais(l.pais), l.nombre].join(" ")).includes(normalizar(buscar.trim())));
  const liga = opciones.find(l => l.competicion_id === competicion) ?? (!buscar ? opciones[0] : undefined);
  const sid = liga?.competicion_id;
  const proximos = useQuery({
    queryKey: ["proximos", sid],
    queryFn: ({ signal }) => publico<{ partidos: Proximo[] }>("/api/competiciones/" + sid + "/proximos", signal),
    enabled: visible && !!sid, staleTime: 60000, refetchInterval: 60000,
  });
  function cambiar(id?: number) {
    setCompeticion(id);
    setFicha(undefined);
    setFecha("");
    setEquipo("");
    setElegido(undefined);
    seleccionar(undefined);
  }
  const partidos: Partido[] = (proximos.data?.partidos ?? []).map(p => ({
    ...p, local: p.local || "Local por definir", visitante: p.visitante || "Visitante por definir",
    inicio_unix: p.fecha_unix, dia_peru: fechaLima(p.fecha_unix), competicion_id: sid,
    estado: p.fecha_unix > ahora ? "proximo" : "por_confirmar", etiqueta: "Programado",
    liga: { pais: liga.pais, nombre: liga.nombre }, minuto: null, nota: null,
    marcador: { estado: "no_disponible", local: null, visitante: null },
    consultado_unix: Math.floor(ahora),
  }));
  const ver = partidos.find(p => p.id === (seleccion?.id ?? ficha));
  const lista = partidos.filter(p => p.estado === "proximo" && (!fecha || p.dia_peru === fecha) && coincide(p, equipo));
  function abrir(p: Partido) {
    setElegido(p.id);
    if (!user && solicitar) setFicha(p.id);
    else seleccionar({ ...elegir(p), proximos: { buscar, equipo, fecha } });
  }
  function cerrar() {
    setFicha(undefined);
    seleccionar(undefined);
  }
  const error = ligas.error || proximos.error;
  return <div className="upcoming stack">
    <div className="card upcoming-controls">
      <Buscador valor={buscar} titulo="Buscar país o liga" cambiar={v => { setBuscar(v); cambiar(); }} />
      <label>Competición
        <select className="control" value={liga?.competicion_id || ""} onChange={e => cambiar(Number(e.target.value))}>
          <option disabled value="">{opciones.length ? "Elige una liga" : "Sin coincidencias"}</option>
          {opciones.map(l => <option key={l.competicion_id} value={l.competicion_id}>{nombrePais(l.pais)} · {l.nombre}</option>)}
        </select>
      </label>
      <label>Fecha en Perú
        <input type="date" className="control" value={fecha} onChange={e => setFecha(e.target.value)} />
      </label>
      <Buscador titulo="Filtrar por equipo" valor={equipo} cambiar={setEquipo} />
    </div>
    {error && <p className="notice" role="alert">{error.message}<button className="text-btn" onClick={() => ligas.error ? ligas.refetch() : proximos.refetch()}>Reintentar</button></p>}
    {ligas.isLoading || proximos.isLoading ? <p role="status">Cargando calendario…</p> :
      !error && !lista.length && <p className="empty">{!opciones.length || equipo || fecha ? "Sin resultados para tu búsqueda" : sid ? "No hay próximos partidos programados en esta competición." : "Elige una competición."}</p>}
    <Listado partidos={lista} elegido={elegido} seleccionar={abrir} abrir={abrir} porFecha />
    {ver && <VentanaPartido p={ver} cerrar={cerrar}>
      {ver.estado === "proximo" && seleccion && user ? <Analisis p={ver} seleccion={seleccion} cambiar={seleccionar} cerrar={cerrar} />
        : ver.estado === "proximo" && solicitar ? <button className="btn primary" onClick={() => {
          setFicha(undefined);
          solicitar({ destino: "partido", partido: { ...elegir(ver), proximos: { buscar, equipo, fecha } } });
        }}>Ver predicción</button>
        : <button className="btn primary" onClick={irEnVivo}>Consultar estado en vivo</button>}
    </VentanaPartido>}
    {seleccion && !ver && !proximos.isFetching && <button className="text-btn" onClick={irEnVivo}>Revisar el estado actual del encuentro</button>}
  </div>;
}
