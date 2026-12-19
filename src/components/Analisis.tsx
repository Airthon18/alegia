import { porcentajesQueSuman100 } from "@/lib/porcentajes";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, Loader2 } from "lucide-react";
import { analizable, enJuego, type Partido } from "@/lib/agenda";
import { firmaVivo, horaPeru } from "@/lib/enVivo";
import { privado } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";
import { MercadosIniciales } from "./Partidos";
import type { Mercado, Seleccion } from "@/lib/retorno";

type Racha = { partidos: number; victorias: number; empates: number; derrotas: number; favor: number; contra: number };

interface PrediccionFS {
  estado: "ok" | "historial_insuficiente";
  mensaje?: string;
  detalle?: boolean | string[];
  partido: { liga?: string; id?: number; fecha_unix?: number; local: string; visitante: string; jugado: boolean };
  resultado_1x2?: { local: number; empate: number; visitante: number };
  mas_2_5?: { si: number; no: number };
  ambos_marcan?: { si: number; no: number };
  goles_esperados?: { local: number; visitante: number };
  forma?: {
    local: Racha; visitante: Racha; rendimiento_local: Racha; rendimiento_visitante: Racha;
    enfrentamientos: { fecha: string; local: string; visitante: string; goles_local: number; goles_visitante: number }[];
  };
  datos_atrasados?: boolean;
}

interface LineaConteo {
  linea: number;
  mas: number;
  menos: number;
}

interface BloqueConteo {
  esperados: { local: number; visitante: number; total: number };
  lineas: LineaConteo[];
}

interface MercadosFS {
  doble_oportunidad: { "1x": number; "12": number; x2: number };
  empate_no_apuesta: { local: number; visitante: number };
  goles_totales: { linea: number; mas: number; menos: number }[];
  goles_equipo: { local: { linea: number; mas: number }[]; visitante: { linea: number; mas: number }[] };
  porteria_cero: { local: number; visitante: number };
  marcadores: { local: number; visitante: number; p: number }[];
  primer_tiempo?: { resultado: { local: number; empate: number; visitante: number }; mas_0_5: number; mas_1_5: number; goles_esperados: { local: number; visitante: number } } | null;
  corners?: BloqueConteo | null;
  tarjetas?: BloqueConteo | null;
  tiros?: BloqueConteo | null;
  tiros_puerta?: BloqueConteo | null;
  pendientes?: { mercado: string; nombre: string; }[];
}

interface DetalleFS extends PrediccionFS {
  mercados?: MercadosFS | null;
}

interface EstadoDetalle {
  abierto: boolean;
  cargando: boolean;
  error?: string;
  data?: DetalleFS;
}

type GrupoMercado = "resultado" | "goles" | "corners" | "tarjetas" | "tiros";
const GRUPOS: { id: GrupoMercado; titulo: string }[] = [
  { id: "resultado", titulo: "Resultado" },
  { id: "goles", titulo: "Goles" },
  { id: "corners", titulo: "Córners" },
  { id: "tarjetas", titulo: "Tarjetas" },
  { id: "tiros", titulo: "Tiros" },
];

const pc = (p: number) => `${(p * 100).toFixed(1)}%`;

