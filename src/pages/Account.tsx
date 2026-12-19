import { useQuery } from "@tanstack/react-query";
import { History, UserRound } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { Planes } from "@/components/Planes";
import { privado } from "@/lib/api";
import type { Abrir } from "@/lib/retorno";

interface Consulta {
  id: string;
  created_at: string;
  consulta?: string;
  respuesta?: string;
  veredicto?: string;
  equipo_local?: string;
  equipo_visitante?: string;
}

export default function Account({ abrir, explorar, vista }: { abrir: Abrir; explorar: () => void; vista: "cuenta" | "historial" }) {
  const { user, profile } = useAuth();
  const historial = useQuery({
    queryKey: ["privado", user?.id, "historial"],
    queryFn: ({ signal }) => privado<{ predicciones: Consulta[] }>("/mis_predicciones", { signal }),
    enabled: !!user && vista === "historial", gcTime: 0,
  });
  if (!user) return null;
  return <div className="shell account">
    <h1>{vista === "cuenta" ? "Mi cuenta" : "Mi historial"}</h1>
    {vista === "cuenta" && <>
    <div className="card profile">
      <UserRound />
      <div><strong>{profile?.full_name}</strong><p>{user.email}</p></div>
    </div>
    <Planes abrir={abrir} explorar={explorar} />
    </>}
    {vista === "historial" && <section className="card history">
      <h2><History /> Consultas guardadas</h2>
      {historial.isLoading && <p role="status">Cargando historial…</p>}
      {historial.error && <p role="alert">{historial.error.message} <button className="text-btn" onClick={() => historial.refetch()}>Reintentar</button></p>}
      {historial.data?.predicciones.length === 0 && <p>Aún no tienes consultas guardadas.</p>}
      {historial.data?.predicciones.map(c => <details key={c.id}>
        <summary>{c.consulta || [c.equipo_local, c.equipo_visitante].filter(Boolean).join(" vs. ") || "Análisis"}
          <time>{new Date(c.created_at).toLocaleString("es-PE", { timeZone: "America/Lima" })}</time>
        </summary>
        <p>{c.respuesta || c.veredicto || "Consulta registrada"}</p>
      </details>)}
    </section>}
  </div>;
}
