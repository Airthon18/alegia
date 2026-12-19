import { useEffect, useState, type ComponentProps } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { privado } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";
import AccesoAdministrativo from "@/components/AccesoAdministrativo";
import SeguridadAdmin from "@/components/SeguridadAdmin";
import MasMercados from "@/components/MasMercados";
import MotorAvanzado from "@/components/MotorAvanzado";

interface Metricas {
  log_loss: number;
  brier: number;
  partidos: number;
  calibracion: Record<string, { intervalo: number; n: number; predicho: number; observado: number }[]>;
}

interface Version {
  version: string;
  seleccion: string;
  referencia: string;
  propuesto: string;
  partidos: number;
  datos_hasta: string;
  desde_prueba: string;
  metricas: Record<string, Metricas>;
}

type Accion = "entrenar" | "evaluar" | "evaluar_lstm" | "actualizar" | "entrenar_liga";
type LigaAdmin = { pais: string; nombre: string; temporada_reciente_id?: number; temporadas: { id: number; etiqueta: string }[] };

type VistaMercados = ComponentProps<typeof MasMercados>;
interface PronosticoTecnico {
  partido: { local: string; visitante: string };
  mercados?: VistaMercados["mercados"];
  cuotas?: VistaMercados["cuotas"];
  potenciales_footystats?: VistaMercados["potenciales"];
  calidad?: { mercados?: VistaMercados["calidadGoles"] };
  resultado_1x2?: { local: number; empate: number; visitante: number };
  mas_2_5?: { si: number };
  ambos_marcan?: { si: number };
}

interface MetricasLiga {
  log_loss: number;
  brier: number;
  aciertos_pct: number;
  partidos: number;
}

interface ModeloLiga {
  activo: {
    version: string; seleccion: string; partidos: number; temporadas: number[];
    desde_unix: number; hasta_unix: number; desde_prueba: number; hasta_prueba: number;
    metricas: Record<string, MetricasLiga>;
  } | null;
  progreso: { estado: string; fase?: string; porcentaje?: number; partidos?: number; nuevos?: number; minimo_nuevos?: number };
}

const estadoLiga: Record<string, string> = {
  pendiente: "Pendiente de evaluación",
  en_curso: "En curso",
  entrenada: "Entrenada",
  sin_novedades: "Se conserva la versión anterior. Aún faltan partidos nuevos.",
  datos_insuficientes: "Historial insuficiente para una validación temporal.",
  interrumpido: "Entrenamiento interrumpido",
  error: "No se pudo completar el entrenamiento",
};

interface Panel {
  operacion: { estado: string; accion?: Accion };
  ia: Record<string, boolean>;
  lstm_disponible: boolean;
  usuarios: { id: string; email: string | null; created_at: string; email_confirmed_at: string | null }[] | null;
  historial: { id: string; user_id: string; origen: string; consulta: string | null; created_at: string }[] | null;
  proveedores: Record<string, { estado: string; cuota?: Record<string, number | null>; actualizado_unix?: number }>;
  modelos: { activo: Version | null; entrenamiento: { estado: string }; evaluaciones?: Version[] };
  errores: { origen: string; categoria: string; fecha_unix: number }[];
}

const fecha = new Intl.DateTimeFormat("es-PE", { dateStyle: "short", timeStyle: "short", timeZone: "America/Lima" });
function instante(unix?: number) {
  return unix == null ? "Sin confirmar" : fecha.format(unix * 1000);
}

export default function Admin(props: { volver: () => void; salir: () => void }) {
  return <AccesoAdministrativo {...props}><PanelAdministrativo {...props} /></AccesoAdministrativo>;
}

