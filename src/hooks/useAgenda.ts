import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { publico, ErrorApi } from "@/lib/api";
import { combinar, enJuego, fechaLima, type Agenda } from "@/lib/agenda";
import { ahoraConfiable, desfaseNavegadorS, type RespuestaVivo } from "@/lib/enVivo";
import type { Filtros } from "@/lib/retorno";

function useVisible() {
  const [visible, setVisible] = useState(!document.hidden);
  useEffect(() => {
    const cambio = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", cambio);
    return () => document.removeEventListener("visibilitychange", cambio);
  }, []);
  return visible;
}

export function useReloj() {
  const visible = useVisible();
  const [ms, setMs] = useState(Date.now);
  const reloj = useQuery({
    queryKey: ["reloj"], enabled: visible,
    queryFn: async ({ signal }) => {
      const datos = await publico<{ ahora_utc_unix: number }>("/api/reloj", signal);
      if (!Number.isFinite(datos.ahora_utc_unix) || datos.ahora_utc_unix <= 0 || datos.ahora_utc_unix >= 253402300800) {
        throw new ErrorApi("No se pudo sincronizar la hora.", "respuesta");
      }
      return datos;
    },
    staleTime: 60000, refetchInterval: 60000,
  });
  const desfase = reloj.data ? desfaseNavegadorS(reloj.data.ahora_utc_unix, reloj.dataUpdatedAt) : 0;
  const ahora = ahoraConfiable(desfase, Math.max(ms, reloj.dataUpdatedAt));
  useEffect(() => {
    if (!visible) return;
    // Sincroniza el minuto (incluida la medianoche) sin repintar la cartelera cada segundo.
    const demora = Math.max(50, (60 - (ahora % 60)) * 1000 + 25);
    const id = window.setTimeout(() => setMs(Date.now()), demora);
    return () => window.clearTimeout(id);
  }, [visible, ahora]);
  useEffect(() => {
    if (visible) setMs(Date.now());
  }, [visible]);
  return { ahora, visible: visible && !reloj.isPending, error: reloj.error, reintentar: reloj.refetch };
}

function useDia(fecha: string, enabled: boolean) {
  return useQuery({
    queryKey: ["agenda", fecha], enabled,
    queryFn: ({ signal }) => publico<Agenda>("/api/agenda?fecha=" + fecha, signal),
    staleTime: q => (q.state.data?.intervalo_s || 60) * 1000,
    refetchInterval: q => (q.state.data?.intervalo_s || 60) * 1000,
  });
}

export function useAgenda(dia: Filtros["dia"], fechaRetorno?: string) {
  const reloj = useReloj();
  const { ahora, visible } = reloj;
  const hoy = fechaLima(ahora);
  const ayer = fechaLima(ahora - 86400);
  const manana = fechaLima(ahora + 86400);
  const fecha = dia === "manana" ? manana : hoy;
  const resultados = dia === "resultados";
  const cruzoDia = fechaRetorno && fechaRetorno !== fecha;
  const mostrarActual = dia !== "vivo" || fechaRetorno === hoy;
  const actual = useDia(fecha, visible && mostrarActual);
  const anterior = useDia(ayer, visible && (resultados || fechaRetorno === ayer));
  const retorno = useDia(fechaRetorno || "", visible && !!cruzoDia && [hoy, manana].includes(fechaRetorno));
  const mostrarVivo = dia !== "manana" || !!cruzoDia;
  const vivo = useQuery({
    queryKey: ["vivo"], enabled: visible && mostrarVivo,
    queryFn: ({ signal }) => publico<RespuestaVivo>("/api/en-vivo", signal),
    staleTime: q => (q.state.data?.fuente_vivo?.intervalo_s || 60) * 1000,
    refetchInterval: q => (q.state.data?.fuente_vivo?.intervalo_s || 60) * 1000,
  });
  const fuentes = [
    ...(mostrarActual ? [actual] : []),
    ...(resultados || fechaRetorno === ayer ? [anterior] : []),
    ...(cruzoDia && fechaRetorno !== ayer && [hoy, manana].includes(fechaRetorno) ? [retorno] : []),
    ...(mostrarVivo ? [vivo] : []),
  ];
  const datos = fuentes.flatMap(q => q.data ? [q.data] : []);
  const senal = mostrarVivo ? vivo.data?.fuente_vivo : undefined;
  const todos = combinar(datos.flatMap(d => d.partidos ?? []), [], ahora, Math.max(300, 2 * (senal?.intervalo_s || 0) + 60));
  const idsVivo = dia === "vivo" ? new Set(vivo.data?.partidos.map(p => p.id)) : undefined;
  const partidos = todos.filter(p => {
    if (resultados) return p.estado === "finalizado" && [ayer, hoy].includes(p.dia_peru);
    if (dia === "vivo") return p.estado !== "proximo" && idsVivo.has(p.id);
    return p.dia_peru === fecha || (dia === "hoy" && p.dia_peru === ayer && enJuego(p));
  });
  if (resultados) partidos.reverse();
  const avisos = new Set<string>();
  for (const d of datos) {
    if (d.estado_consulta === "parcial") avisos.add("Cobertura parcial. Puede faltar algún partido.");
    if ("obsoleto" in d && d.obsoleto) avisos.add(d.avisos.find(a => a.includes("atrasados")) || "Datos atrasados.");
    if (d.avisos?.some(a => a.includes("antigüedad"))) avisos.add("Datos atrasados.");
  }
  if (senal?.estado === "desconectada") avisos.add("Señal en vivo interrumpida. Se muestran los últimos datos disponibles.");
  if (senal?.estado === "pendiente_configurar" && dia === "vivo") avisos.add("Cobertura parcial. Solo se muestran datos confirmados por el calendario.");
  if (reloj.error) avisos.add("Algunos horarios pueden tardar en actualizarse.");
  for (const q of fuentes) {
    if (!q.error) continue;
    if (dia === "manana" && q.error instanceof ErrorApi && q.error.tipo === "respuesta") avisos.add("El calendario de mañana aún no está disponible.");
    else avisos.add(q.error.message);
    if (q.data) avisos.add("Datos atrasados.");
  }
  return {
    ahora, todos, partidos, avisos: [...avisos], cargando: !visible || fuentes.some(q => q.isLoading),
    actualizado: datos.length ? Math.min(...datos.map(d => d.consultado_unix)) : null,
    reintentar: () => {
      if (reloj.error) void reloj.reintentar();
      fuentes.forEach(q => { if (!q.isFetching) void q.refetch(); });
    },
  };
}
