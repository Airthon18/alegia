import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";
import { privado } from "@/lib/api";

interface Medida {
  log_loss: number; brier: number; aciertos_pct: number; ece?: number;
  calibracion?: { intervalo: number; n: number; predicho: number; observado: number }[];
}
interface Evaluacion {
  candidato: string; calibracion: string; motivo: string; prueba_n: number;
  metricas: Record<string, Medida>;
  mercados: Record<string,{estado: string; muestra: number; cobertura: number; metricas: Record<string, Medida>}>;
}
interface Liga {
  pais: string; nombre: string; temporada_reciente_id?: number;
  temporadas: { id: number }[];
}
interface Estado {
  activo: { version: string } | null;
  avanzado: Evaluacion | null;
  progreso: { estado: string; fase?: string; porcentaje?: number };
  versiones: { version: string; seleccion: string; generado: string; promovible?: boolean }[];
  ultimo_intento?: {motivo?: string};
  mercados_disponibles?: string[];
  diagnostico?: {estado: string; recomendaciones: boolean};
  mercados_activos?: {mercado: string; version: string; partidos: number}[];
  mercados_especializados?: Record<string,{estado: string; ventana?: number; version: string}>;
  seguimiento_sombra?: {n: number; aceptada: boolean; activo?: Medida; candidato?: Medida};
}
interface Serie { n: number; aciertos: number; log_loss: number; brier: number }
interface ConfiguracionCiclo { intervalo: number; presupuesto: number; presupuesto_diario: number }
interface Real {
  registradas: number; evaluadas: number; partidos_hoy?: number; acertadas?: number;
  inventario?: { activas: number; pendientes: number; evaluadas: number; sombra: number; mercados_activos: number; deficientes: string[] };
  ciclo?: {
    configuracion: ConfiguracionCiclo;
    estado: { activo: boolean; proxima?: number; ultima_correcta?: number; lecturas_acumuladas?: number; error?: string;
              ultimo?: { incidencia?: string; lecturas: number; analizadas: number } };
  };
  ligas: (Serie & { clave: string })[];
  mercados: Real["ligas"];
  evolucion: Record<string,Record<string,Serie>>;
  alertas: { liga: string; previo: number; reciente: number }[];
  cuotas: Record<string,number | null> | null;
  ultimas?: unknown[];
}

function fechaLima(segundos?: number) {
  return segundos ? new Date(segundos*1000).toLocaleString("es-PE",{timeZone:"America/Lima"}) : "Sin registro";
}

