import { useState, type ReactNode } from "react";
import { ArrowRight, ChevronRight, CircleDot, Globe2, Radio, ScanLine, Search, Sparkles, X } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { accionPartido, analizable, claveLiga, enJuego, nombrePais, type Partido } from "@/lib/agenda";
import { diaPeru, horaPeru, textoFase, textoMarcador, textoMinuto } from "@/lib/enVivo";
import type { Mercado } from "@/lib/retorno";

const tonos = ["#3061c6", "#b33051", "#0f836d", "#da6029", "#6452c7", "#1369a7", "#8c397a", "#327441"];
export function Escudo({ nombre, imagen }: { nombre: string; imagen?: string }) {
  const [rota, setRota] = useState("");
  if (imagen && /^https:\/\//.test(imagen) && imagen !== rota) {
    return <img className="escudo" alt="" loading="lazy" referrerPolicy="no-referrer" src={imagen} onError={() => setRota(imagen)} />;
  }
  const partes = nombre.toUpperCase().split(/\s+/).filter(p => !["FC", "CF", "DE", "CD", "AC"].includes(p));
  const iniciales = partes.length > 1 ? partes[0][0] + partes[1][0] : (partes[0] || nombre).slice(0, 2);
  const tono = [...nombre].reduce((n, c) => n + c.charCodeAt(0), 0) % tonos.length;
  return <span className="escudo monograma" style={{ backgroundColor: tonos[tono] }} aria-hidden>{iniciales}</span>;
}

export function Bandera({ pais }: { pais: string }) {
  const codigo = pais?.toLowerCase();
  if (!["spain", "peru", "perú", "italy", "france", "germany", "england", "argentina", "brazil", "colombia", "usa", "portugal", "netherlands", "mexico", "chile"].includes(codigo)) {
    return <Globe2 className="globo" aria-hidden />;
  }
  return <span className={"bandera " + codigo} aria-hidden />;
}

export function Buscador({ valor, cambiar, titulo = "Buscar equipo o liga" }: { valor: string; cambiar: (s: string) => void; titulo?: string }) {
  return <div className="field search">
    <Search aria-hidden />
    <input type="search" maxLength={160} value={valor} placeholder={titulo} aria-label={titulo} onChange={e => cambiar(e.target.value)} />
    {valor && <button aria-label="Limpiar búsqueda" onClick={() => cambiar("")}><X /></button>}
  </div>;
}

export function Estado({ p }: { p: Partido }) {
  if (enJuego(p)) return <span className="live"><i/>{p.estado !== "en_juego" ? textoMinuto(p) : p.minuto != null ? "En vivo · " + textoMinuto(p) : "En vivo"}</span>;
  return <span>{p.estado === "por_confirmar" ? "Por confirmar" : p.estado === "proximo" ? "Programado" : p.etiqueta}</span>;
}

function marcador(p: Partido) {
  return !p.marcador || p.marcador.estado === "no_disponible" || p.marcador.local == null || p.marcador.visitante == null
    ? "—" : textoMarcador(p.marcador).principal;
}

export function CabeceraPartido({ p }: { p: Partido }) {
  return <div className="match-head">
    <div className="league-label"><Bandera pais={p.liga?.pais} />{p.liga ? nombrePais(p.liga.pais) + " · " + p.liga.nombre : "Otras competiciones"}</div>
    <div className="duelo">
      <div><Escudo nombre={p.local} imagen={p.escudo_local} /><strong>{p.local}</strong></div>
      <div className="score">
        <span>{diaPeru(p.inicio_unix)}</span>
        <b>{p.estado === "proximo" ? horaPeru(p.inicio_unix) : marcador(p)}</b>
        <Estado p={p} />
      </div>
      <div><Escudo nombre={p.visitante} imagen={p.escudo_visitante} /><strong>{p.visitante}</strong></div>
    </div>
    {p.estado !== "proximo" && <div className="match-meta">
      {textoFase(p) && <span>{textoFase(p)} · </span>}Inicio {horaPeru(p.inicio_unix)} · Actualizado {horaPeru(p.consultado_unix)}
      {p.penales && <p>Penales {p.penales.local} – {p.penales.visitante}</p>}
      {p.prorroga && <p>Prórroga {p.prorroga.local} – {p.prorroga.visitante}</p>}
      {p.senal_atrasada && <p className="warning">Señal atrasada</p>}
      {textoMarcador(p.marcador).nota && <p>{textoMarcador(p.marcador).nota}</p>}
    </div>}
  </div>;
}

export function MercadosIniciales({ mercado, elegir }: { mercado?: Mercado; elegir: (m: Mercado) => void }) {
  return <div className="markets-pick">
    <h3>Resultado del partido</h3>
    <div className="pick-three">
      {(["local", "empate", "visitante"] as const).map((m, i) =>
        <button key={m} aria-pressed={mercado === m} onClick={() => elegir(m)}>
          <b>{["1", "X", "2"][i]}</b>{["Local", "Empate", "Visitante"][i]}
        </button>)}
    </div>
    <div className="pick-two">
      <button aria-pressed={mercado === "goles"} onClick={() => elegir("goles")}>Más de 2,5 goles</button>
      <button aria-pressed={mercado === "ambos"} onClick={() => elegir("ambos")}>Ambos marcan</button>
    </div>
  </div>;
}

