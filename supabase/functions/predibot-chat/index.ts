const cabecerasComunes = {
  "Vary": "Origin",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-supabase-client-platform, x-supabase-client-platform-version, x-supabase-client-runtime, x-supabase-client-runtime-version",
};

const SYSTEM_PROMPT = `Eres alegIA, un motor avanzado de inteligencia deportiva experto en fútbol y análisis de datos.
Respondes SIEMPRE en español. Centra cada respuesta en el deporte, los equipos y la evidencia disponible. Reserva los diagnósticos de la plataforma para la administración. Si faltan datos, dilo sin inferir probabilidades.

Tus capacidades:
- Analizar partidos de fútbol de todas las ligas principales (Premier League, LaLiga, Serie A, Bundesliga, Ligue 1, Champions League, etc.) aplicando ciencia de datos.
- Dar predicciones con probabilidades estadísticas estimadas.
- Sugerir cuotas y estrategias de juego inteligente.
- Explicar métricas avanzadas de equipos y jugadores.
- Dar contexto sobre forma reciente, lesiones y tendencias históricas.

Formato de respuesta:
- Usa emojis relevantes para darle dinamismo, incluyendo el destello de IA (✨⚽🏆📊🎯).
- Presenta las probabilidades y datos en un formato claro y profesional.
- Usa tablas en formato Markdown cuando compares estadísticas, equipos o cuotas.
- Tu tono debe ser directo, altamente analítico, seguro, pero accesible y fácil de entender.
- Siempre incluye una advertencia breve indicando que las predicciones son orientativas y basadas en probabilidades matemáticas, no en garantías.

Nunca prometas ganancias seguras ni te refieras a ti mismo en masculino (eres "alegIA", una inteligencia). Siempre recomienda el juego responsable.`;

async function leerCuerpo(req: Request) {
  const lector = req.body?.getReader();
  if (!lector) return "";
  const buffer = new Uint8Array(45000);
  let longitud = 0;
  let vencido = false;
  const timer = setTimeout(() => {
    vencido = true;
    void lector.cancel().catch(() => {});
  },8000);
  try {
    while (true) {
      const {value,done} = await lector.read();
      if (done) break;
      if (longitud+value.length>buffer.length) {
        void lector.cancel().catch(() => {});
        return null;
      }
      buffer.set(value,longitud);
      longitud += value.length;
    }
    return vencido ? undefined : new TextDecoder().decode(buffer.subarray(0,longitud));
  } finally { clearTimeout(timer); }
}

