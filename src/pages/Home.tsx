import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { CalendarDays, ChevronRight, Clock3, Globe2, ListFilter, Loader2, MessagesSquare, Radio, RotateCw, SlidersHorizontal, Sparkles, Trophy, UsersRound } from "lucide-react";
import { useAgenda } from "@/hooks/useAgenda";
import { useAuth } from "@/hooks/useAuth";
import { accionPartido, analizable, claveLiga, coincide, elegir, enJuego, nombrePais, type Partido } from "@/lib/agenda";
import { fechaCompletaPeru, horaPeru, textoFase } from "@/lib/enVivo";
import { inicio, type Abrir, type Filtros, type Mercado, type Seleccion } from "@/lib/retorno";
import { Bandera, Buscador, Destacado, Ficha, Listado, MercadosIniciales, VentanaPartido } from "@/components/Partidos";
import { Planes } from "@/components/Planes";
import { Dialog, DialogContent, DialogTitle, DialogDescription, DialogTrigger } from "@/components/ui/dialog";

const Analisis = lazy(() => import("@/components/Analisis").then(m => ({ default: m.Analisis })));

interface Props {
  filtros: Filtros;
  cambiar: (f: Filtros) => void;
  abrir: Abrir;
  seleccion?: Seleccion;
  seleccionar: (s?: Seleccion) => void;
  explorar: () => void;
  soloVivo?: boolean;
  irProximos?: () => void;
}

const dias = [
  { id: "hoy", label: "Hoy", titulo: "Partidos de hoy" },
  { id: "manana", label: "Mañana", titulo: "Partidos de mañana" },
  { id: "vivo", label: "En vivo", titulo: "Partidos en vivo" },
  { id: "resultados", label: "Resultados recientes", titulo: "Resultados recientes" },
] as const;

