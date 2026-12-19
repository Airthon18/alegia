import { useState, useEffect, useId, useRef } from "react";
import { ArrowRightLeft, CalendarDays, MessagesSquare, Radio, Send, Sparkles, UsersRound } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { privado, publico } from "@/lib/api";
import { normalizar } from "@/lib/enVivo";
import { inicio, type Filtros, type Retorno, type Seleccion } from "@/lib/retorno";
import { Proximos } from "@/components/Proximos";
import { Probabilidades } from "@/components/Analisis";
import Home from "./Home";

// El debate de agentes con búsqueda web puede tardar; pasado este tiempo se corta.
const TIMEOUT_DEBATE_MS = 150_000;
const TIMEOUT_CHAT_MS = 45_000;

// ─── Types ────────────────────────────────────────────────
interface TopMarcador {
  marcador: string;
  prob: number;
}

// Mercados de apuesta que calcula el servidor (cuota justa = 1 / probabilidad, sin margen de la casa)

export interface MercadoItem {
  nombre: string;
  prob: number;
  cuota: number | null;
  nota?: string;
}

export interface MercadoLinea {
  linea: number;
  over: number;
  under: number;
  cuota_over: number | null;
  cuota_under: number | null;
}

export interface MercadoSerie {
  ambito: "total" | "local" | "visitante";
  etiqueta: string;
  lineas: MercadoLinea[];
}

export interface MercadoGrupo {
  id: string;
  titulo: string;
  tipo: "lista" | "lineas";
  nota: string;
  items?: MercadoItem[];
  esperado?: { local: number; visitante: number; total: number };
  series?: MercadoSerie[];
}

export interface MercadoDestacado {
  grupo: string;
  grupo_titulo: string;
  nombre: string;
  prob: number;
  cuota: number;
}

export interface Mercados {
  nota: string;
  destacados: MercadoDestacado[];
  grupos: MercadoGrupo[];
}

export interface PrediccionMatematica {
  equipo_local: string;
  equipo_visitante: string;
  prob_local: number;
  prob_empate: number;
  prob_visitante: number;
  goles_esperados: { local: number; visitante: number; total: number };
  marcador_probable: string;
  recomendacion: string;
  ambos_marcan: number;
  top_marcadores?: TopMarcador[];
  over_2_5?: number;
  partidos_evaluados?: number;
  datos_hasta?: string;
  datos_atrasados?: boolean;
  // false cuando los agentes no respondieron y los goles son valores por defecto
  estimacion_fiable?: boolean;
  // solo en modo modelo ML: mercados de apuesta ampliados
  mercados?: Mercados;
  error?: string;
}

export interface DebateAgentes {
  analisis_estadistico: string;
  analisis_tactico: string;
  analisis_betting: string;
  conclusion_comentarista: string;
  marcador_consenso: string;
  apuesta_recomendada: string;
  confianza: string;
  punto_de_conflicto?: string;
  noticias_clave?: string;
  // cuántas de las 9 respuestas de agentes llegaron (0 = problema de claves en el servidor)
}

type MessageRole = "user" | "asistente" | "panel_debate" | "system";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  data?: PrediccionMatematica;
  debate?: DebateAgentes;
  modo?: "libre" | "matematico";
}

// ─── Helpers ──────────────────────────────────────────────
const pct = (n: number) => (n * 100).toFixed(1) + "%";

const teamInitials = (name: string) =>
  name
    .split(" ")
    .filter(Boolean)
    .map((w) => w[0])
    .join("")
    .toUpperCase()
    .slice(0, 3);

const teamColor = (name: string): string => {
  const palette = [
    "#a855f7", "#3b82f6", "#10b981", "#f59e0b",
    "#ef4444", "#06b6d4", "#f97316", "#8b5cf6",
    "#ec4899", "#14b8a6",
  ];
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = name.charCodeAt(i) + ((hash << 5) - hash);
  return palette[Math.abs(hash) % palette.length];
};

const generateId = () => Math.random().toString(36).substring(2, 9);

const getFavorito = (data: PrediccionMatematica): string => {
  const max = Math.max(data.prob_local, data.prob_empate, data.prob_visitante);
  if (max === data.prob_local) return `${data.equipo_local} (${pct(max)})`;
  if (max === data.prob_visitante) return `${data.equipo_visitante} (${pct(max)})`;
  return `Empate (${pct(max)})`;
};

/**
 * Detecta "A vs B", "A vs. B", "A contra B" o "A - B" y devuelve los dos equipos
 * (o null si el texto no es un partido). Se respeta lo que escribió el usuario: el servidor
 * ya ignora mayúsculas y tildes.
 */