interface Props {
  partidos: Partido[];
  elegido?: number;
  seleccionar: (p: Partido) => void;
  abrir: (p: Partido, mercado?: Mercado) => void;
  porFecha?: boolean;
  reciente?: boolean;
}

export function Listado({ partidos, elegido, seleccionar, abrir, porFecha, reciente }: Props) {
  const grupos = new Map<string, Partido[]>();
  for (const p of partidos) {
    const k = porFecha ? p.dia_peru : claveLiga(p);
    if (!grupos.has(k)) grupos.set(k, []);
    grupos.get(k).push(p);
  }
  return <div className="match-list">
    {[...grupos].map(([k, lista]) => {
      const { liga } = lista[0];
      return <section key={k} className="card league">
        <header>
          <Bandera pais={liga?.pais} />
          <h3>{porFecha ? diaPeru(lista[0].inicio_unix) : liga?.nombre || "Otras competiciones"}</h3>
          <span>{porFecha ? liga?.nombre : nombrePais(liga?.pais || "")}</span>
          <small>{lista.length}</small>
        </header>
        {lista.map(p => <article className={"fixture" + (p.id === elegido ? " selected" : "")} key={p.id} data-partido-id={p.id}>
          <button className="fixture-main" aria-pressed={p.id === elegido} onClick={() => seleccionar(p)}>
            <span className="side home-side"><span>{p.local}</span><Escudo nombre={p.local} imagen={p.escudo_local} /></span>
            <span className="when">
              <strong>{p.estado === "proximo" ? horaPeru(p.inicio_unix) : marcador(p)}</strong>
              <Estado p={p} />
              {p.estado !== "proximo" && !enJuego(p) && <small>{reciente && diaPeru(p.inicio_unix) + " · "}{horaPeru(p.inicio_unix)}</small>}
              {p.senal_atrasada && <small className="warning">Señal atrasada</small>}
              {p.marcador?.desactualizado && <small>Dato anterior</small>}
              {p.marcador?.estado === "provisional" && <small>Provisional</small>}
            </span>
            <span className="side away-side"><Escudo nombre={p.visitante} imagen={p.escudo_visitante} /><span>{p.visitante}</span></span>
          </button>
          <button className={"fixture-cta" + (enJuego(p) && analizable(p) ? " now" : "")} onClick={() => abrir(p)}>
            {accionPartido(p)}<ChevronRight />
          </button>
        </article>)}
      </section>;
    })}
  </div>;
}

export function Ficha({ p, abrir }: Pick<Props, "abrir"> & { p: Partido }) {
  return <section className="card selected-match">
    <div className="card-title"><ScanLine />Partido seleccionado</div>
    <CabeceraPartido p={p} />
    {analizable(p) && <MercadosIniciales elegir={m => abrir(p, m)} />}
    <button className="btn primary" onClick={() => abrir(p)}>
      {analizable(p) ? <Sparkles /> : <CircleDot />}{accionPartido(p)}<ArrowRight />
    </button>
    {p.pronostico_previo && <button className="text-btn" onClick={() => abrir(p, "previo")}>Ver pronóstico previo</button>}
  </section>;
}

export function VentanaPartido({ p, cerrar, children }: { p: Partido; cerrar: () => void; children: ReactNode }) {
  const [origen] = useState(() => document.activeElement as HTMLElement);
  return <Dialog open onOpenChange={v => { if (!v) cerrar(); }}>
    <DialogContent className="ventana game-dialog" onCloseAutoFocus={e => {
      e.preventDefault();
      if (origen?.isConnected && origen !== document.body) origen.focus({ preventScroll: true });
      else document.querySelector<HTMLElement>('[data-partido-id="' + p.id + '"] .fixture-main')?.focus({ preventScroll: true });
    }}>
      <DialogTitle>{p.estado === "finalizado" ? "Resultado final" : enJuego(p) ? "Análisis en vivo" : "Detalle del partido"}</DialogTitle>
      <DialogDescription className="sr-only">{p.local} vs. {p.visitante}</DialogDescription>
      <CabeceraPartido p={p} />
      {children}
    </DialogContent>
  </Dialog>;
}

export function Destacado({ p, seleccionar }: { p: Partido; seleccionar: () => void }) {
  return <button className={"feature " + (enJuego(p) ? "playing" : "")} onClick={seleccionar}>
    <span>{enJuego(p) ? <Radio /> : <CircleDot />}{enJuego(p) ? "En vivo" : "A continuación"}</span>
    <strong>{p.local} <b>{enJuego(p) ? marcador(p) : horaPeru(p.inicio_unix)}</b> {p.visitante}</strong>
    <ChevronRight />
  </button>;
}