export default function Home({ filtros, cambiar, abrir, seleccion, seleccionar, explorar, soloVivo, irProximos }: Props) {
  const { user } = useAuth();
  const { dia, buscar, pais, liga } = filtros;
  const datos = useAgenda(dia, seleccion?.fecha);
  const [filtrosAbiertos, setFiltrosAbiertos] = useState(false);
  const [detalle, setDetalle] = useState<number>();
  const panel = useRef<HTMLDivElement>(null);
  const porDia = datos.partidos;
  const lista = porDia.filter(p => (!pais || p.liga?.pais === pais) && (!liga || claveLiga(p) === liga) && coincide(p, buscar));
  const filtrando = !!(buscar || pais || liga);
  const principal = lista.find(p => enJuego(p) && !p.senal_atrasada && p.marcador?.estado === "confirmado") ??
    lista.find(p => p.estado === "proximo" && p.inicio_unix > datos.ahora);
  const elegido = lista.find(p => p.id === filtros.elegido) ?? lista.find(p => p.estado === "proximo") ?? principal ?? lista[0];
  const ver = datos.todos.find(p => p.id === (seleccion?.id ?? detalle) &&
    (!seleccion?.temporada || !p.competicion_id || p.competicion_id === seleccion.temporada));
  const volverDia = dias.find(d => d.id === dia);
  const paises = [...new Set(porDia.map(p => p.liga?.pais).filter(Boolean))].sort((a, b) => nombrePais(a).localeCompare(nombrePais(b), "es"));
  const ligas = new Map<string, { liga: Partido["liga"]; total: number }>();
  for (const p of porDia) {
    if (pais && p.liga?.pais !== pais) continue;
    const clave = claveLiga(p);
    ligas.set(clave, { liga: p.liga, total: (ligas.get(clave)?.total ?? 0) + 1 });
  }
  const vivos = lista.filter(enJuego);
  const otros = lista.filter(p => !enJuego(p));
  const limpiar = () => cambiar({ ...inicio, dia });

  function escoger(p: Partido) {
    cambiar({ ...filtros, elegido: p.id });
    if (!panel.current?.offsetWidth) setDetalle(p.id);
  }

  function solicitar(p: Partido, mercado: Mercado = "resultado") {
    cambiar({ ...filtros, elegido: p.id });
    if (mercado !== "previo" && !analizable(p)) {
      setDetalle(p.id);
      return;
    }
    const partido = elegir(p, mercado);
    if (soloVivo) partido.vivo = { buscar, pais, liga };
    abrir({ destino: "partido", partido });
  }

  function cerrar() {
    seleccionar(undefined);
    setDetalle(undefined);
  }

  useEffect(() => {
    if (seleccion) setDetalle(undefined);
  }, [seleccion]);

  function filtrarLiga(id: string) {
    cambiar({ ...filtros, liga: id, elegido: null });
    setFiltrosAbiertos(false);
  }

  const opciones = <>
    <label className="country">
      <span className="sr-only">País</span>
      <Globe2 /><select value={pais} onChange={e => cambiar({ ...filtros, pais: e.target.value, liga: "", elegido: null })}>
        <option value="">Todos los países</option>
        {paises.map(p => <option key={p} value={p}>{nombrePais(p)}</option>)}
      </select>
    </label>
    <div className="competition-list">
      <button aria-pressed={!liga} onClick={() => filtrarLiga("")}><ListFilter />Todas las ligas</button>
      {[...ligas].map(([id, l]) =>
        <button key={id} aria-pressed={liga === id} onClick={() => filtrarLiga(id)}>
          <Bandera pais={l.liga?.pais} />
          <span>{l.liga?.nombre || "Otras competiciones"}<small>{nombrePais(l.liga?.pais || "")}</small></span>
          <small>{l.total}</small>
        </button>)}
    </div>
    {filtrando && <button className="text-btn" onClick={() => { limpiar(); setFiltrosAbiertos(false); }}>Limpiar filtros</button>}
  </>;

  const abrirVista = (tab: "proximos" | "chat" | "equipos") => {
    abrir({ destino: "prediccion", tab });
  };
  const listar = (partidos: Partido[]) => <Listado partidos={partidos} elegido={elegido?.id} seleccionar={escoger} abrir={solicitar} reciente={dia === "resultados"} />;
  const fecha = datos.ahora + (dia === "manana" ? 86400 : 0);
  return <div className={soloVivo ? "live-page" : "shell home"}>
    <div className="section-title agenda-title">
      <div>
        {!soloVivo && <h1>{volverDia.titulo}</h1>}
        <div className="date-line"><CalendarDays />{dia === "resultados" ? "Ayer y hoy · " : ""}{fechaCompletaPeru(fecha)}</div>
      </div>
      <span className="time-zone"><Clock3 />Hora de Perú <b>{horaPeru(datos.ahora)}</b></span>
    </div>
    <div className="agenda-grid">
      <aside className="card filters">
        <div className="card-title"><Trophy />Competiciones</div>{opciones}
      </aside>
      <div className="schedule">
        {!soloVivo && <div className="date-tabs" aria-label="Fecha de partidos">
          {dias.map(d => <button key={d.id} aria-pressed={dia === d.id} onClick={() => {
            cambiar({ ...inicio, dia: d.id });
            cerrar();
          }}>
            {d.id === "vivo" && <Radio />}{d.label}
          </button>)}
        </div>}
        <div className="search-line">
          <Buscador valor={buscar} cambiar={v => cambiar({ ...filtros, buscar: v, elegido: null })} />
          <Dialog open={filtrosAbiertos} onOpenChange={setFiltrosAbiertos}>
            <DialogTrigger className="btn secondary filter-trigger" aria-label="Filtros" aria-pressed={!!(liga || pais)}><SlidersHorizontal /></DialogTrigger>
            <DialogContent className="ventana filters-mobile">
              <DialogTitle>Filtros</DialogTitle>
              <DialogDescription>País y competición</DialogDescription>
              {opciones}
              <button className="btn primary" onClick={() => setFiltrosAbiertos(false)}>Ver partidos</button>
            </DialogContent>
          </Dialog>
        </div>
        {principal && !filtrando && dia === "hoy" && <Destacado p={principal} seleccionar={() => {
          escoger(principal);
          if (panel.current?.offsetWidth) document.querySelector('[data-partido-id="' + principal.id + '"]')?.scrollIntoView({ block: "nearest" });
        }} />}
        {datos.avisos.length > 0 && <div className="notice" role="alert">
          <span>{datos.avisos.join(" ")}</span>
          <button className="text-btn" onClick={datos.reintentar}><RotateCw />Reintentar</button>
        </div>}
        {lista.length > 0 && (dia === "vivo" ? <>
          {vivos.length > 0 ? listar(vivos) : <p className="muted">Ningún partido en juego confirmado ahora.</p>}
          {otros.length > 0 && <><h3>Otros estados y finales recientes</h3>{listar(otros)}</>}
        </> : listar(lista))}
        {!lista.length && <div className="card empty" role="status">
          {datos.cargando ? <><Loader2 className="animate-spin" />Cargando partidos…</>
            : filtrando ? <>Sin resultados para tu búsqueda<button className="text-btn" onClick={limpiar}>Limpiar filtros</button></>
            : datos.avisos.length ? "No se pudo completar el calendario."
            : dia === "manana" ? <>El calendario de mañana aún no está disponible.<button className="text-btn" onClick={datos.reintentar}>Reintentar</button></>
            : dia === "vivo" ? "Ningún partido en juego ahora." : "No hay partidos para esta fecha"}
        </div>}
        {datos.actualizado && <div className="updated">Actualizado a las {horaPeru(datos.actualizado)} · Hora de Perú</div>}
      </div>
      <div className="selection-column" ref={panel}>
        {elegido && <Ficha p={elegido} abrir={solicitar} />}
        {!soloVivo && <section className="card tools-card">
          <div className="card-title"><Sparkles />Más análisis</div>
          <button onClick={irProximos ?? (() => abrirVista("proximos"))}><CalendarDays />Próximos partidos<ChevronRight /></button>
          <button onClick={() => abrirVista("chat")}><MessagesSquare />Chat IA<ChevronRight /></button>
          <button onClick={() => abrirVista("equipos")}><UsersRound />Por equipos · LaLiga<ChevronRight /></button>
        </section>}
      </div>
    </div>
    {ver && <VentanaPartido key={ver.id} p={ver} cerrar={cerrar}>
      {seleccion && user ? <Suspense fallback={<p role="status">Preparando la ficha…</p>}>
          <Analisis p={ver} seleccion={seleccion} cambiar={seleccionar} cerrar={cerrar} />
        </Suspense>
        : <>
          {analizable(ver) && <>
            <MercadosIniciales elegir={m => solicitar(ver, m)} />
            <button className="btn primary" onClick={() => solicitar(ver)}>{accionPartido(ver)}</button>
          </>}
          {ver.pronostico_previo && <button className="text-btn" onClick={() => solicitar(ver, "previo")}>Ver pronóstico previo</button>}
          {!analizable(ver) && <p className="muted">{textoFase(ver) || ver.nota || ver.etiqueta}</p>}
          <button className="btn secondary" onClick={cerrar}>Volver a la agenda</button>
        </>}
    </VentanaPartido>}
    {seleccion && !ver && !datos.cargando && <div role="status" className="notice">
      El encuentro ya no figura en esta fecha. Revisa la agenda actualizada.
      <button className="text-btn" onClick={cerrar}>Volver a la agenda</button>
    </div>}
    {!soloVivo && <Planes abrir={abrir} explorar={explorar} />}
  </div>;
}
