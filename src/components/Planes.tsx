import { useState } from "react";
import { Check, Crown, Layers3, Sparkles, Clock3 } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import { planes } from "@/config/planes";
import type { Abrir } from "@/lib/retorno";

export function Planes({ abrir, explorar }: { abrir: Abrir; explorar: () => void }) {
  const { user } = useAuth();
  return (
    <section id="planes" className="planes" aria-labelledby="planes-titulo">
      <div className="section-title">
        <h2 id="planes-titulo">Planes y consultas</h2>
        <span className="preview"><Clock3 />Vista previa · Pagos próximamente</span>
      </div>
      <div className="plans">
        {planes.map(p => {
          const Icon = { basico: Sparkles, premium: Crown, paquete: Layers3 }[p.id];
          return <article key={p.id} className={"card plan " + p.id}>
            <div className="plan-tag"><Icon />{p.etiqueta}</div>
            <h3>{p.nombre}</h3>
            <p className="price"><strong>{p.precio}</strong> {p.periodo}</p>
            <ul>
              {[p.cantidad + " " + p.beneficio, ...p.detalles].map(t => <li key={t}><Check />{t}</li>)}
            </ul>
            {p.id === "basico" ?
              <button className="btn secondary" onClick={user ? explorar : () => abrir({ destino: "inicio" })}>
                {user ? "Explorar partidos" : p.boton}
              </button> : <ResumenPlan plan={p} />}
          </article>;
        })}
      </div>
    </section>
  );
}

function ResumenPlan({ plan }: { plan: typeof planes[number] }) {
  const [abierto, setAbierto] = useState(false);
  return <Dialog open={abierto} onOpenChange={setAbierto}>
    <DialogTrigger className={"btn " + (plan.id === "premium" ? "primary" : "secondary")}>{plan.boton}</DialogTrigger>
    <DialogContent className="ventana">
      <span className="eyebrow">Vista previa · {plan.etiqueta}</span>
      <DialogTitle>{plan.nombre}</DialogTitle>
      <DialogDescription>{plan.cantidad} {plan.beneficio} · {plan.precio} {plan.periodo}</DialogDescription>
      <p>Los pagos aún no están habilitados</p>
      <button className="btn primary" onClick={() => setAbierto(false)}>Volver</button>
    </DialogContent>
  </Dialog>;
}