// Cada frase de petición puede ir precedida de un artículo ("el resultado de", "el partido de").
const PREFIJO_ORDEN =
  /^(?:(?:el|la|los|las|de|del)\s+)?(?:por favor|me puedes dar|quiero saber|resultado de|partido de|predice|predicci[oó]n de|analiza|sobre|entre|qui[eé]n gana|quien gana|dime de|dime|el partido|juegan|como quedan|resultado|dame)\s+/i;

/**
 * Quita las frases de petición del inicio ("predice el partido de ...") sin tocar el nombre del
 * equipo: nunca se quita un "Las"/"El" inicial del nombre, así "Las Palmas" o "El Salvador" se conservan.
 */
const limpiarLocal = (texto: string): string => {
  let t = texto.replace(/^[¿¡\s]+/, "").trim();
  let quitado = false;
  while (PREFIJO_ORDEN.test(t)) {
    t = t.replace(PREFIJO_ORDEN, "");
    quitado = true;
  }
  // Tras una petición puede quedar una preposición suelta ("quiero saber de Betis"); "de"/"del" nunca son del nombre.
  return quitado ? t.replace(/^(de|del)\s+/i, "").trim() : t;
};

const extraerPartido = (texto: string): { local: string; visitante: string } | null => {
  const partes = texto.split(/\s+vs\.?\s+|\s+contra\s+|\s+[-–—]\s+/i);
  if (partes.length < 2) return null;

  const local = limpiarLocal(partes[0]);
  const visitante = partes[1].replace(/[?¿!¡.\s]+$/g, "").trim();

  if (!local || !visitante) return null;
  return { local, visitante };
};

interface RespuestaChat {
  error?: string;
  respuesta?: string;
  debate_agentes?: DebateAgentes;
  datos_matematicos?: PrediccionMatematica;
  modo?: string;
}

const fetchJson = (path: string, body: unknown, timeoutMs: number) =>
  privado<RespuestaChat>(path, { body, timeoutMs });

function TeamCircle({ name, size = 44 }: { name: string; size?: number }) {
  const color = teamColor(name);
  return (
    <div
      style={{
        width: size,
        height: size,
        borderRadius: "50%",
        background: color + "22",
        border: `1.5px solid ${color}55`,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        fontSize: size * 0.28,
        fontWeight: 600,
        color,
        flexShrink: 0,
      }}
    >
      {teamInitials(name)}
    </div>
  );
}

function StatGrid({ data }: { data: PrediccionMatematica }) {
  const stats: { label: string; value: string; color: string }[] = [
    { label: "Goles esperados", value: data.goles_esperados.total.toFixed(2), color: "#60a5fa" },
    ...(typeof data.over_2_5 === "number" ? [{ label: "Más de 2,5 goles", value: pct(data.over_2_5), color: "#60a5fa" }] : []),
    { label: "Ambos marcan", value: pct(data.ambos_marcan), color: "#fbbf24" },
    { label: "Favorito", value: getFavorito(data), color: "#34d399" },
    { label: "Goles local", value: data.goles_esperados.local.toFixed(2), color: teamColor(data.equipo_local) },
    { label: "Goles visitante", value: data.goles_esperados.visitante.toFixed(2), color: teamColor(data.equipo_visitante) },
  ];
  const ultimaFila = stats.length % 2 === 0 ? 2 : 1;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", borderTop: "0.5px solid var(--line)" }} className="stat-grid-2col pred-card-stats">
      {stats.map((s, i) => (
        <div
          key={s.label}
          style={{
            padding: "10px 14px",
            borderRight: i % 2 === 0 ? "0.5px solid var(--line)" : "none",
            borderBottom: i < stats.length - ultimaFila ? "0.5px solid var(--line)" : "none",
          }}
        >
          <div style={{ fontSize: 10, color: "var(--sub)", textTransform: "uppercase", letterSpacing: "0.4px", marginBottom: 3 }}>
            {s.label}
          </div>
          <div style={{ fontSize: 13, fontWeight: 500, color: s.color }}>{s.value}</div>
        </div>
      ))}
    </div>
  );
}

