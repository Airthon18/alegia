import { useEffect, useState, type ReactNode, type FormEvent } from "react";
import { supabase } from "@/integrations/supabase/client";
import { privado } from "@/lib/api";

type Factor = { id: string; qr?: string };

export default function AccesoAdministrativo({ children, volver, salir }: {
  children: ReactNode; volver: () => void; salir: () => void;
}) {
  const [estado, setEstado] = useState<"cargando" | "autorizado" | "mfa" | "error">("cargando");
  const [factor, setFactor] = useState<Factor | null>(null);
  const [codigo, setCodigo] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [mensaje, setMensaje] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controlador = new AbortController();
    void privado<{aal2: boolean}>("/api/sesion/mfa-administrativa", { signal: controlador.signal })
      .then(async datos => {
        if (controlador.signal.aborted) return;
        if (datos.aal2) {
          setFactor(null);
          setCodigo("");
          setEstado("autorizado");
          return;
        }
        const { data, error } = await supabase.auth.mfa.listFactors();
        if (controlador.signal.aborted) return;
        if (error) throw error;
        const actual = data.totp.find(f => f.status === "verified");
        setFactor(actual ? { id: actual.id } : null);
        setEstado("mfa");
      })
      .catch(() => { if (!controlador.signal.aborted) setEstado("error"); });
    return () => controlador.abort();
  }, [revision]);

  useEffect(() => {
    const {data:{subscription}} = supabase.auth.onAuthStateChange((evento, sesion) => {
      if (evento==="SIGNED_OUT" || (evento==="TOKEN_REFRESHED" && !sesion)) setEstado("error");
    });
    return () => subscription.unsubscribe();
  }, []);

  async function inscribir() {
    setOcupado(true);
    setMensaje("");
    try {
      const { data, error } = await supabase.auth.mfa.enroll({ factorType: "totp", issuer: "alegIA" });
      if (error || !data.totp.qr_code.startsWith("data:image/svg+xml")) throw new Error();
      setFactor({ id:data.id, qr:data.totp.qr_code });
    } catch {
      setMensaje("El autenticador no pudo inscribirse. Comprueba la sesión y la configuración de MFA.");
    } finally { setOcupado(false); }
  }

  async function verificar(evento: FormEvent) {
    evento.preventDefault();
    if (!factor || !/^\d{6}$/.test(codigo)) return;
    setOcupado(true);
    setMensaje("");
    try {
      const { error } = await supabase.auth.mfa.challengeAndVerify({ factorId:factor.id, code:codigo });
      if (error) throw error;
      setEstado("cargando");
      setRevision(v => v+1);
    } catch {
      setMensaje("No se pudo verificar el código. Introduce el código vigente de tu autenticador.");
    } finally {
      setCodigo("");
      setOcupado(false);
    }
  }

  if (estado==="autorizado") return children;
  return <main className="mx-auto max-w-xl p-6 stack">
    <h1 className="text-xl font-semibold">Administración</h1>
    {estado==="cargando" && <p role="status">Comprobando el acceso…</p>}
    {estado==="error" && <div className="stack">
      <p role="alert">No pudimos comprobar tu acceso administrativo.</p>
      <button className="btn secondary" onClick={()=>{setEstado("cargando");setRevision(v=>v+1);}}>Reintentar</button>
    </div>}
    {estado==="mfa" && <>
      <p>Confirma el acceso con una aplicación autenticadora.</p>
      {!factor ? <button className="btn primary" disabled={ocupado} onClick={()=>void inscribir()}>Configurar autenticador</button> :
        <form className="stack" onSubmit={verificar}>
          {factor.qr && <img width={192} height={192} src={factor.qr} alt="Código QR para registrar el autenticador" />}
          <label>Código de seis dígitos <input className="control" inputMode="numeric" autoComplete="one-time-code"
            pattern="[0-9]{6}" maxLength={6} value={codigo} onChange={e=>setCodigo(e.target.value)} required /></label>
          <button className="btn primary" disabled={ocupado}>Verificar código</button>
        </form>}
      {mensaje && <p role="alert">{mensaje}</p>}
    </>}
    <div className="flex gap-2">
      <button className="btn secondary" onClick={volver}>Ir a alegIA</button>
      <button className="btn secondary" onClick={salir}>Cerrar sesión</button>
    </div>
  </main>;
}