function FilaMercado2({ etiqueta, prob }: { etiqueta: string; prob: number }) {
  return (
    <div style={{ position: "relative", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, padding: "7px 10px", borderBottom: "0.5px solid var(--line)", overflow: "hidden" }} className="merchant-row">
      <div aria-hidden style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${Math.min(Math.max(prob, 0), 1) * 100}%`, background: "#956aff20" }} />
      <span style={{ position: "relative", fontSize: 12.5, color: "#ddd", minWidth: 0 }}>
        {etiqueta}

      </span>
      <span style={{ position: "relative", display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>

        <strong style={{ fontSize: 13, color: "#fff", minWidth: 50, textAlign: "right" }}>{pc(prob)}</strong>
      </span>
    </div>
  );
}

function Bloque({ titulo, nota, children }: { titulo: string; nota?: string; children: React.ReactNode }) {
  return (
    <section style={{ background: "var(--night)", border: "0.5px solid var(--line)", borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: "8px 10px", background: "var(--panel)", borderBottom: "0.5px solid var(--line)" }}>
        <div style={{ fontSize: 11.5, fontWeight: 700, color: "#bbb" }}>{titulo}</div>
        {nota && <div style={{ fontSize: 10, color: "var(--sub)", marginTop: 2 }}>{nota}</div>}
      </div>
      {children}
    </section>
  );
}

function GrupoConteo({ nombre, unidad, bloque }: { nombre: string; unidad: string; bloque?: BloqueConteo | null }) {
  if (!bloque) {
    return (
      <div role="note" style={{ border: "1px solid #854d0e", background: "#221a0233", color: "#fcd34d", borderRadius: 10, padding: "10px 12px", fontSize: 12.5, lineHeight: 1.5 }}>
        <strong>Pendiente: {nombre}.</strong> No hay datos suficientes para este mercado.
      </div>
    );
  }
  return (
    <>
      <Bloque titulo={`Total esperado de ${unidad}`} nota="Es una estimación del número de eventos, no una probabilidad.">
        <div style={{ padding: "10px 12px", display: "flex", flexWrap: "wrap", gap: 18, alignItems: "baseline" }}>
          <span style={{ fontSize: 22, fontWeight: 700, color: "#fff" }}>{bloque.esperados.total.toFixed(1)}</span>
          <span style={{ fontSize: 12, color: "#aaa" }}>
            Local {bloque.esperados.local.toFixed(1)} · Visitante {bloque.esperados.visitante.toFixed(1)}
          </span>
        </div>
      </Bloque>
      <Bloque titulo={`Probabilidad de superar una línea de ${unidad}`}>
        {bloque.lineas.map((l) => (
          <div key={l.linea}>
            <FilaMercado2 etiqueta={`Más de ${l.linea} ${unidad}`} prob={l.mas} />
            <FilaMercado2 etiqueta={`Menos de ${l.linea} ${unidad}`} prob={l.menos} />
          </div>
        ))}
      </Bloque>
    </>
  );
}

function PanelMercados({ est, onCerrar, inicial }: { est: EstadoDetalle; onCerrar: () => void; inicial: GrupoMercado }) {
  const [grupo, setGrupo] = useState<GrupoMercado>(inicial);
  const caja: React.CSSProperties = { padding: "12px 14px 14px", borderTop: "0.5px solid var(--line)", background: "var(--night)" };
  if (est.cargando) {
    return (
      <div role="status" style={{ ...caja, fontSize: 13, color: "var(--sub)" }}>
        Calculando todos los mercados…
      </div>
    );
  }
  if (est.error) {
    return (
      <div role="alert" style={{ ...caja, fontSize: 13, color: "#fca5a5" }}>
        {est.error}
      </div>
    );
  }
  const d = est.data;
  const m = d?.mercados;
  if (!d || !m || !d.resultado_1x2) return null;
  const sinPrimerTiempo = !m.primer_tiempo;
  const [pl, pe, pv] = porcentajesQueSuman100([d.resultado_1x2.local, d.resultado_1x2.empate, d.resultado_1x2.visitante]);
  const local = d.partido.local;
  const visita = d.partido.visitante;

  return (
    <div style={caja} aria-label={`Mercados ${local} vs ${visita}`} data-detalle-partido={`${local} vs ${visita}`}>
      <div role="group" aria-label="Grupos de mercados" style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 }}>
        {GRUPOS.map((g) => (
          <button
            key={g.id}
            type="button"
            aria-pressed={grupo === g.id}
            onClick={() => setGrupo(g.id)}
            style={{ cursor: "pointer", fontFamily: "inherit", fontSize: 12.5, fontWeight: grupo === g.id ? 700 : 500, color: grupo === g.id ? "#fff" : "var(--sub)", background: grupo === g.id ? "#2d2851" : "var(--panel)", border: `1px solid ${grupo === g.id ? "var(--action)" : "#262626"}`, borderRadius: 999, padding: "5px 14px" }}
          >
            {g.titulo}
          </button>
        ))}
        <button type="button" onClick={onCerrar} style={{ marginLeft: "auto", cursor: "pointer", fontFamily: "inherit", fontSize: 12, color: "var(--sub)", background: "none", border: "none", textDecoration: "underline" }}>
          Ocultar mercados
        </button>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {grupo === "resultado" && (
          <>
            <Bloque titulo="Resultado final (1X2)">
              <FilaMercado2 etiqueta={`Gana ${local}`} prob={pl / 100} />
              <FilaMercado2 etiqueta="Empate" prob={pe / 100} />
              <FilaMercado2 etiqueta={`Gana ${visita}`} prob={pv / 100} />
            </Bloque>
            <Bloque titulo="Doble oportunidad">
              <FilaMercado2 etiqueta={`${local} o empate (1X)`} prob={m.doble_oportunidad["1x"]} />
              <FilaMercado2 etiqueta={`${local} o ${visita} (12)`} prob={m.doble_oportunidad["12"]} />
              <FilaMercado2 etiqueta={`${visita} o empate (X2)`} prob={m.doble_oportunidad.x2} />
            </Bloque>
            <Bloque titulo="Resultado sin empate">
              <FilaMercado2 etiqueta={local} prob={m.empate_no_apuesta.local} />
              <FilaMercado2 etiqueta={visita} prob={m.empate_no_apuesta.visitante} />
            </Bloque>
          </>
        )}

        {grupo === "goles" && (
          <>
            <Bloque titulo="Total de goles del partido">
              {m.goles_totales.map(x => (
                <div key={x.linea}>
                  <FilaMercado2 etiqueta={`Más de ${x.linea} goles`} prob={x.mas} />
                  <FilaMercado2 etiqueta={`Menos de ${x.linea} goles`} prob={x.menos} />
                </div>
              ))}
            </Bloque>
            {d.ambos_marcan && <Bloque titulo="Ambos equipos marcan">
              <FilaMercado2 etiqueta="Sí" prob={d.ambos_marcan.si} />
              <FilaMercado2 etiqueta="No" prob={d.ambos_marcan.no} />
            </Bloque>}
            <Bloque titulo="Cada equipo marca" nota="Probabilidad de marcar al menos un gol.">
              {m.goles_equipo.local[0] && <FilaMercado2 etiqueta={`${local} marca`} prob={m.goles_equipo.local[0].mas} />}
              {m.goles_equipo.visitante[0] && <FilaMercado2 etiqueta={`${visita} marca`} prob={m.goles_equipo.visitante[0].mas} />}
            </Bloque>
            <Bloque titulo="Portería a cero" nota="Un equipo mantiene la portería a cero cuando el rival no marca.">
              <FilaMercado2 etiqueta={`${local} no encaja`} prob={m.porteria_cero.local} />
              <FilaMercado2 etiqueta={`${visita} no encaja`} prob={m.porteria_cero.visitante} />
            </Bloque>
            <Bloque titulo="Marcadores exactos más probables">
              {m.marcadores.slice(0, 3).map((x) => (
                <FilaMercado2 key={`${x.local}-${x.visitante}`} etiqueta={`${local} ${x.local} – ${x.visitante} ${visita}`} prob={x.p} />
              ))}
            </Bloque>
            {m.primer_tiempo ? (
              <Bloque titulo="Primer tiempo">
                <Probabilidades resultado={m.primer_tiempo.resultado} />
                <FilaMercado2 etiqueta="Más de 0.5 goles en el primer tiempo" prob={m.primer_tiempo.mas_0_5} />
                <FilaMercado2 etiqueta="Más de 1.5 goles en el primer tiempo" prob={m.primer_tiempo.mas_1_5} />
              </Bloque>
            ) : (
              sinPrimerTiempo && (
                <div role="note" style={{ fontSize: 12, color: "#fcd34d" }}>
                  <strong>Pendiente: primer tiempo.</strong> No hay datos suficientes para este mercado.
                </div>
              )
            )}
          </>
        )}

        {grupo === "corners" && <GrupoConteo nombre="córners" unidad="córners" bloque={m.corners} />}
        {grupo === "tarjetas" && <GrupoConteo nombre="tarjetas" unidad="tarjetas" bloque={m.tarjetas} />}
        {grupo === "tiros" && (
          <>
            <GrupoConteo nombre="tiros" unidad="tiros" bloque={m.tiros} />
            <GrupoConteo nombre="tiros a puerta" unidad="tiros a puerta" bloque={m.tiros_puerta} />
          </>
        )}
      </div>

    </div>
  );
}
interface PrediccionEnVivoFS {
  estado: string;
  mensaje?: string;
  calculado_con: { fase: string | null; minuto: number | null; minuto_extra: number | null; marcador: { local: number; visitante: number }; marcador_actual: { local: number; visitante: number }; dato_unix: number | null };
  detalle?: string[];
  goles_restantes_esperados: { local: number; visitante: number };
  estimado_unix: number;
  resultado_90: { local: number; empate: number; visitante: number };
  mas_2_5: { prob: number; cumplido: boolean; goles_que_faltan: number };
  ambos_marcan: { prob: number; cumplido: boolean };
  marcadores_finales: { local: number; visitante: number; p: number }[];
  tiempo_extra: { prorroga: { local: number; visitante: number } | null; penales: { local: number; visitante: number } | null };

  pronostico_previo: PrediccionFS;
  senal_atrasada?: boolean;
  partido: { local: string; visitante: string };
}


type Resultado = PrediccionFS["resultado_1x2"];
const formato = (n: number) => n.toLocaleString("es-PE", { maximumFractionDigits: 1 }) + " %";

export function Probabilidades({ resultado, mercado }: { resultado: Resultado; mercado?: Mercado }) {
  const valores = porcentajesQueSuman100([resultado.local, resultado.empate, resultado.visitante]);
  return <div className="probabilities">
    <div className="prob-numbers">
      {["Local", "Empate", "Visitante"].map((nombre, i) =>
        <div key={nombre} className={mercado === nombre.toLowerCase() ? "chosen" : ""}>
          <span><i />{nombre}</span><strong>{formato(valores[i])}</strong>
        </div>)}
    </div>
    <div aria-hidden className="prob-track">{valores.map((v, i) => <i key={i} style={{ width: v + "%" }} />)}</div>
  </div>;
}

function ContextoEquipos({ data }: { data: PrediccionFS }) {
  const f = data.forma;
  if (!f) return null;
  const { local, visitante } = data.partido;
  const filas: [string, Racha][] = [[local, f.local], [visitante, f.visitante],
    [local + " en casa", f.rendimiento_local], [visitante + " fuera", f.rendimiento_visitante]];
  return <details className="method" open>
    <summary>Forma reciente y enfrentamientos<ChevronDown /></summary>
    <p>Hasta cinco partidos anteriores de la misma competición en cada grupo.</p>
    {f.local.partidos > 0 && f.visitante.partidos > 0 && <div className="form-comparison" aria-label="Comparación de forma reciente">
      {([[local, f.local], [visitante, f.visitante]] as [string, Racha][]).map(([nombre, racha]) => (
        <div key={nombre}>
          <span>{nombre}</span>
          <div className="form-track" aria-hidden>
            <i style={{ flexGrow: racha.victorias }} />
            <i style={{ flexGrow: racha.empates }} />
            <i style={{ flexGrow: racha.derrotas }} />
          </div>
          <small>{racha.victorias} G · {racha.empates} E · {racha.derrotas} P</small>
        </div>
      ))}
    </div>}
    <dl>{filas.map(([nombre, resumen]) => <div key={nombre}>
      <dt>{nombre}</dt><dd>{resumen.partidos
        ? `${resumen.victorias} ganados · ${resumen.empates} empatados · ${resumen.derrotas} perdidos · ${resumen.favor} a favor · ${resumen.contra} en contra`
        : "Sin partidos disponibles"}</dd>
    </div>)}</dl>
    <h4>Enfrentamientos directos</h4>
    {f.enfrentamientos.length ? <ul>{f.enfrentamientos.map(p =>
      <li key={p.fecha + p.local}>{p.fecha} · {p.local} {p.goles_local}–{p.goles_visitante} {p.visitante}</li>)}</ul>
      : <p>Sin enfrentamientos registrados en la muestra.</p>}
  </details>;
}

function Resumen({ data, vivo, mercado }: { data: PrediccionFS; vivo?: PrediccionEnVivoFS; mercado: Mercado }) {
  const g = vivo?.goles_restantes_esperados ?? data.goles_esperados;
  const goles = vivo?.mas_2_5.prob ?? data.mas_2_5?.si;
  const ambos = vivo?.ambos_marcan.prob ?? data.ambos_marcan?.si;
  const r = vivo?.resultado_90 ?? data.resultado_1x2;
  const orden = r ? [
    { etiqueta: data.partido.local, prob: r.local },
    { etiqueta: "El empate", prob: r.empate },
    { etiqueta: data.partido.visitante, prob: r.visitante },
  ].sort((a, b) => b.prob - a.prob) : [];
  const lectura = orden.length ? (orden[0].prob - orden[1].prob < 0.05
    ? "El partido se perfila parejo. Los dos resultados más probables están muy cerca."
    : `${orden[0].etiqueta} parte con la mayor probabilidad, ${pc(orden[0].prob)}.`) : null;
  return <div className="analysis-result">
    <h3>{vivo ? "Estimación en vivo · 90 minutos" : "Probabilidad de resultado"}</h3>
    {r && <Probabilidades resultado={r} mercado={mercado} />}
    {lectura && <p className="match-reading">{lectura}</p>}
    <div className="metrics">
      {g && <div><span>{vivo ? "Goles restantes esperados" : "Goles esperados"}</span><b>{g.local.toFixed(2)} – {g.visitante.toFixed(2)}</b></div>}
      {goles != null && <div className={mercado === "goles" ? "chosen" : ""}><span>Más de 2,5 goles</span><b>{vivo?.mas_2_5.cumplido ? "Cumplido" : formato(goles * 100)}</b></div>}
      {ambos != null && <div className={mercado === "ambos" ? "chosen" : ""}><span>Ambos marcan</span><b>{vivo?.ambos_marcan.cumplido ? "Cumplido" : formato(ambos * 100)}</b></div>}
    </div>
    {vivo && <>
      <p className="muted">{vivo.senal_atrasada ? "El marcador puede estar atrasado" : "Última estimación"} · {horaPeru(vivo.estimado_unix)}</p>
      <p className="muted">Marcadores probables a los 90 min · {vivo.marcadores_finales.map(m => m.local + "–" + m.visitante + " (" + pc(m.p) + ")").join(" · ")}</p>
      <div className="previous">
        <h4>Pronóstico previo</h4>
        {data.resultado_1x2 && <Probabilidades resultado={data.resultado_1x2} />}
      </div>
    </>}
    {data.datos_atrasados && <p className="warning">El análisis usa resultados anteriores. Puede faltar información reciente.</p>}
  </div>;
}

interface Props {
  p: Partido;
  seleccion: Seleccion;
  cambiar: (s: Seleccion) => void;
  cerrar: () => void;
}

export function Analisis({ p, seleccion, cambiar, cerrar }: Props) {
  const { user } = useAuth();
  const [aceptado, setAceptado] = useState("");
  const [detalle, setDetalle] = useState(false);
  const previo = seleccion.mercado === "previo";
  const vivo = enJuego(p);
  const modo = previo ? "previo" : vivo ? "vivo" : "previa";
  const listo = !!user && (previo ? !!p.pronostico_previo : analizable(p));
  const confirmado = listo && aceptado === modo;
  const base = "/api/competiciones/" + p.competicion_id + "/partidos/" + p.id + "/pronostico";
  const ruta = "/api/partidos/" + p.id;
  const clave = ["privado", user?.id, p.competicion_id, p.id, modo];
  const resumen = useQuery({
    queryKey: [...clave, vivo && !previo ? firmaVivo(p) : null],
    queryFn: async ({ signal }) => {
      if (previo) {
        const guardado = await privado<{ resumen?: PrediccionFS; detalle?: DetalleFS }>(ruta + "/pronostico-previo", { signal });
        return guardado.resumen || guardado.detalle || null;
      }
      if (vivo) return privado<PrediccionEnVivoFS>(ruta + "/prediccion-en-vivo", { signal });
      return privado<PrediccionFS>(base, { signal });
    },
    enabled: confirmado, gcTime: 0, staleTime: Infinity,
  });
  const extra = useQuery({
    queryKey: [...clave, "detalle"],
    queryFn: ({ signal }) => privado<DetalleFS>(base + "?detalle=true", { signal, timeoutMs: 150000 }),
    enabled: confirmado && detalle && !vivo && !previo, gcTime: 0, staleTime: Infinity,
  });
  const r = resumen.data;
  const estimacion = r && "resultado_90" in r ? r : undefined;
  const datos = r && "resultado_1x2" in r ? r : estimacion?.pronostico_previo;
  return <>
    {!listo && <p className="notice">{p.estado === "finalizado" ? "El partido terminó." : p.nota || "Todavía no hay datos confirmados suficientes para analizar este encuentro."}</p>}
    {listo && !confirmado && <>
      {!previo && <MercadosIniciales mercado={seleccion.mercado} elegir={mercado => cambiar({ ...seleccion, mercado })} />}
      <button className="btn primary" onClick={() => setAceptado(modo)}>
        {previo ? "Abrir pronóstico previo" : "Analizar partido"}<ArrowRight />
      </button>
    </>}
    {confirmado && <>
      {resumen.isLoading && <div role="status" className="notice"><Loader2 className="animate-spin" />Analizando el encuentro…</div>}
      {resumen.error && <div className="notice" role="alert">{resumen.error.message}
        <button className="text-btn" onClick={() => resumen.refetch()}>Reintentar</button></div>}
      {r && r.estado !== "ok" && "forma" in r && <ContextoEquipos data={r} />}
      {r && r.estado !== "ok" && <section className="warning" role="status">
        <strong>{r.mensaje}</strong>
        {Array.isArray(r.detalle) && r.detalle.map(t => <p key={t}>{t}</p>)}
      </section>}
      {r?.estado === "ok" && datos && <>
        {previo && <h3>Pronóstico guardado antes del inicio</h3>}
        <Resumen data={datos} vivo={estimacion} mercado={seleccion.mercado} />
        <ContextoEquipos data={datos} />
        {!previo && !vivo && (detalle ?
          <PanelMercados est={{ abierto: true, cargando: extra.isLoading, error: extra.error?.message, data: extra.data }}
            onCerrar={() => setDetalle(false)} inicial={["goles", "ambos"].includes(seleccion.mercado) ? "goles" : "resultado"} />
          : <button className="btn secondary" onClick={() => setDetalle(true)}>Ver más mercados<ChevronDown /></button>)}
        {detalle && extra.error && <button className="text-btn" onClick={() => extra.refetch()}>Reintentar</button>}
      </>}
    </>}
    {p.pronostico_previo && !previo && <button className="text-btn" onClick={() => cambiar({ ...seleccion, mercado: "previo" })}>Ver pronóstico previo</button>}
    {previo && vivo && analizable(p) && <button className="text-btn" onClick={() => cambiar({ ...seleccion, mercado: "resultado" })}>Ir al análisis en vivo</button>}
    <p className="disclaimer">Las predicciones son estimaciones y no garantizan resultados</p>
    <button className="btn quiet" onClick={cerrar}>Elegir otro encuentro</button>
  </>;
}
