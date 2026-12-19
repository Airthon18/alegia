import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";
import { privado } from "@/lib/api";

interface Seguridad {
  uso: { eventos: Record<string,number>; dia_utc: number };
  fuentes: Record<string,{estado: string}>;
  errores: {origen: string; categoria: string; fecha_unix: number}[];
  modelos: {verificados: number; rechazados: number};
  mfa: {nivel: string; revocacion_estricta: boolean};
}

export default function SeguridadAdmin() {
  const {user} = useAuth();
  const consulta = useQuery({
    queryKey:["privado",user?.id,"seguridad"],
    queryFn:async ({signal})=>{
      const datos = await privado<Seguridad>("/api/admin/seguridad",{signal});
      if (!datos.mfa || !datos.modelos || !datos.uso?.eventos || !datos.fuentes || !Array.isArray(datos.errores)) {
        throw new Error("El diagnóstico de seguridad no está disponible.");
      }
      return datos;
    },
    staleTime:60000,
  });
  const datos = consulta.data;
  return <section className="bg-card border rounded-xl p-4 stack">
    <h2 className="font-semibold">Seguridad</h2>
    {consulta.error && <p role="alert">{consulta.error.message}</p>}
    {datos && <>
      <p>MFA verificado · {datos.mfa.nivel.toUpperCase()} · {datos.mfa.revocacion_estricta ? "Revocación comprobada en cada acceso" : "Validación de Supabase y caducidad del token"}</p>
      <p>Artefactos verificados · {datos.modelos.verificados} · Rechazados · {datos.modelos.rechazados}</p>
      {Object.entries(datos.fuentes).map(([k,v])=><p key={k}>{k} · {v.estado}</p>)}
      {Object.keys(datos.uso.eventos).some(k=>k.startsWith("limitada:")) && <p className="warning">Se han aplicado límites de consumo hoy.</p>}
      <details><summary>Solicitudes y controles del día UTC</summary>
        {Object.entries(datos.uso.eventos).map(([k,n])=><p key={k}>{k.replace(":", " · ")} · {n}</p>)}
      </details>
      <details><summary>Incidencias recientes</summary>
        {datos.errores.map((e,i)=><p key={i}>{e.origen} · {e.categoria}</p>)}
      </details>
    </>}
  </section>;
}
