// Sondas de solo lectura. Nunca se imprimen URLs, credenciales ni cuerpos de error.
for (const path of [".env.local", ".env", "backend/.env"]) {
  try { process.loadEnvFile(path); } catch (error) { if (error.code !== "ENOENT") throw error; }
}
const env = process.env;
const zona = "America/Lima";
const fecha = new Intl.DateTimeFormat("sv-SE", { timeZone: zona });
const hoy = fecha.format(new Date());
const manana = fecha.format(new Date(Date.now() + 86400000));
async function get(nombre, url, headers, resumen) {
  try {
    const r = await fetch(url, { headers, redirect: "error", signal: AbortSignal.timeout(18000) });
    const data = await r.json().catch(() => null);
    console.log(JSON.stringify({ nombre, http: r.status, ...resumen(data ?? {}, r.headers) }));
    return r.ok ? data : null;
  } catch (error) {
    console.log(JSON.stringify({ nombre, estado: "conexion", tipo: error.cause?.code ?? error.name }));
    return null;
  }
}
const fsUrl = (endpoint, params) => new URL("https://api.football-data-api.com/" + endpoint + "?" +
  new URLSearchParams({ key: env.FOOTYSTATS_API_KEY, ...params }));
const datos = p => Array.isArray(p.data) ? p.data : [];
const cuotas = p => Number.isFinite(Number(p.metadata?.request_remaining)) ? Number(p.metadata.request_remaining) : null;
async function footystats() {
  if (!env.FOOTYSTATS_API_KEY) return console.log("FootyStats: sin clave");
  for (const dia of [hoy, manana]) {
    await get("FootyStats " + dia, fsUrl("todays-matches", { date: dia, timezone: zona, page: "1" }), {}, p => ({
      ok: p.success === true, partidos: datos(p).length, fuera_de_fecha_lima: datos(p).filter(m => fecha.format(new Date(Number(m.date_unix) * 1000)) !== dia).length,
      finalizados_con_marcador: datos(p).filter(m => m.status === "complete" && m.homeGoalCount >= 0 && m.awayGoalCount >= 0).length,
      futuros: datos(p).filter(m => Number(m.date_unix) * 1000 > Date.now()).length, paginas: Number(p.pager?.max_page) || null, restantes: cuotas(p),
    }));
  }
  const ligas = await get("FootyStats ligas", fsUrl("league-list", { chosen_leagues_only: "true" }), {}, p => ({
    ok: p.success === true, ligas: datos(p).length, temporadas: datos(p).reduce((n, l) => n + (l.season?.length ?? 0), 0), restantes: cuotas(p),
  }));
  const temporadas = datos(ligas ?? {}).flatMap(l => l.season ?? []).filter(s => /^\d+$/.test(String(s.id)));
  const season = temporadas.sort((a, b) => b.id - a.id)[0];
  if (season) await get("FootyStats muestra de temporada", fsUrl("league-matches", { season_id: season.id, page: "1", max_per_page: "500" }), {}, p => ({
    ok: p.success === true, proximos: datos(p).filter(m => Number(m.date_unix) * 1000 > Date.now() && m.status === "incomplete").length, partidos: datos(p).length,
    restantes: cuotas(p),
  }));
}
async function directo() {
  if (!env.API_FOOTBALL_KEY) return console.log("API-Football: sin API_FOOTBALL_KEY");
  const h = { "x-apisports-key": env.API_FOOTBALL_KEY };
  await get("API-Football en vivo", "https://v3.football.api-sports.io/fixtures?live=all&timezone=America%2FLima", h, (p, headers) => ({
    partidos: Array.isArray(p.response) ? p.response.length : null, clases_error: Object.keys(p.errors ?? {}).filter(k => ["token","requests","plan","rateLimit"].includes(k)),
    restantes: headers.get("x-ratelimit-requests-remaining"),
  }));
}
async function supabase() {
  const base = env.VITE_SUPABASE_URL || env.SUPABASE_URL;
  if (!base || !env.VITE_SUPABASE_PUBLISHABLE_KEY) return console.log("Supabase: sin configuración pública");
  await get("Supabase ajustes Auth", new URL("/auth/v1/settings", base), { apikey: env.VITE_SUPABASE_PUBLISHABLE_KEY }, p => ({
    correo: p.external?.email, google: p.external?.google, registro_desactivado: p.disable_signup, confirmacion_automatica: p.mailer_autoconfirm,
  }));
  await get("Supabase historial anónimo", new URL("/rest/v1/predicciones?select=id&limit=1", base), { apikey: env.VITE_SUPABASE_PUBLISHABLE_KEY }, p => ({ filas_visibles: Array.isArray(p) ? p.length : null }));
  if (env.SUPABASE_SERVICE_KEY && env.SUPABASE_URL) {
    const headers = { apikey: env.SUPABASE_SERVICE_KEY };
    if (env.SUPABASE_SERVICE_KEY.startsWith("eyJ")) headers.Authorization = "Bearer " + env.SUPABASE_SERVICE_KEY;
    await get("Supabase historial servicio", new URL("/rest/v1/predicciones?select=id&limit=0", env.SUPABASE_URL), headers, () => ({}));
  }
}
const fuentes = { footystats, directo, supabase };
const elegidas = process.argv.slice(2);
if (elegidas.some(nombre => !Object.hasOwn(fuentes, nombre))) throw new Error("Usa footystats, directo o supabase");
await Promise.all((elegidas.length ? elegidas : Object.keys(fuentes)).map(nombre => fuentes[nombre]()));
