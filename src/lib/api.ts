import { supabase } from "@/integrations/supabase/client";

const base = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");
if (!base) throw new Error("Falta el origen de la API");
export const SESION_VENCIDA = "alegia:sesion-vencida";

export class ErrorApi extends Error {
  constructor(message: string, readonly tipo = "conexion", readonly status?: number) {
    super(message);
  }
}

interface Opciones {
  signal?: AbortSignal;
  timeoutMs?: number;
  body?: unknown;
  privado?: boolean;
}

function sesionVencida(): never {
  window.dispatchEvent(new Event(SESION_VENCIDA));
  throw new ErrorApi("Tu sesión venció. Vuelve a iniciar sesión.", "sesion", 401);
}

async function solicitar<T>(path: string, { signal, timeoutMs = 30000, body, privado }: Opciones): Promise<T> {
  const url = new URL(base + path, window.location.origin);
  if (!/^\/(?!\/)/.test(path) || url.origin !== new URL(base || "/", window.location.origin).origin) {
    throw new ErrorApi("Destino de API inválido.");
  }
  const headers = new Headers();
  let token: string | undefined;
  if (privado) {
    const { data } = await supabase.auth.getSession();
    token = data.session?.access_token;
    if (!token) sesionVencida();
    headers.set("Authorization", "Bearer " + token);
  }
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const ctrl = new AbortController();
  const abortar = () => ctrl.abort();
  const timer = window.setTimeout(abortar, timeoutMs);
  if (signal?.aborted) abortar();
  signal?.addEventListener("abort", abortar);
  try {
    const res = await fetch(url, {
      headers, method: body === undefined ? "GET" : "POST", body: JSON.stringify(body),
      signal: ctrl.signal, redirect: "error", cache: "no-store",
    });
    if (privado && res.status === 401) {
      const actual = (await supabase.auth.getSession()).data.session;
      if (!actual || actual.access_token === token) sesionVencida();
      throw new ErrorApi("Cambió la sesión. Vuelve a confirmar.", "sesion");
    }
    const data = await res.json().catch(() => null);
    if (!res.ok || !data || data.error) {
      if (res.status === 429 || data?.tipo === "limite") throw new ErrorApi("Límite de consultas alcanzado. Inténtalo más tarde.", "limite", 429);
      if (data?.tipo === "credenciales") throw new ErrorApi("La fuente deportiva no está disponible.", "fuente", res.status);
      const mensaje = typeof data?.detail === "string" ? data.detail : data?.error;
      throw new ErrorApi(mensaje || "No se pudo consultar el servidor.", data?.tipo, res.status);
    }
    return data as T;
  } catch (e) {
    if (e instanceof ErrorApi || signal?.aborted) throw e;
    throw new ErrorApi(ctrl.signal.aborted ? "La consulta tardó demasiado." : "Sin conexión con el servidor.");
  } finally {
    signal?.removeEventListener("abort", abortar);
    window.clearTimeout(timer);
  }
}

export const publico = <T>(path: string, signal?: AbortSignal, timeoutMs?: number) =>
  solicitar<T>(path, { signal, timeoutMs });
export const privado = <T>(path: string, opciones: Omit<Opciones, "privado"> = {}) =>
  solicitar<T>(path, { timeoutMs: 90000, ...opciones, privado: true });