function PredCard({ data }: { data: PrediccionMatematica }) {
  return (
    <div style={{ background: "var(--night)", borderRadius: 12, border: "0.5px solid var(--line)", overflow: "hidden", height: "100%" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "16px 20px", borderBottom: "0.5px solid var(--line)" }}>
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, flex: 1 }}>
          <TeamCircle name={data.equipo_local} />
          <span style={{ fontSize: 11, color: "#aaa", textAlign: "center", maxWidth: 80, lineHeight: 1.2, display: "block", marginTop: 2 }}>
            {data.equipo_local}
          </span>
        </div>

        <div style={{ textAlign: "center", padding: "0 10px" }}>
          <div style={{ fontSize: 28, fontWeight: 700, color: "#fff", letterSpacing: 3, fontFamily: "monospace" }}>
            {data.marcador_probable}
          </div>
          <div style={{ fontSize: 9, color: "var(--sub)", textTransform: "uppercase", letterSpacing: "0.5px", marginTop: 2 }}>
            marcador probable
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, flex: 1 }}>
          <TeamCircle name={data.equipo_visitante} />
          <span style={{ fontSize: 11, color: "#aaa", textAlign: "center", maxWidth: 80, lineHeight: 1.2, display: "block", marginTop: 2 }}>
            {data.equipo_visitante}
          </span>
        </div>
      </div>

      <div style={{ padding: "12px 14px", borderBottom: "0.5px solid var(--line)" }}>
        <Probabilidades resultado={{ local: data.prob_local, empate: data.prob_empate, visitante: data.prob_visitante }} />
      </div>

      {data.top_marcadores && data.top_marcadores.length > 0 && (
        <div style={{ display: "flex", justifyContent: "center", flexWrap: "wrap", gap: 6, padding: "10px 14px 0" }}>
          {data.top_marcadores.map((m) => (
            <span
              key={m.marcador}
              style={{ fontSize: 11, color: "#aaa", background: "var(--line)", border: "0.5px solid var(--line)", borderRadius: 999, padding: "2px 10px" }}
            >
              {m.marcador} · {Math.round(m.prob * 100)}%
            </span>
          ))}
        </div>
      )}

      <StatGrid data={data} />
      {data.datos_atrasados && <p className="warning">Puede faltar informaci?n de los ?ltimos partidos.</p>}

      {data.recomendacion && (
        <div style={{ padding: "12px 14px", borderTop: "0.5px solid var(--line)", fontSize: 12, color: "#fbbf24", display: "flex", alignItems: "flex-start", gap: 6, background: "#1c150333" }}>
          <span>★</span>
          <span>{data.recomendacion}</span>
        </div>
      )}

    </div>
  );
}

const cuotaTxt = (c: number | null | undefined) => (typeof c === "number" ? c.toFixed(2) : "—");

