import { useState, type FormEvent } from "react";
import { ArrowRight, KeyRound, Loader2, Mail, UserRound } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import type { Retorno } from "@/lib/retorno";

function IconoGoogle() {
  return (
    <svg viewBox="0 0 48 48" className="h-5 w-5" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/>
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/>
      <path fill="#FBBC05" d="M10.53 28.59A14.5 14.5 0 0 1 9.5 24c0-1.59.28-3.14.76-4.59l-7.98-6.19A23.99 23.99 0 0 0 0 24c0 3.77.9 7.35 2.56 10.78l7.97-6.19z"/>
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/>
    </svg>
  );
}

interface Props {
  solicitud: Retorno;
  vencida: boolean;
  cancelar: () => void;
  foco: HTMLElement | null;
}

export function AuthModal({ solicitud, vencida, cancelar, foco }: Props) {
  const { signInWithGoogle, signUp, signIn, verifyCode, resendCode, requestRecovery, errorSesion } = useAuth();
  const [modo, setModo] = useState<"registro" | "login" | "verificar" | "recuperar">(solicitud.modo);
  const [nombre, setNombre] = useState("");
  const [correo, setCorreo] = useState("");
  const [clave, setClave] = useState("");
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState(errorSesion);
  const [aviso, setAviso] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const registro = modo === "registro";
  const verificar = modo === "verificar";
  const recuperar = modo === "recuperar";
  const titulo = recuperar ? "Recuperar contraseña" : verificar ? "Verifica tu correo" : registro ? "Crear cuenta" : "Iniciar sesión";
  const partido = solicitud.partido;

  function cambiar(m: typeof modo) {
    setError("");
    setAviso("");
    setClave("");
    setModo(m);
  }

  async function enviar(e?: FormEvent, accion: "google" | "reenviar" | "enviar" = "enviar") {
    e?.preventDefault();
    if (ocupado) return;
    setOcupado(true);
    setError("");
    setAviso("");
    try {
      if (accion === "google") {
        const r = await signInWithGoogle();
        if (r.error) setError(r.error);
        return;
      }
      if (accion === "reenviar") {
        const r = await resendCode(correo);
        if (r.error) setError(r.error);
        else setAviso("Revisa tu bandeja de entrada.");
        return;
      }
      if (recuperar) {
        const r = await requestRecovery(correo);
        if (r.error) setError(r.error);
        else setAviso("Si existe una cuenta con ese correo, recibirás el enlace de recuperación.");
        return;
      }
      const r = verificar ? await verifyCode(correo, codigo)
        : registro ? await signUp(correo, clave, nombre) : await signIn(correo, clave);
      if (r.alreadyRegistered) cambiar("login");
      if (r.error) setError(r.error);
      else if (r.needsVerification) cambiar("verificar");
    } catch {
      setError("No pudimos conectar con el servicio de acceso. Vuelve a intentarlo.");
    } finally {
      setOcupado(false);
    }
  }

  return (
    <Dialog open onOpenChange={v => { if (!v) cancelar(); }}>
      <DialogContent className="ventana auth" onCloseAutoFocus={e => {
        e.preventDefault();
        const origen = foco?.isConnected && foco !== document.body ? foco : document.querySelector<HTMLElement>("#inicio");
        origen?.focus({ preventScroll: true });
      }}>
        <div className="wordmark">aleg<span>IA</span></div>
        <DialogTitle>{titulo}</DialogTitle>
        <DialogDescription>
          {recuperar ? "Te enviaremos un enlace para elegir una contraseña nueva."
            : verificar ? "Abre el enlace de verificación o ingresa el código que recibiste en " + correo + "."
            : vencida ? "Tu sesión venció. Inicia sesión para continuar."
            : partido ? "Continúa para preparar el análisis de este encuentro."
            : "Accede a tus análisis, al Chat IA y a tu historial."}
        </DialogDescription>
        {partido && <div className="auth-teams"><strong>{partido.local}</strong><span>vs.</span><strong>{partido.visitante}</strong></div>}
        {!verificar && !recuperar && <>
          <button className="btn google" disabled={ocupado} onClick={() => enviar(undefined, "google")}>
            <IconoGoogle /> Continuar con Google
          </button>
          <div className="separator">o con tu correo</div>
        </>}
        <form onSubmit={enviar} className="stack">
          {registro && <label>Nombre
            <span className="field"><UserRound /><input autoComplete="name" placeholder="Tu nombre" required pattern=".*\S.*" maxLength={90} value={nombre} onChange={e => setNombre(e.target.value)} /></span>
          </label>}
          {!verificar && <>
            <label>Correo electrónico
              <span className="field"><Mail /><input autoComplete="email" type="email" placeholder="tu@correo.com" required value={correo} onChange={e => setCorreo(e.target.value)} /></span>
            </label>
            {!recuperar && <label>Contraseña
              <span className="field"><KeyRound /><input type="password" autoComplete={registro ? "new-password" : "current-password"} placeholder={registro ? "Crea una contraseña" : "Tu contraseña"} required value={clave} onChange={e => setClave(e.target.value)} /></span>
            </label>}
          </>}
          {verificar && <label>Código de verificación
            <input className="control" inputMode="numeric" autoComplete="one-time-code" required value={codigo} onChange={e => setCodigo(e.target.value)} />
          </label>}
          {error && <p role="alert" className="warning">{error}</p>}
          {aviso && <p role="status">{aviso}</p>}
          <button className="btn primary" disabled={ocupado} type="submit">
            {ocupado ? <Loader2 className="animate-spin" /> : null}{recuperar ? "Enviar enlace" : verificar ? "Verificar código" : titulo}<ArrowRight />
          </button>
        </form>
        <div className="auth-links">
          {modo === "login" && <button className="text-btn" disabled={ocupado} onClick={() => cambiar("recuperar")}>Olvidé mi contraseña</button>}
          {verificar && <button className="text-btn" disabled={ocupado} onClick={() => enviar(undefined, "reenviar")}>Reenviar código</button>}
          <button className="text-btn" disabled={ocupado} onClick={() => cambiar(registro || verificar || recuperar ? "login" : "registro")}>
            {registro ? "Ya tengo cuenta" : verificar || recuperar ? "Volver al acceso" : "Crear cuenta"}
          </button>
          <button className="quiet" onClick={cancelar}>Seguir explorando</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