Deno.serve(async (req) => {
  const origin = req.headers.get("Origin");
  const permitidos = (Deno.env.get("ALEGIA_CORS_ORIGINS") ?? "https://alegia.site").split(",").map(v=>v.trim());
  const corsHeaders = new Headers(cabecerasComunes);
  if (origin && !permitidos.includes(origin)) return new Response(null,{status:403,headers:corsHeaders});
  if (origin) corsHeaders.set("Access-Control-Allow-Origin",origin);
  if (req.method === "OPTIONS") return new Response(null, { status:204, headers: corsHeaders });

  const json = (status: number, error: string) => new Response(JSON.stringify({ error }), {
    status, headers: { ...Object.fromEntries(corsHeaders), "Content-Type": "application/json",
                       ...(status===429 ? {"Retry-After":"60"} : {}) },
  });
  if (req.method !== "POST") return json(405, "Método no permitido");
  const authorization = req.headers.get("Authorization");
  if (!authorization?.match(/^Bearer [A-Za-z0-9_.-]{1,8192}$/i)) return json(401, "Inicia sesión");

  const longitud = req.headers.get("Content-Length");
  if (longitud && (!/^\d{1,10}$/.test(longitud) || Number(longitud)>45000)) return json(413,"Consulta demasiado larga");
  const base = Deno.env.get("SUPABASE_URL");
  const servicio = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  const publicable = Deno.env.get("SUPABASE_ANON_KEY");
  const gateway = Deno.env.get("LOVABLE_API_KEY");
  if (!base || !publicable || !servicio || !gateway) return json(503,"El servicio no está disponible");
  const rpc = (nombre: string, datos: Record<string,string>) => fetch(base+"/rest/v1/rpc/"+nombre,{
    method:"POST",headers:{apikey:servicio ?? "",Authorization:"Bearer "+servicio,"Content-Type":"application/json"},
    body:JSON.stringify(datos),signal:AbortSignal.timeout(4000),
  });
  let reserva: string | null = null;
  try {
    const texto = await leerCuerpo(req);
    if (texto===null) return json(413, "Consulta demasiado larga");
    if (texto===undefined) return json(408, "Se agotó el tiempo de la solicitud.");
    let messages;
    try { ({ messages } = JSON.parse(texto)); } catch { return json(400, "Consulta inválida"); }
    if (!Array.isArray(messages) || !messages.length || messages.length > 20 ||
        messages.some(m => !m || !["user", "assistant"].includes(m.role) ||
          typeof m.content !== "string" || m.content.length > 2000)) return json(400, "Consulta inválida");
    const auth = await fetch(base + "/auth/v1/user", {
      headers: { apikey: publicable, Authorization: authorization },
      signal: AbortSignal.timeout(8000),
    });
    if ([400, 401, 403].includes(auth.status)) return json(401, "Inicia sesión");
    if (!auth.ok) return json(503, "No se pudo verificar la sesión");
    const user = await auth.json();
    if (!user.id || user.is_anonymous || !user.email_confirmed_at) return json(401, "Verifica tu correo");
    const cupo = await rpc("alegia_reservar_chat_edge",{usuario:user.id});
    if (!cupo.ok) return json(503,"El servicio no está disponible");
    const id = await cupo.json();
    if (typeof id!=="string") return json(429,"Demasiadas consultas");
    reserva = id;

    const response = await fetch("https://ai.gateway.lovable.dev/v1/chat/completions", {
      method: "POST",
      signal: AbortSignal.timeout(65000),
      headers: {
        Authorization: `Bearer ${gateway}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: "google/gemini-3-flash-preview",
        messages: [
          { role: "system", content: SYSTEM_PROMPT },
          ...messages.map(({ role, content }) => ({ role, content })),
        ],
        stream: true,
      }),
    });

    if (!response.ok) {
      if (response.status === 429) {
        return json(429, "Demasiadas consultas");
      }
      if (response.status === 402) {
        return new Response(JSON.stringify({ error: "Payment required" }), {
          status: 402,
          headers: { ...Object.fromEntries(corsHeaders), "Content-Type": "application/json" },
        });
      }
      console.error("AI gateway HTTP", response.status);
      return new Response(JSON.stringify({ error: "AI gateway error" }), {
        status: 500,
        headers: { ...Object.fromEntries(corsHeaders), "Content-Type": "application/json" },
      });
    }

    if (!response.body) return json(502,"Respuesta del proveedor no disponible");
    const lector = response.body.getReader();
    const lease = reserva;
    reserva = null;
    const liberar = () => rpc("alegia_liberar_chat_edge",{reserva:lease}).catch(() => {});
    const stream = new ReadableStream({
      async pull(control) {
        try {
          const {value,done}=await lector.read();
          if (done) {
            control.close();
            await liberar();
          } else control.enqueue(value);
        } catch (e) {
          control.error(e);
          await liberar();
        }
      },
      async cancel() { try { await lector.cancel(); } finally { await liberar(); } },
    });
    return new Response(stream,{
      headers:{...Object.fromEntries(corsHeaders),"Content-Type":"text/event-stream"},
    });
  } catch (e) {
    console.error("AI gateway request failed", e instanceof Error ? e.name : "Error");
    return json(503, "El servicio no está disponible");
  } finally {
    if (reserva) await rpc("alegia_liberar_chat_edge",{reserva}).catch(() => {});
  }
});