function FilaMercado({ item, color }: { item: MercadoItem; color: string }) {
  return (
    <div style={{ position: "relative", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, padding: "8px 12px", borderBottom: "0.5px solid var(--line)", overflow: "hidden" }}>
      <div aria-hidden style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${Math.min(Math.max(item.prob, 0), 1) * 100}%`, background: color + "18" }} />
      <span style={{ position: "relative", fontSize: 12.5, color: "#ddd", minWidth: 0 }}>
        {item.nombre}
        {item.nota && <span style={{ display: "block", fontSize: 10, color: "var(--sub)", marginTop: 1 }}>{item.nota}</span>}
      </span>
      <span style={{ position: "relative", display: "flex", alignItems: "baseline", gap: 10, flexShrink: 0 }}>
        <strong style={{ fontSize: 13, color: "#fff" }}>{pct(item.prob)}</strong>
        <span style={{ fontSize: 11, color: "var(--sub)", minWidth: 44, textAlign: "right" }}>@{cuotaTxt(item.cuota)}</span>
      </span>
    </div>
  );
}

function CeldaLinea({ prob, cuota, color }: { prob: number; cuota: number | null; color: string }) {
  return (
    <div style={{ padding: "7px 10px", background: prob >= 0.5 ? color + "14" : "transparent", display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 6 }}>
      <strong style={{ fontSize: 12.5, color: prob >= 0.5 ? "#fff" : "#aaa" }}>{pct(prob)}</strong>
      <span style={{ fontSize: 11, color: "var(--sub)" }}>@{cuotaTxt(cuota)}</span>
    </div>
  );
}

function TablaLineas({ serie, color }: { serie: MercadoSerie; color: string }) {
  return (
    <div style={{ background: "var(--night)", border: "0.5px solid var(--line)", borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: "8px 12px", fontSize: 11, fontWeight: 700, color: "#bbb", borderBottom: "0.5px solid var(--line)", background: "var(--panel)" }}>
        {serie.etiqueta}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "48px 1fr 1fr", fontSize: 10, color: "var(--sub)", textTransform: "uppercase", letterSpacing: "0.4px", padding: "6px 0", borderBottom: "0.5px solid var(--line)" }}>
        <span style={{ paddingLeft: 12 }}>Línea</span>
        <span style={{ paddingLeft: 10 }}>Más de</span>
        <span style={{ paddingLeft: 10 }}>Menos de</span>
      </div>
      {serie.lineas.map((l) => (
        <div key={l.linea} style={{ display: "grid", gridTemplateColumns: "48px 1fr 1fr", alignItems: "stretch", borderBottom: "0.5px solid var(--line)" }}>
          <span style={{ padding: "7px 0 7px 12px", fontSize: 12.5, fontWeight: 600, color: "#e5e5e5", fontFamily: "monospace" }}>{l.linea}</span>
          <CeldaLinea prob={l.over} cuota={l.cuota_over} color={color} />
          <CeldaLinea prob={l.under} cuota={l.cuota_under} color={color} />
        </div>
      ))}
    </div>
  );
}

export function PanelDebate({ msg }: { msg: ChatMessage }) {
  if (!msg.debate || !msg.data) return null;
  const { debate, data } = msg;
  const tieneContexto = Boolean(debate.analisis_estadistico || debate.analisis_tactico || debate.analisis_betting);
  const noFiable = data.estimacion_fiable === false;

  return (
    <div style={{ width: "100%", maxWidth: 820, animation: "fadeIn 0.4s ease-out", marginTop: 6 }}>
      {!noFiable && data.prob_local != null && <PredCard data={data} />}
      {noFiable && (
        <div role="alert" style={{ background: "#2a1212", border: "1px solid #7f1d1d", color: "#fca5a5", borderRadius: 12, padding: "10px 14px", fontSize: 13, marginBottom: 12, lineHeight: 1.5 }}>
          "No hay estadísticas verificadas suficientes para calcular probabilidades."
        </div>
      )}

      <div style={{ background: "#221a0225", border: "1px solid #854d0e55", borderLeft: "4px solid #fbbf24", borderRadius: "4px 12px 12px 4px", padding: 14 }}>
        <div style={{ fontSize: 11, color: "#fbbf24", fontWeight: 700, marginBottom: 6, letterSpacing: "0.5px" }}>
          Lectura del partido
        </div>
        <p style={{ margin: 0, fontSize: 14, lineHeight: 1.6, color: "#fde68a" }}>{msg.content}</p>
        {debate.apuesta_recomendada && debate.apuesta_recomendada !== "N/A" && (
          <p style={{ margin: "10px 0 0", fontSize: 13, color: "#fbbf24" }}>
            <strong>Mercado destacado</strong>  · {debate.apuesta_recomendada}
            {debate.confianza ? ` · Confianza ${debate.confianza.toLowerCase()}` : ""}
          </p>
        )}
        <p style={{ margin: "10px 0 0", fontSize: 11, color: "var(--sub)" }}>
          Las predicciones son estimaciones y no garantizan resultados
        </p>
      </div>
      {tieneContexto && <details className="method">
        <summary>Ver claves del encuentro</summary>
        {[debate.analisis_estadistico, debate.analisis_tactico, debate.analisis_betting, debate.punto_de_conflicto, debate.noticias_clave]
          .filter(Boolean).map((texto, i) => <p key={i}>{texto}</p>)}
      </details>}
    </div>
  );
}

// ─── Bubble Styles ────────────────────────────────────────
const BUBBLE_STYLE: Record<string, React.CSSProperties> = {
  user: { background: "var(--action)", color: "#fff", borderRadius: "18px 4px 18px 18px", alignSelf: "flex-end" },
  asistente: { background: "#1a2940", border: "0.5px solid var(--line)", borderRadius: "4px 18px 18px 18px", color: "#ececec" },
  system: { background: "transparent", color: "#ef4444", fontSize: 12, textAlign: "center", alignSelf: "center" },
};

// ─── Main Component ───────────────────────────────────────
function ChatPrediccion() {
  const chatEndRef = useRef<HTMLDivElement>(null);

  const [inputText, setInputText] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "init",
      role: "asistente",
      content:
        "¡Hola! Soy alegIA. Puedes preguntarme lo que quieras, o pedirme que analice un partido escribiendo algo como Barcelona vs Real Madrid o Argentina vs Francia.",
    },
  ]);
  const [isTyping, setIsTyping] = useState(false);
  const [typingText, setTypingText] = useState("");
  const [segundos, setSegundos] = useState(0);

  useEffect(() => {
    const log = chatEndRef.current?.parentElement;
    if (log) log.scrollTop = log.scrollHeight;
  }, [messages, isTyping]);

  // Contador real del tiempo transcurrido (sustituye a los retrasos artificiales de antes)
  useEffect(() => {
    if (!isTyping) {
      setSegundos(0);
      return;
    }
    const t = setInterval(() => setSegundos((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [isTyping]);

  const addMsg = (msg: Omit<ChatMessage, "id">) => setMessages((p) => [...p, { ...msg, id: generateId() }]);

  const procesarMensaje = async () => {
    const texto = inputText.trim();
    if (!texto || isTyping) return;
    setInputText("");
    addMsg({ role: "user", content: texto });
    setIsTyping(true);

    const partido = extraerPartido(texto);

    // ── Conversación general ─────────────────────────────
    if (!partido) {
      setTypingText("Escribiendo...");
      try {
        const json = await fetchJson("/chat_ia", { mensaje: texto }, TIMEOUT_CHAT_MS);
        if (json.error) throw new Error(json.error);
        addMsg({ role: "asistente", content: json.respuesta });
      } catch {
        addMsg({ role: "system", content: "El chat no está disponible en este momento. Inténtalo de nuevo." });
      } finally {
        setIsTyping(false);
      }
      return;
    }

    // ── Análisis de partido ──────────────────────────────
    setTypingText("Preparando el análisis del partido…");
    try {
      const json = await fetchJson(
        "/prediccion_debate",
        { local: partido.local, visitante: partido.visitante },
        TIMEOUT_DEBATE_MS,
      );

      if (json.error) {
        addMsg({ role: "asistente", content: `No pude calcular ese partido. El servidor dice: "${json.error}".` });
        return;
      }

      const debate: DebateAgentes = json.debate_agentes;
      addMsg({
        role: "panel_debate",
        content: debate.conclusion_comentarista,
        data: json.datos_matematicos as PrediccionMatematica,
        debate,
        modo: json.modo as "libre" | "matematico",
      });
    } catch (e) {
      const cortado = e instanceof DOMException && e.name === "AbortError";
      addMsg({
        role: "system",
        content: cortado
          ? "El análisis tardó demasiado y se canceló. Inténtalo de nuevo."
          : "Error de conexión con el servidor.",
      });
    } finally {
      setIsTyping(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", background: "var(--night)", fontFamily: "inherit", color: "#fff", width: "100%", height: "100%", minHeight: 0, overflow: "hidden" }}>
      <div
        role="log"
        aria-live="polite"
        style={{ flex: 1, padding: "24px 16px", display: "flex", flexDirection: "column", gap: 20, maxWidth: 1150, margin: "0 auto", width: "100%", overflowY: "auto", minHeight: 0 }}
      >
        {messages.map((msg) => {
          if (msg.role === "panel_debate" && msg.debate && msg.data) {
            return <PanelDebate key={msg.id} msg={msg} />;
          }

          const isUser = msg.role === "user";
          const isSystem = msg.role === "system";
          const bubbleStyle = BUBBLE_STYLE[msg.role] ?? {};
          return (
            <div key={msg.id} style={{ display: "flex", flexDirection: "column", alignItems: isUser ? "flex-end" : isSystem ? "center" : "flex-start" }}>
              <div style={{ display: "flex", gap: 10, alignItems: "flex-start", maxWidth: isUser ? "80%" : "85%" }}>
                {!isUser && !isSystem && (
                  <div style={{ width: 30, height: 30, borderRadius: "50%", background: "#1e1e2e", border: "0.5px solid #3a3a5a", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 14, flexShrink: 0, marginTop: 2 }}>
                    <Sparkles size={16} />
                  </div>
                )}
                <div style={{ padding: "12px 16px", fontSize: 14, lineHeight: 1.5, whiteSpace: "pre-wrap", ...bubbleStyle }}>
                  {msg.content}
                </div>
              </div>
            </div>
          );
        })}

        {isTyping && (
          <div style={{ display: "flex", alignItems: "center", gap: 10, animation: "fadeIn 0.2s ease-out" }}>
            <div style={{ width: 30, height: 30, borderRadius: "50%", background: "#1a2940", border: "0.5px solid var(--line)", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 13, flexShrink: 0 }}>
              ⚡
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, background: "#1a2940", border: "0.5px solid var(--line)", borderRadius: 16, padding: "10px 16px" }}>
              {[0, 200, 400].map((delay) => (
                <span
                  key={delay}
                  style={{ width: 5, height: 5, borderRadius: "50%", background: "var(--action)", display: "inline-block", animation: "pulse 1.2s infinite", animationDelay: `${delay}ms` }}
                />
              ))}
              <span style={{ fontSize: 12, color: "var(--sub)", marginLeft: 4, fontWeight: 500 }}>
                {typingText}
                {segundos >= 3 ? ` · ${segundos}s` : ""}
              </span>
            </div>
          </div>
        )}

        <div ref={chatEndRef} />
      </div>

      <div style={{ padding: 16, background: "var(--line)", borderTop: "0.5px solid var(--line)", display: "flex", gap: 12, alignItems: "center", maxWidth: 1150, margin: "0 auto", width: "100%", flexShrink: 0, borderRadius: "0 0 16px 16px" }}>
        <input
          type="text"
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
          onKeyDown={(e) => {
            // isComposing: no enviar mientras se compone un carácter con teclado IME / tildes muertas
            if (e.key === "Enter" && !e.nativeEvent.isComposing) procesarMensaje();
          }}
          placeholder="Ej: Barcelona vs Sevilla o Argentina vs Francia..."
          aria-label="Escribe un partido o una pregunta"
          maxLength={300}
          disabled={isTyping}
          style={{ flex: 1, padding: "12px 18px", background: "#1a2940", border: "0.5px solid var(--line)", borderRadius: 24, color: "#ececec", fontSize: 14, outline: "none", fontFamily: "inherit", opacity: isTyping ? 0.5 : 1 }}
        />
        <button
          onClick={procesarMensaje}
          disabled={isTyping || !inputText.trim()}
          aria-label="Enviar"
          style={{ width: 44, height: 44, borderRadius: "50%", background: isTyping || !inputText.trim() ? "var(--line)" : "var(--action)", border: "none", color: "#fff", cursor: isTyping || !inputText.trim() ? "not-allowed" : "pointer", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 16, transition: "background 0.15s", flexShrink: 0 }}
        >
          <Send size={18} />
        </button>
      </div>

      <style>{`
        @keyframes pulse {
          0%, 80%, 100% { opacity: 0.3; transform: scale(0.9); }
          40% { opacity: 1; transform: scale(1.1); }
        }
        @keyframes fadeIn {
          from { opacity: 0; transform: translateY(6px); }
          to { opacity: 1; transform: translateY(0); }
        }
      `}</style>
    </div>
  );
}


// ─── Pestaña "Por equipos": elige local y visitante de LaLiga ─────────────
const TITULOS_IDS_PRINCIPALES = new Set(["resultado", "goles"]);

function GrupoCard({ grupo, local, visitante }: { grupo: MercadoGrupo; local: string; visitante: string }) {
  const color = "var(--action)";
  return (
    <section
      aria-label={grupo.titulo}
      style={{ background: "var(--panel)", border: "1px solid var(--line)", borderTop: `3px solid ${color}`, borderRadius: 14, padding: 16, display: "flex", flexDirection: "column", gap: 10, minWidth: 0, boxSizing: "border-box", gridColumn: grupo.tipo === "lineas" ? "1 / -1" : undefined }}
    >
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700, color: "#fff" }}>{grupo.titulo}</h3>

      </div>

      {grupo.esperado && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 14, fontSize: 12, color: "#aaa" }}>
          <span>{local}: <strong style={{ color: teamColor(local) }}>{grupo.esperado.local.toFixed(2)}</strong></span>
          <span>{visitante}: <strong style={{ color: teamColor(visitante) }}>{grupo.esperado.visitante.toFixed(2)}</strong></span>
          <span>Total: <strong style={{ color: "#fff" }}>{grupo.esperado.total.toFixed(2)}</strong></span>
        </div>
      )}

      {grupo.tipo === "lineas" && grupo.series && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(260px, 100%), 1fr))", gap: 12 }}>
          {grupo.series.map((se) => (
            <TablaLineas key={se.ambito} serie={se} color={color} />
          ))}
        </div>
      )}

      {grupo.tipo === "lista" && grupo.items && (
        <div style={{ background: "var(--night)", border: "0.5px solid var(--line)", borderRadius: 10, overflow: "hidden" }}>
          {grupo.items.map((it) => (
            <FilaMercado key={it.nombre} item={it} color={color} />
          ))}
        </div>
      )}
    </section>
  );
}

function SelectorEquipo({
  etiqueta,
  valor,
  onChange,
  equipos,
  deshabilitado,
}: {
  etiqueta: string;
  valor: string;
  onChange: (v: string) => void;
  equipos: string[];
  deshabilitado?: string;
}) {

  const id = useId();
  const [texto, setTexto] = useState("");
  const opciones = equipos.filter(eq => eq !== deshabilitado && normalizar(eq).includes(normalizar(texto.trim())));
  return <div className="selector-equipo card">
    {valor && <TeamCircle name={valor} size={44} />}
    <div>
      <label htmlFor={id}>{etiqueta}</label>
      <input className="control" type="search" aria-label={"Buscar equipo " + etiqueta.toLowerCase()} value={texto}
        placeholder="Buscar equipo" onChange={e => { setTexto(e.target.value); onChange(""); }} />
      <select className="control" id={id} value={valor} onChange={e => { onChange(e.target.value); setTexto(""); }}>
        <option value="">{opciones.length ? "Elige un equipo" : "Sin coincidencias"}</option>
        {opciones.map(eq => <option key={eq} value={eq}>{eq}</option>)}
      </select>
    </div>
  </div>;
}

function PrediccionEquipos() {

  const consulta = useQuery({
    queryKey: ["equipos_liga"], queryFn: ({ signal }) => publico<{ equipos: string[] }>("/equipos_liga", signal),
    staleTime: 600000,
  });
  const equipos = consulta.data?.equipos ?? [];
  const [local, setLocal] = useState("");
  const [visitante, setVisitante] = useState("");
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState("");
  const [data, setData] = useState<PrediccionMatematica | null>(null);
  const [segundos, setSegundos] = useState(0);

  useEffect(() => {
    if (!cargando) {
      setSegundos(0);
      return;
    }
    const t = setInterval(() => setSegundos((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [cargando]);

  const puede = !!local && !!visitante && local !== visitante && !cargando;

  const predecir = async () => {
    if (!puede) return;
    setCargando(true);
    setError("");
    try {
      const json = await fetchJson("/prediccion_equipos", { local, visitante }, 90_000);
      if (json.error) throw new Error(json.error);
      setData(json.datos_matematicos as PrediccionMatematica);
    } catch (e) {
      setData(null);
      const cortado = e instanceof DOMException && e.name === "AbortError";
      setError(cortado ? "Tardó demasiado. Inténtalo de nuevo." : "No se pudo preparar el análisis. Inténtalo de nuevo.");
    } finally {
      setCargando(false);
    }
  };

  const intercambiar = () => {
    setLocal(visitante);
    setVisitante(local);
    setData(null);
  };

  const m = data?.mercados;
  const grupos = Array.isArray(m?.grupos) ? m!.grupos : [];
  const destacados = Array.isArray(m?.destacados) ? m!.destacados : [];
  const principales = grupos.filter((g) => TITULOS_IDS_PRINCIPALES.has(g.id));
  const resto = grupos.filter((g) => !TITULOS_IDS_PRINCIPALES.has(g.id));

  return (
    <div style={{ height: "100%", overflowY: "auto", background: "var(--night)", fontFamily: "inherit", color: "#fff" }}>
      <div style={{ maxWidth: 1150, margin: "0 auto", padding: "24px 16px 40px", display: "flex", flexDirection: "column", gap: 18 }}>
        <div>
          <div style={{ fontSize: 11, color: "var(--sub)", textTransform: "uppercase", letterSpacing: "1px", fontWeight: 600 }}>LaLiga</div>
          <h2 style={{ margin: "4px 0 0", fontSize: 22 }}>Elige los dos equipos</h2>
        </div>

        {consulta.error && (
          <div role="alert" style={{ background: "#2a1212", border: "1px solid #7f1d1d", color: "#fca5a5", borderRadius: 12, padding: "10px 14px", fontSize: 13 }}>
            No se pudo cargar la lista de equipos.{" "}
            <button type="button" onClick={() => consulta.refetch()} style={{ background: "none", border: "none", color: "#fff", textDecoration: "underline", cursor: "pointer", fontFamily: "inherit", fontSize: 13, padding: 0 }}>
              Reintentar
            </button>
          </div>
        )}

        <fieldset disabled={cargando} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
          <SelectorEquipo etiqueta="Local" valor={local} onChange={(v) => { setLocal(v); setData(null); }} equipos={equipos} deshabilitado={visitante} />
          <button
            type="button"
            onClick={intercambiar}
            disabled={cargando || (!local && !visitante)}
            aria-label="Intercambiar local y visitante"
            title="Intercambiar"
            className="btn secondary swap"
          >
            <ArrowRightLeft size={16} /> Intercambiar
          </button>
          <SelectorEquipo etiqueta="Visitante" valor={visitante} onChange={(v) => { setVisitante(v); setData(null); }} equipos={equipos} deshabilitado={local} />
        </fieldset>

        <button
          type="button"
          onClick={predecir}
          disabled={!puede}
          style={{ alignSelf: "flex-start", padding: "12px 26px", borderRadius: 24, border: "none", background: puede ? "var(--action)" : "var(--line)", color: "#fff", fontSize: 14, fontWeight: 700, fontFamily: "inherit", cursor: puede ? "pointer" : "not-allowed" }}
        >
          {cargando ? `Calculando…${segundos >= 3 ? ` ${segundos}s` : ""}` : "Analizar partido"}
        </button>

        {error && (
          <div role="alert" style={{ color: "#ef4444", fontSize: 13 }}>
            {error}
          </div>
        )}

        {data && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14, animation: "fadeIn 0.4s ease-out" }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(320px, 100%), 1fr))", gap: 14, alignItems: "stretch" }}>
              <PredCard data={data} />
              {destacados.length > 0 && (
                <section aria-label="Pron?sticos destacados" style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 14, padding: 16, boxSizing: "border-box" }}>
                  <h3 style={{ margin: "0 0 4px", fontSize: 15 }}>Pron?sticos destacados</h3>
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {destacados.map((d) => (
                      <div
                        key={`${d.grupo}-${d.nombre}`}
                        style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, background: "var(--line)", border: `1px solid var(--line)44`, borderRadius: 10, padding: "8px 12px" }}
                      >
                        <span style={{ fontSize: 12.5, color: "#e5e5e5", minWidth: 0 }}>
                          {d.nombre}
                          <span style={{ display: "block", fontSize: 10, color: "var(--sub)" }}>{d.grupo_titulo}</span>
                        </span>
                        <span style={{ flexShrink: 0, fontSize: 12.5 }}>
                          <strong>{pct(d.prob)}</strong> <span style={{ color: "var(--sub)" }}>@{cuotaTxt(d.cuota)}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(320px, 100%), 1fr))", gap: 14, alignItems: "start", gridAutoFlow: "dense" }}>
              {[...principales, ...resto].map((g) => (
                <GrupoCard key={g.id} grupo={g} local={data.equipo_local} visitante={data.equipo_visitante} />
              ))}
            </div>

            <p style={{ margin: 0, fontSize: 10.5, color: "var(--sub)" }}>
              Las predicciones son estimaciones y no garantizan resultados
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

type Pestana = Retorno["tab"];
interface Props {
  tab: Pestana;
  setTab: (t: Pestana) => void;
  seleccion?: Seleccion;
  seleccionar: (s?: Seleccion) => void;
}

const tabs = [
  { id: "envivo", label: "En vivo", Icon: Radio },
  { id: "proximos", label: "Próximos partidos", Icon: CalendarDays },
  { id: "chat", label: "Chat IA", Icon: MessagesSquare },
  { id: "equipos", label: "Por equipos", Icon: UsersRound },
] as const;

export default function Prediccion({ tab, setTab, seleccion, seleccionar }: Props) {
  const [filtros, cambiar] = useState<Filtros>({ ...inicio, ...seleccion?.vivo, dia: "vivo", elegido: seleccion?.id ?? null });
  const [chatVisitado, setChatVisitado] = useState(tab === "chat");
  useEffect(() => { if (tab === "chat") setChatVisitado(true); }, [tab]);
  const ir = (t: Pestana) => { seleccionar(undefined); setTab(t); };
  return <div className="shell prediction">
    <h1>Predicciones IA</h1>
    <div aria-label="Tipo de predicción" className="pred-tabs date-tabs">
      {tabs.map(({ id, label, Icon }) =>
        <button key={id} aria-pressed={tab === id} onClick={() => ir(id)}><Icon />{label}</button>)}
    </div>
    {tab === "proximos" && <Proximos seleccion={seleccion} seleccionar={seleccionar} irEnVivo={() => ir("envivo")} />}
    {tab === "envivo" && <Home soloVivo filtros={filtros} cambiar={cambiar}
      abrir={accion => seleccionar(accion.partido)} seleccion={seleccion} seleccionar={seleccionar} explorar={() => ir("proximos")} />}
    {(chatVisitado || tab === "chat") && <div hidden={tab !== "chat"} className="chat-view"><ChatPrediccion /></div>}
    {tab === "equipos" && <PrediccionEquipos />}
  </div>;
}