function PanelAdministrativo({ volver, salir }: { volver: () => void; salir: () => void }) {
  const { user } = useAuth();
  const [pagina, setPagina] = useState(1);
  const [buscar, setBuscar] = useState("");
  const panel = useQuery({
    queryKey: ["privado", user?.id, "admin", pagina],
    queryFn: ({ signal }) => privado<Panel>("/api/admin?pagina=" + pagina, { signal, timeoutMs: 20000 }),
    staleTime: 30000,
    refetchInterval: query => query.state.data?.operacion?.estado === "en_curso" ? 2500 : false,
  });
  const ligas = useQuery({
    queryKey: ["privado", user?.id, "admin-ligas"],
    queryFn: ({ signal }) => privado<{ ligas: LigaAdmin[] }>("/api/admin/ligas", { signal }),
    enabled: panel.isSuccess,
    staleTime: 3600000,
  });

  const [temporada, setTemporada] = useState("");
  const [ligaElegida, setLigaElegida] = useState("");
  const [match, setMatch] = useState("");
  const [matchBuscado, setMatchBuscado] = useState("");
  const [local, setLocal] = useState("");
  const [visita, setVisita] = useState("");
  const equipos = useMutation({
    mutationFn: () => privado<Record<string, unknown>>("/api/admin/equipos", { body: { local, visitante: visita } }),
  });
  const operacion = useMutation({
    mutationFn: (accion: Accion) => privado("/api/admin/operaciones", { body: {
      accion, temporada: accion === "actualizar" ? Number(temporada)
        : accion === "entrenar_liga" ? Number(ligaElegida) : undefined,
    } }),
    onSuccess: () => void panel.refetch(),
  });
  const entrenamientoLiga = useQuery({
    queryKey: ["privado", user?.id, "modelo-liga", ligaElegida],
    queryFn: ({ signal }) => privado<ModeloLiga>(`/api/admin/modelos-liga/${ligaElegida}`, { signal }),
    enabled: panel.isSuccess && !!ligaElegida,
    staleTime: 0,
    refetchInterval: q => panel.data?.operacion?.estado === "en_curso" || q.state.data?.progreso.estado === "en_curso" ? 2500 : false,
  });
  const operacionLiga = panel.data?.operacion;
  const recargarLiga = entrenamientoLiga.refetch;
  useEffect(() => {
    if (ligaElegida && operacionLiga?.accion === "entrenar_liga" && operacionLiga.estado !== "en_curso") {
      void recargarLiga();
    }
  }, [ligaElegida, operacionLiga?.accion, operacionLiga?.estado, recargarLiga]);
  const cobertura = useQuery({
    queryKey: ["privado", user?.id, "admin-cobertura"],
    queryFn: ({ signal }) => privado<{ fuente_vivo: string; detalle?: string; ligas: unknown[] }>("/api/admin/cobertura", { signal }),
    enabled: false,
  });
  const validacion = useQuery({
    queryKey: ["privado", user?.id, "admin-validacion", temporada],
    queryFn: ({ signal }) => privado<{ validacion: Record<string, unknown> | null }>(`/api/admin/validaciones/${temporada}`, { signal }),
    enabled: panel.isSuccess && !!temporada,
    refetchInterval: panel.data?.operacion?.estado === "en_curso" ? 3000 : false,
  });
  const diagnostico = useQuery({
    queryKey: ["privado", user?.id, "admin-partido", matchBuscado],
    queryFn: ({ signal }) => privado<{ detalle?: PronosticoTecnico; resumen?: PronosticoTecnico }>(`/api/admin/pronosticos/${matchBuscado}`, { signal }),
    enabled: panel.isSuccess && !!matchBuscado,
  });
  const partidoTecnico = diagnostico.data?.detalle ?? diagnostico.data?.resumen;
  const d = panel.data;
  const ocupado = operacion.isPending || d?.operacion?.estado === "en_curso";
  const activo = d?.modelos.activo;
  const modeloLiga = entrenamientoLiga.data?.activo;
  const progresoLiga = entrenamientoLiga.data?.progreso;
  const usuarios = d?.usuarios?.filter(u => u.email?.toLowerCase().includes(buscar.trim().toLowerCase()) || u.id.includes(buscar.trim()));
  const evaluaciones = d?.modelos.evaluaciones ?? [];
  const [version, setVersion] = useState("");
  const evaluacion = evaluaciones.find(item => item.version === version) ?? activo ?? evaluaciones[0];

  return <main className="shell py-8 stack">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-bold">Administración</h1>
      <div className="flex flex-wrap gap-2">
        <button className="btn secondary" onClick={volver}>Ir a alegIA</button>
        <button className="btn secondary" disabled={panel.isFetching} onClick={() => void panel.refetch()}>Actualizar panel</button>
        <button className="btn quiet" onClick={salir}>Cerrar sesión</button>
      </div>
    </div>
    {panel.isPending && <p role="status">Cargando el panel…</p>}
    {panel.isError && <p role="alert" className="warning">{panel.error.message}</p>}
    {d && !panel.isError && <>
      <div className="grid gap-4 md:grid-cols-2">
        <section className="bg-card border rounded-xl p-4 stack">
          <h2 className="font-semibold">Estado de las APIs</h2>
          {Object.entries(d.proveedores).map(([nombre, p]) => <div key={nombre}>
            <strong>{nombre}</strong> · {p.estado.replace(/_/g, " ")}
            {p.actualizado_unix && <p>Última respuesta correcta · {instante(p.actualizado_unix)}</p>}
            {p.cuota && <ul className="text-sm">{Object.entries(p.cuota).filter(([, valor]) => valor != null).map(([k, v]) =>
              <li key={k}>{k.replace(/_/g, " ")} · {v}</li>)}</ul>}
          </div>)}
          {Object.entries(d.ia ?? {}).map(([nombre, lista]) => <p key={nombre}>{nombre} · {lista ? "Configurada" : "Sin configurar"}</p>)}
          <button className="btn secondary" disabled={cobertura.isFetching} onClick={() => void cobertura.refetch()}>Comprobar cobertura en vivo</button>
          {cobertura.error && <p role="alert">{cobertura.error.message}</p>}
          {cobertura.data && <details><summary>Cobertura · {cobertura.data.fuente_vivo.replace(/_/g, " ")}</summary>
            {cobertura.data.detalle && <p>{cobertura.data.detalle}</p>}
            <pre className="overflow-auto max-h-80 text-xs">{JSON.stringify(cobertura.data.ligas, null, 2)}</pre>
          </details>}
        </section>
        <section className="bg-card border rounded-xl p-4 stack">
          <h2 className="font-semibold">Entrenamiento de LaLiga</h2>
          <p>Estado · {d.modelos.entrenamiento.estado.replace(/_/g, " ")}</p>
          <div className="flex flex-wrap gap-2">
            <button className="btn primary" disabled={ocupado} onClick={() => operacion.mutate("entrenar")}>Entrenar LaLiga</button>
            <button className="btn secondary" disabled={ocupado} onClick={() => operacion.mutate("evaluar")}>Evaluar modelos</button>
            <button className="btn secondary" disabled={ocupado || !d.lstm_disponible} onClick={() => operacion.mutate("evaluar_lstm")}>Evaluar LSTM</button>
          </div>
          {!d.lstm_disponible && <p className="muted">TensorFlow no está instalado en el entorno del servidor.</p>}
          {d.operacion?.accion && <p role="status">Operación {d.operacion.accion.replace(/_/g, " ")} · {d.operacion.estado.replace(/_/g, " ")}</p>}
          {operacion.error && <p role="alert" className="warning">{operacion.error.message}</p>}
          {activo ? <p>{activo.partidos} partidos · Datos hasta {activo.datos_hasta} · Modelo {activo.seleccion}</p>
            : <p>Sin modelo entrenado disponible.</p>}
          {evaluacion && <>
            {evaluaciones.length > 1 && <label>Evaluación <select className="control" value={evaluacion.version} onChange={e => setVersion(e.target.value)}>
              {evaluaciones.map(item => <option key={item.version} value={item.version}>{item.datos_hasta} · {item.version.slice(0, 8)}</option>)}
            </select></label>}
            <details>
              <summary>Rendimiento histórico desde {evaluacion.desde_prueba}</summary>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead><tr><th>Modelo</th><th>Log Loss</th><th>Brier</th><th>Partidos</th></tr></thead>
                  <tbody>{Object.entries(evaluacion.metricas).map(([modelo, r]) =>
                    <tr key={modelo}><td>{modelo}</td><td>{r.log_loss.toFixed(4)}</td><td>{r.brier.toFixed(4)}</td><td>{r.partidos}</td></tr>)}</tbody>
                </table>
              </div>
            </details>
            <details>
              <summary>Calibración del método {evaluacion.seleccion}</summary>
              {Object.entries(evaluacion.metricas[evaluacion.seleccion]?.calibracion ?? {}).map(([clase, filas]) =>
                <div key={clase} className="overflow-x-auto mt-3">
                  <table className="w-full text-left text-sm">
                    <caption className="text-left font-semibold">{clase}</caption>
                    <thead><tr><th>Intervalo</th><th>Predicho</th><th>Observado</th><th>Partidos</th></tr></thead>
                    <tbody>{filas.map(f => <tr key={f.intervalo}><td>{f.intervalo * 10}–{(f.intervalo + 1) * 10}%</td>
                      <td>{(f.predicho * 100).toFixed(1)}%</td><td>{(f.observado * 100).toFixed(1)}%</td><td>{f.n}</td></tr>)}</tbody>
                  </table>
                </div>)}
            </details>
          </>}
          <details>
            <summary>Diagnóstico por equipos</summary>
            <form className="flex flex-wrap gap-2 items-end" onSubmit={e => { e.preventDefault(); equipos.mutate(); }}>
              <label>Local <input className="control" value={local} onChange={e => setLocal(e.target.value)} required maxLength={60} /></label>
              <label>Visitante <input className="control" value={visita} onChange={e => setVisita(e.target.value)} required maxLength={60} /></label>
              <button className="btn secondary" disabled={equipos.isPending}>Ver evaluación técnica</button>
            </form>
            {equipos.error && <p role="alert">{equipos.error.message}</p>}
            {equipos.data && <pre className="overflow-auto max-h-80 text-xs">{JSON.stringify(equipos.data, null, 2)}</pre>}
          </details>
        </section>
      </div>
      <section className="bg-card border rounded-xl p-4 stack">
        <h2 className="font-semibold">Usuarios registrados</h2>
        <label>Buscar en esta página <input className="control w-full sm:w-auto" value={buscar} onChange={e => setBuscar(e.target.value)} /></label>
        {usuarios === undefined ? <p>No se pudo consultar el registro de usuarios.</p> : usuarios.length === 0 ? <p>Sin coincidencias.</p>
          : <ul className="divide-y">{usuarios.map(u => <li key={u.id} className="py-2 break-words">
            {u.email ?? u.id} · {fecha.format(new Date(u.created_at))} · {u.email_confirmed_at ? "Correo verificado" : "Pendiente de verificación"}
          </li>)}</ul>}
      </section>
      <section className="bg-card border rounded-xl p-4 stack">
        <h2 className="font-semibold">Historial de consultas</h2>
        {d.historial === null ? <p>No se pudo leer el historial.</p> : d.historial.length === 0 ? <p>Sin consultas en esta página.</p>
          : <ul className="divide-y">{d.historial.map(r => <li key={r.id} className="py-2 break-words">
            <p>{r.consulta || "Consulta registrada"}</p>
            <small>{fecha.format(new Date(r.created_at))} · {r.origen} · {r.user_id}</small>
          </li>)}</ul>}
      </section>
      <nav aria-label="Páginas de usuarios e historial" className="flex flex-wrap items-center gap-3">
        <button className="btn secondary" disabled={pagina === 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
        <span>Página {pagina}</span>
        <button className="btn secondary" disabled={pagina >= 1000 || Math.max(d.usuarios?.length ?? 0, d.historial?.length ?? 0) < 25}
          onClick={() => setPagina(pagina + 1)}>Siguiente</button>
      </nav>
      <SeguridadAdmin />
      <MotorAvanzado ligas={ligas.data?.ligas ?? []} ocupado={ocupado} alCambiar={() => void panel.refetch()} />
      <section className="bg-card border rounded-xl p-4 stack">
        <h2 className="font-semibold">Modelos por competición</h2>
        <div className="flex flex-wrap items-end gap-3">
          <label>Competición <select className="control" value={ligaElegida} onChange={e => setLigaElegida(e.target.value)}>
            <option value="">Selecciona una competición</option>
            {ligas.data?.ligas.map(l => {
              const id = l.temporada_reciente_id ?? l.temporadas[l.temporadas.length - 1]?.id;
              return id ? <option key={id} value={id}>{l.pais} · {l.nombre}</option> : null;
            })}
          </select></label>
          <button className="btn primary" disabled={!ligaElegida || ocupado || progresoLiga?.estado === "en_curso"}
            onClick={() => operacion.mutate("entrenar_liga")}>Entrenar competición</button>
        </div>
        {entrenamientoLiga.error && <p role="alert">{entrenamientoLiga.error.message}</p>}
        {progresoLiga && <div role="status">
          <p>{estadoLiga[progresoLiga.estado] ?? progresoLiga.estado}{progresoLiga.fase ? ` · ${progresoLiga.fase.replace(/_/g, " ")}` : ""}</p>
          {progresoLiga.estado === "en_curso" && <progress aria-label="Progreso de entrenamiento" max={100} value={progresoLiga.porcentaje} />}
          {progresoLiga.partidos != null && <p>{progresoLiga.partidos} partidos disponibles</p>}
          {progresoLiga.nuevos != null && progresoLiga.minimo_nuevos != null && <p>{progresoLiga.nuevos} nuevos de {progresoLiga.minimo_nuevos} requeridos</p>}
        </div>}
        {modeloLiga && <>
          <p><strong>{modeloLiga.seleccion}</strong> · Versión {modeloLiga.version.slice(0, 8)} · {modeloLiga.partidos} partidos en {modeloLiga.temporadas.length} temporadas</p>
          <p>Prueba temporal · {instante(modeloLiga.desde_prueba)} a {instante(modeloLiga.hasta_prueba)}</p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead><tr><th>Modelo</th><th>Log Loss</th><th>Brier</th><th>Aciertos</th><th>Partidos</th></tr></thead>
              <tbody>{Object.entries(modeloLiga.metricas).map(([nombre, m]) => <tr key={nombre}>
                <td>{nombre}{nombre === modeloLiga.seleccion && " · Activo"}</td><td>{m.log_loss.toFixed(4)}</td>
                <td>{m.brier.toFixed(4)}</td><td>{m.aciertos_pct.toFixed(1)} %</td><td>{m.partidos}</td>
              </tr>)}</tbody>
            </table>
          </div>
        </>}
      </section>
      <section className="bg-card border rounded-xl p-4 stack">
        <h2 className="font-semibold">Datos deportivos y validaciones</h2>
        <label>Temporada <select className="control w-full" value={temporada} onChange={e => setTemporada(e.target.value)}>
          <option value="">Selecciona una temporada</option>
          {ligas.data?.ligas.map(liga => <optgroup key={liga.pais + liga.nombre} label={liga.pais + " · " + liga.nombre}>
            {[...liga.temporadas].reverse().map(t => <option key={t.id} value={t.id}>{t.etiqueta}</option>)}
          </optgroup>)}
        </select></label>
        {ligas.error && <p role="alert">{ligas.error.message}</p>}
        <button className="btn secondary" disabled={ocupado || !temporada} onClick={() => operacion.mutate("actualizar")}>Actualizar y validar historial</button>
        {validacion.data?.validacion && <details><summary>Validación de la competición</summary>
          <pre className="overflow-auto max-h-80 text-xs">{JSON.stringify(validacion.data.validacion, null, 2)}</pre>
        </details>}
        {validacion.data?.validacion === null && <p>No hay una validación guardada para esta temporada.</p>}
        <form className="flex flex-wrap gap-2 items-end" onSubmit={e => { e.preventDefault(); setMatchBuscado(match); }}>
          <label>ID de partido <input className="control" type="number" min="1" step="1" required value={match} onChange={e => setMatch(e.target.value)} /></label>
          <button className="btn secondary">Abrir pronóstico técnico guardado</button>
        </form>
        {diagnostico.error && <p role="alert">{diagnostico.error.message}</p>}
        {partidoTecnico?.mercados && partidoTecnico.resultado_1x2 && partidoTecnico.mas_2_5 && partidoTecnico.ambos_marcan &&
          <MasMercados local={partidoTecnico.partido.local} visitante={partidoTecnico.partido.visitante}
            mercados={partidoTecnico.mercados} cuotas={partidoTecnico.cuotas}
            potenciales={partidoTecnico.potenciales_footystats} calidadGoles={partidoTecnico.calidad?.mercados}
            modelo={{ ...partidoTecnico.resultado_1x2, mas25: partidoTecnico.mas_2_5.si, btts: partidoTecnico.ambos_marcan.si }} />}
        {diagnostico.data && <details open><summary>Pronóstico técnico y mercados</summary>
          <pre className="overflow-auto max-h-96 text-xs">{JSON.stringify(diagnostico.data, null, 2)}</pre>
        </details>}
      </section>
      <details className="bg-card border rounded-xl p-4">
        <summary>Errores recientes ({d.errores.length})</summary>
        {d.errores.length ? <ul>{d.errores.map((r, i) => <li key={i}>{instante(r.fecha_unix)} · {r.origen} · {r.categoria}</li>)}</ul>
          : <p>Sin errores registrados en este proceso.</p>}
      </details>
    </>}
  </main>;
}