export default function MotorAvanzado({ ligas, ocupado, alCambiar }: {
  ligas: Liga[]; ocupado: boolean; alCambiar: () => void;
}) {
  const { user } = useAuth();
  const [liga, setLiga] = useState("");
  const [mercado, setMercado] = useState("");
  const [version, setVersion] = useState("");
  const [periodo, setPeriodo] = useState("semanal");
  const estado = useQuery({
    queryKey: ["privado",user?.id,"motor-avanzado",liga], enabled: !!liga,
    queryFn: ({signal}) => privado<Estado>("/api/admin/modelos-liga/"+liga,{signal}),
    refetchInterval: liga && ocupado ? 2000 : false,
  });
  const real = useQuery({
    queryKey: ["privado",user?.id,"seguimiento-real"],
    queryFn: ({signal}) => privado<Real>("/api/admin/seguimiento",{signal}), staleTime: 15000, refetchInterval: 15000,
  });
  const controles = useMutation({
    mutationFn: (op: "iniciar" | "detener" | ConfiguracionCiclo) =>
      typeof op === "string"
        ? privado("/api/admin/ciclo/"+op,{body:{}})
        : privado("/api/admin/ciclo/configuracion",{body:op}),
    onSuccess: () => void real.refetch(),
  });
  const accion = useMutation({
    mutationFn: (tipo: "evaluar_avanzado" | "mercado" | "ciclo_predictivo" | "pausar" | "restaurar") =>
      tipo === "evaluar_avanzado" || tipo === "mercado" || tipo === "ciclo_predictivo"
        ? privado("/api/admin/operaciones",{body:{accion:tipo==="mercado"?"evaluar_avanzado":tipo,temporada:tipo!=="ciclo_predictivo"?Number(liga):undefined,mercado:tipo==="mercado"?mercado:undefined}})
        : privado("/api/admin/modelos-liga/"+liga+"/"+tipo,{body:tipo==="restaurar"?{version}:{}}),
    onSuccess: () => {
      alCambiar();
      if(liga) void estado.refetch();
    },
  });
  const mercadoPrivado = useQuery({
    queryKey: ["privado",user?.id,"mercado-avanzado",liga,mercado],
    queryFn: ({signal}) => privado<{evaluacion:Evaluacion | null}>(`/api/admin/modelos-liga/${liga}/mercados/${mercado}`,{signal}),
    enabled: !!liga && !!mercado, refetchInterval: ocupado ? 2000 : false,
  });
  const recargarLiga = estado.refetch;
  const recargarMercado = mercadoPrivado.refetch;
  const recargarSeguimiento = real.refetch;
  useEffect(() => {
    if (ocupado) return;
    if (liga) void recargarLiga();
    if (liga && mercado) void recargarMercado();
    void recargarSeguimiento();
  }, [ocupado, liga, mercado, recargarLiga, recargarMercado, recargarSeguimiento]);
  const informe = estado.data?.avanzado;
  const datos = real.data;
  const seguimiento = mercado && (mercadoPrivado.data?.evaluacion?.mercados[mercado] ?? informe?.mercados[mercado]);
  return <section className="bg-card border rounded-xl p-4 stack">
    <h2 className="font-semibold">Motor predictivo avanzado</h2>
    <div className="flex flex-wrap items-end gap-2">
      <label>Competición para evaluación avanzada <select className="control" value={liga} onChange={e=>{setLiga(e.target.value);setVersion("");setMercado("");}}>
        <option value="">Selecciona una competición</option>
        {ligas.map(l => { const id=l.temporada_reciente_id ?? l.temporadas[l.temporadas.length-1]?.id;
          return id ? <option key={id} value={id}>{l.pais} · {l.nombre}</option> : null; })}
      </select></label>
      <button className="btn primary" disabled={!liga || ocupado || accion.isPending} onClick={()=>accion.mutate("evaluar_avanzado")}>
        {estado.data?.progreso.estado==="pausado" ? "Reanudar evaluación" : "Evaluar candidatos avanzados"}
      </button>
      <button className="btn secondary" disabled={!liga || !ocupado || accion.isPending} onClick={()=>accion.mutate("pausar")}>Solicitar pausa</button>
    </div>
    {(accion.error || estado.error) && <p role="alert">{(accion.error ?? estado.error)?.message}</p>}
    {estado.data && <>
      <p role="status">Estado · {estado.data.progreso.estado}{estado.data.progreso.fase ? " · "+estado.data.progreso.fase : ""}</p>
      {estado.data.progreso.estado==="en_curso" && <progress aria-label="Progreso de evaluación" max={100} value={estado.data.progreso.porcentaje}/>}
      {estado.data.ultimo_intento?.motivo && <p>{estado.data.ultimo_intento.motivo}</p>}
      {estado.data.diagnostico && !estado.data.diagnostico.recomendaciones &&
        estado.data.diagnostico.estado !== "sin_modelo" &&
        <p className="warning">Recomendaciones suspendidas según el diagnóstico de calidad.</p>}
      {!!estado.data.mercados_activos?.length && <ul>{estado.data.mercados_activos.map(m=>
        <li key={m.mercado}>{m.mercado} · {m.version.slice(0,8)} · {m.partidos} partidos</li>)}</ul>}
      {!!estado.data.versiones?.length && <div className="flex flex-wrap items-end gap-2">
        <label>Versiones guardadas <select className="control" value={version} onChange={e=>setVersion(e.target.value)}>
          <option value="">Selecciona una versión</option>
          {estado.data.versiones.filter(v=>v.promovible!==false).map(v=><option key={v.version} value={v.version}>
            {v.seleccion} · {v.version.slice(0,8)}{v.version===estado.data.activo?.version ? " · Activa" : ""}
          </option>)}
        </select></label>
        <button className="btn secondary" disabled={!version || ocupado || accion.isPending} onClick={()=>accion.mutate("restaurar")}>Restaurar versión</button>
      </div>}
    </>}
    {informe && <details>
      <summary>Comparación histórica walk-forward</summary>
      <p>{informe.candidato} · {informe.calibracion} · {informe.prueba_n} partidos de prueba</p><p>{informe.motivo}</p>
      <div className="overflow-x-auto"><table className="w-full text-sm">
        <thead><tr><th>Modelo</th><th>Log Loss</th><th>Brier</th><th>Aciertos</th><th>ECE</th></tr></thead>
        <tbody>{Object.entries(informe.metricas).map(([nombre,m])=><tr key={nombre}><td>{nombre}</td><td>{m.log_loss.toFixed(4)}</td>
          <td>{m.brier.toFixed(4)}</td><td>{m.aciertos_pct.toFixed(1)} %</td><td>{m.ece?.toFixed(4)}</td></tr>)}</tbody>
      </table></div>
      <div aria-label="Comparación de calibración">
        {informe.metricas.seleccion_calibrada?.calibracion?.map(b=><div key={b.intervalo}>
          <span>{b.intervalo*10}–{(b.intervalo+1)*10} % · n={b.n} · Predicha {(100*b.predicho).toFixed(1)} % · Observada {(100*b.observado).toFixed(1)} %</span>
          <div className="flex gap-2"><meter aria-label="Predicha" max={1} value={b.predicho}/><meter aria-label="Observada" max={1} value={b.observado}/></div>
        </div>)}
      </div>
      <details><summary>Detalle por clase, temporada e intervalos</summary>
        <pre className="overflow-auto max-h-72 text-xs">{JSON.stringify(informe.metricas.seleccion_calibrada,null,2)}</pre>
      </details>
    </details>}
    {estado.data?.seguimiento_sombra && <p>
      Comparación de versiones en sombra · {estado.data.seguimiento_sombra.n} partidos resueltos · {estado.data.seguimiento_sombra.aceptada ? "Criterios cumplidos" : "Sin evidencia para promover"}
    </p>}
    {liga && !!estado.data?.mercados_disponibles?.length && <details>
      <summary>Entrenamiento y evaluación por mercado</summary>
      <label>Mercado <select className="control" value={mercado} onChange={e=>setMercado(e.target.value)}>
        <option value="">Selecciona un mercado</option>
        {estado.data.mercados_disponibles.map(k=><option key={k}>{k}</option>)}
      </select></label>
      <button className="btn secondary" disabled={!mercado || ocupado || accion.isPending} onClick={()=>accion.mutate("mercado")}>Entrenar y evaluar este mercado</button>
      {estado.data.mercados_especializados?.[mercado] && <p>
        Especialización · {estado.data.mercados_especializados[mercado].estado.replace(/_/g," ")}
      </p>}
      {seguimiento && <div>
        <p>{seguimiento.estado} · {seguimiento.muestra} partidos · Cobertura {(100*seguimiento.cobertura).toFixed(1)} %</p>
        <pre className="overflow-auto text-xs">{JSON.stringify(seguimiento.metricas,null,2)}</pre>
      </div>}
    </details>}
    {datos?.inventario && <div>
      <p>{datos.inventario.activas} competiciones activas · {datos.inventario.pendientes} pendientes · {datos.inventario.evaluadas} con evaluación avanzada</p>
      <p>{datos.inventario.sombra} candidatos 1X2 en sombra · {datos.inventario.mercados_activos} mercados especializados activos</p>
      {datos.inventario.deficientes.map(nombre=><p className="warning" key={nombre}>{nombre} · Alerta de calidad</p>)}
    </div>}
    {datos?.ciclo && <details>
      <summary>Aprendizaje continuo · {datos.ciclo.estado.activo ? "En ejecución" : "Detenido"}</summary>
      <p>Próxima ejecución · {fechaLima(datos.ciclo.estado.proxima)}</p>
      <p>Última ejecución correcta · {fechaLima(datos.ciclo.estado.ultima_correcta)}</p>
      <p>Lecturas acumuladas del proceso · {datos.ciclo.estado.lecturas_acumuladas ?? 0}</p>
      {(datos.ciclo.estado.error || datos.ciclo.estado.ultimo?.incidencia) && <p className="warning">
        Última incidencia · {datos.ciclo.estado.error ?? datos.ciclo.estado.ultimo?.incidencia}
      </p>}
      <form key={JSON.stringify(datos.ciclo.configuracion)} className="flex flex-wrap items-end gap-2" onSubmit={e=>{
        e.preventDefault();
        const campos = new FormData(e.currentTarget);
        controles.mutate({intervalo:Number(campos.get("intervalo"))*60,presupuesto:Number(campos.get("presupuesto")),
                          presupuesto_diario:Number(campos.get("presupuesto_diario"))});
      }}>
        <label>Intervalo en minutos <input className="control" name="intervalo" type="number" min={15} max={1440}
          defaultValue={datos.ciclo.configuracion.intervalo/60} required /></label>
        <label>Lecturas por ciclo <input className="control" name="presupuesto" type="number" min={0} max={30}
          defaultValue={datos.ciclo.configuracion.presupuesto} required /></label>
        <label>Lecturas por día <input className="control" name="presupuesto_diario" type="number" min={0} max={240}
          defaultValue={datos.ciclo.configuracion.presupuesto_diario} required /></label>
        <button className="btn secondary" disabled={controles.isPending}>Guardar configuración</button>
      </form>
      <button className="btn secondary" disabled={controles.isPending} onClick={()=>
        controles.mutate(datos.ciclo?.estado.activo ? "detener" : "iniciar")}>
        {datos.ciclo.estado.activo ? "Detener al terminar el ciclo" : "Iniciar ciclo periódico"}
      </button>
      {controles.error && <p role="alert">{controles.error.message}</p>}
    </details>}
    <h3 className="font-semibold">Evaluación de predicciones reales</h3>
    <div className="flex flex-wrap gap-2">
      <button className="btn secondary" disabled={ocupado || accion.isPending} onClick={()=>accion.mutate("ciclo_predictivo")}>Actualizar resultados y revisar modelos</button>
      <button className="btn secondary" disabled={real.isFetching} onClick={()=>void real.refetch()}>Recargar seguimiento</button>
    </div>
    {real.error && <p role="alert">{real.error.message}</p>}
    {datos && <>
      <p>{datos.partidos_hoy ?? 0} partidos pronosticados hoy · {datos.registradas} mercados registrados · {datos.evaluadas} evaluados · {datos.registradas-datos.evaluadas} pendientes</p>
      {datos.evaluadas > 0 ? <p>{datos.acertadas ?? 0} aciertos · {datos.evaluadas-(datos.acertadas ?? 0)} fallos</p> :
        <p>Aún faltan resultados confirmados para medir el rendimiento real.</p>}
      {(["ligas","mercados"] as const).map(grupo=><details key={grupo}>
        <summary>Rendimiento por {grupo==="ligas"?"competición":"mercado"}</summary>
        <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr><th>Grupo</th><th>Aciertos</th><th>Fallos</th><th>Log Loss</th><th>Brier</th></tr></thead>
          <tbody>{datos[grupo].map(r=><tr key={r.clave}><td>{r.clave}</td><td>{r.aciertos}</td><td>{r.n-r.aciertos}</td>
            <td>{r.log_loss.toFixed(4)}</td><td>{r.brier.toFixed(4)}</td></tr>)}</tbody></table></div>
      </details>)}
      <label>Evolución <select className="control" value={periodo} onChange={e=>setPeriodo(e.target.value)}>
        <option value="diaria">Diaria</option><option value="semanal">Semanal</option><option value="mensual">Mensual</option>
      </select></label>
      {Object.entries(datos.evolucion[periodo] ?? {}).sort(([a],[b])=>b.localeCompare(a)).slice(0,20).map(([k,r])=>
        <p key={k}>{k} · {r.aciertos} aciertos de {r.n} · Log Loss {r.log_loss.toFixed(4)} · Brier {r.brier.toFixed(4)}</p>)}
      {datos.alertas.map(a=><p key={a.liga} className="warning">Alerta · {a.liga} · Log Loss {a.previo.toFixed(3)} → {a.reciente.toFixed(3)}</p>)}
      <details><summary>Registro reciente de pronósticos y resultados</summary>
        <pre className="overflow-auto max-h-72 text-xs">{JSON.stringify(datos.ultimas ?? [],null,2)}</pre>
      </details>
      <details><summary>Cuotas verificadas y simulación sin dinero</summary>
        {datos.cuotas?.n ? <pre className="overflow-auto text-xs">{JSON.stringify(datos.cuotas,null,2)}</pre> : <p>Aún no hay resultados con cuotas capturadas antes del inicio.</p>}
      </details>
    </>}
  </section>;
}
