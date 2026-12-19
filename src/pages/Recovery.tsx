import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/hooks/useAuth";

export default function Recovery() {
  const { recovery, loading, user, updatePassword } = useAuth();
  const [clave, setClave] = useState("");
  const [confirmacion, setConfirmacion] = useState("");
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [listo, setListo] = useState(false);

  async function guardar(e: FormEvent) {
    e.preventDefault();
    if (ocupado) return;
    if (clave !== confirmacion) {
      setError("Las contraseñas deben coincidir.");
      return;
    }
    setOcupado(true);
    setError("");
    try {
      const resultado = await updatePassword(clave);
      if (resultado.error) setError(resultado.error);
      else setListo(true);
    } catch {
      setError("No pudimos conectar con el servicio de acceso.");
    } finally {
      setOcupado(false);
    }
  }

  return <main className="shell py-12">
    <section className="bg-card border rounded-xl p-6 max-w-lg mx-auto stack">
      <h1 className="text-2xl font-bold">Nueva contraseña</h1>
      {listo ? <p role="status">Contraseña actualizada.</p>
        : loading ? <p role="status">Verificando el enlace…</p>
        : recovery && user ? <form className="stack" onSubmit={guardar}>
          <label>Nueva contraseña<input className="control w-full" type="password" autoComplete="new-password"
            required minLength={8} maxLength={128} value={clave} onChange={(e) => setClave(e.target.value)} /></label>
          <label>Confirma la contraseña<input className="control w-full" type="password" autoComplete="new-password"
            required minLength={8} maxLength={128} value={confirmacion} onChange={(e) => setConfirmacion(e.target.value)} /></label>
          {error && <p className="warning" role="alert">{error}</p>}
          <button className="btn primary" disabled={ocupado}>Guardar contraseña</button>
        </form> : <p>Abre un enlace de recuperación vigente o vuelve al inicio para solicitar otro.</p>}
      <Link to="/" className="btn secondary">Volver al inicio</Link>
    </section>
  </main>;
}
