import { AuthContext, type User, type Profile, type ResultadoAuth } from "./useAuth";
import { useCallback, useEffect, useState, useRef, ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { Session } from "@supabase/supabase-js";
import { supabase } from "@/integrations/supabase/client";

// Mensajes de Supabase -> español
function traducir(e: { message?: string; code?: string } | null): string | null {
  if (!e) return null;
  const c = e.code ?? "";
  const m = (e.message ?? "").toLowerCase();
  if (c === "invalid_credentials" || m.includes("invalid login credentials")) return "Correo o contraseña incorrectos.";
  if (c === "user_already_exists" || m.includes("already registered")) return "Este correo ya está registrado. Inicia sesión.";
  if (c === "weak_password" || m.includes("password should")) return "La contraseña es muy débil. Usa al menos 8 caracteres.";
  if (c === "over_email_send_rate_limit" || m.includes("rate limit") || m.includes("security purposes"))
    return "Se enviaron demasiados correos. Espera unos minutos e inténtalo de nuevo.";
  if (c === "otp_expired" || m.includes("expired") || m.includes("invalid")) return "El código es incorrecto o ya venció.";
  if (c === "validation_failed" && m.includes("provider")) return "El acceso con Google aún no está activado.";
  if (m.includes("failed to fetch") || m.includes("network")) return "Sin conexión con el servidor.";
  return "No se pudo completar la acción. Inténtalo de nuevo.";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [recovery, setRecovery] = useState(false);
  const [errorSesion, setErrorSesion] = useState("");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [adminId, setAdminId] = useState<string | null>(null);
  const cache = useQueryClient();
  const version = useRef(0);
  const validado = useRef<string | null>(null);
  const sesionActual = useRef<string | null>(null);

  const limpiarSesion = useCallback(() => {
    ++version.current;
    validado.current = null;
    sesionActual.current = null;
    setUser(null);
    setRecovery(false);
    setAdminId(null);
    setProfile(null);
    setLoading(false);
    cache.removeQueries({ queryKey: ["privado"] });
  }, [cache]);

  useEffect(() => {
    try {
      localStorage.removeItem("alegia_guest_mode");
      localStorage.removeItem("user");
      localStorage.removeItem("signed_out");
    } catch { /* Navegación privada */ }

    let vivo = true;
    const aplicar = async (session: Session | null) => {
      if (!vivo) return;
      if (!session?.access_token) return limpiarSesion();
      if (sesionActual.current === session.access_token) return;
      if (session.user?.id !== validado.current) limpiarSesion();
      const turno = ++version.current;
      setErrorSesion("");
      sesionActual.current = session.access_token;
      if (!validado.current) setLoading(true);
      try {
        const { data: { user: u }, error } = await supabase.auth.getUser(session.access_token);
        if (turno !== version.current || !vivo) return;
        if (error || !u?.email || !u.email_confirmed_at || u.is_anonymous) {
          setErrorSesion("No se pudo verificar la sesión. Vuelve a ingresar.");
          return limpiarSesion();
        }
        const meta = u.user_metadata ?? {};
        validado.current = u.id;
        setUser({ id: u.id, email: u.email });
        setProfile({
          full_name: String(meta.full_name || meta.name || u.email.split("@")[0]),
          created_at: u.created_at,
          avatar_url: meta.avatar_url || meta.picture,
        });
        setLoading(false);
      } catch {
        if (vivo && turno === version.current) {
          setErrorSesion("No pudimos comprobar tu cuenta. Revisa la conexión y vuelve a intentarlo.");
          limpiarSesion();
        }
        return;
      }
      const id = validado.current;
      try {
        const { data } = await supabase.rpc("has_role", { _user_id: id, _role: "admin" });
        if (vivo && turno === version.current) setAdminId(data === true ? id : null);
      } catch {
        if (vivo && turno === version.current) setAdminId(null);
      }
    };

    // Esperar a que Supabase libere el bloqueo de sesión antes de consultar al servidor.
    let pendiente: number | undefined;
    let tokenRecuperacion: string | undefined;
    const { data: { subscription } } = supabase.auth.onAuthStateChange((evento, session) => {
      window.clearTimeout(pendiente);
      if (evento === "SIGNED_OUT") {
        tokenRecuperacion = undefined;
        limpiarSesion();
        return;
      }
      if (evento === "PASSWORD_RECOVERY") tokenRecuperacion = session?.access_token;
      pendiente = window.setTimeout(() => {
        void aplicar(session);
        if (session?.access_token && tokenRecuperacion === session.access_token) {
          tokenRecuperacion = undefined;
          setRecovery(true);
        }
      }, 0);
    });
    return () => {
      vivo = false;
      window.clearTimeout(pendiente);
      subscription.unsubscribe();
    };
  }, [limpiarSesion]);

  const signInWithGoogle = async () => {
    const { error } = await supabase.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin, queryParams: { prompt: "select_account" } },
    });
    return { error: traducir(error) };
  };

  const signOut = useCallback(async () => {
    limpiarSesion();
    await supabase.auth.signOut({ scope: "local" }).catch(() => undefined);
  }, [limpiarSesion]);

  const limpiar = (email: string) => email.trim().toLowerCase();

  const requestRecovery = async (email: string): Promise<ResultadoAuth> => {
    const { error } = await supabase.auth.resetPasswordForEmail(limpiar(email), {
      redirectTo: new URL("/recuperar", window.location.origin).href,
    });
    return { error: traducir(error) };
  };

  const updatePassword = async (password: string): Promise<ResultadoAuth> => {
    if (!recovery || !user) return { error: "Abre un enlace de recuperación vigente." };
    const { error } = await supabase.auth.updateUser({ password });
    if (!error) setRecovery(false);
    return { error: traducir(error) };
  };

  const signUp = async (email: string, password: string, fullName: string): Promise<ResultadoAuth> => {
    const { data, error } = await supabase.auth.signUp({
      email: limpiar(email),
      password,
      options: { data: { full_name: fullName.trim() }, emailRedirectTo: window.location.origin },
    });
    if (error) return { error: traducir(error), alreadyRegistered: error.code === "user_already_exists" };
    // Con "Confirm email" activo, un correo ya registrado no da error: devuelve un usuario sin identidades
    if (data.user && Array.isArray(data.user.identities) && data.user.identities.length === 0) {
      return { error: "Este correo ya está registrado. Inicia sesión.", alreadyRegistered: true };
    }
    if (data.session) return { error: null }; // la confirmación por correo está desactivada: ya entró
    return { error: null, needsVerification: true };
  };

  const signIn = async (email: string, password: string): Promise<ResultadoAuth> => {
    const { error } = await supabase.auth.signInWithPassword({ email: limpiar(email), password });
    if (error) {
      if (error.code === "email_not_confirmed" || /not confirmed/i.test(error.message ?? "")) {
        return { error: null, needsVerification: true }; // se registró pero nunca puso el código
      }
      return { error: traducir(error) };
    }
    return { error: null };
  };

  const verifyCode = async (email: string, code: string): Promise<ResultadoAuth> => {
    const { error } = await supabase.auth.verifyOtp({ email: limpiar(email), token: code.trim(), type: "signup" });
    return { error: traducir(error) }; // si va bien, onAuthStateChange inicia la sesión
  };

  const resendCode = async (email: string): Promise<ResultadoAuth> => {
    const { error } = await supabase.auth.resend({ type: "signup", email: limpiar(email) });
    return { error: traducir(error) };
  };

  return (
    <AuthContext.Provider
      value={{ user, loading, errorSesion, isAdmin: !!user && user.id === adminId, profile, signInWithGoogle, signIn, signUp, verifyCode, resendCode, signOut, recovery, requestRecovery, updatePassword }}
    >
      {children}
    </AuthContext.Provider>
  );
}
