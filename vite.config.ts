import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

function origenHttps(valor: string, nombre: string) {
  const url = new URL(valor);
  if (url.protocol !== "https:" || url.username || url.password || url.pathname !== "/" || url.search || url.hash ||
      !url.hostname.includes(".") || /(^localhost$|\.localhost$|^127\.|^0\.|^10\.|^192\.168\.|^172\.(1[6-9]|2[0-9]|3[01])\.)/.test(url.hostname))
    throw new Error(nombre+" requiere un origen HTTPS público");
  return url.origin;
}

function clavePublicable(clave: string) {
  if (/^sb_publishable_[A-Za-z0-9_-]+$/.test(clave)) return clave;
  try {
    if (clave.split(".").length===3 && JSON.parse(Buffer.from(clave.split(".")[1],"base64url").toString()).role==="anon") return clave;
  } catch { /* La compilación rechaza una clave que no puede clasificar. */ }
  throw new Error("Configura una clave publicable de Supabase para el frontend");
}

function despliegue(csp: string): Plugin {
  const fallback = csp.replace(/; frame-ancestors 'none'/,"");
  return {
    name:"alegia-hostinger",
    transformIndexHtml() {
      return [{tag:"meta",attrs:{"http-equiv":"Content-Security-Policy",content:fallback},injectTo:"head-prepend"}];
    },
    generateBundle() {
      this.emitFile({type:"asset",fileName:".htaccess",source:[
        "DirectoryIndex index.html",
        "<IfModule mod_headers.c>",
        `  Header always set Content-Security-Policy "${csp}"`,
        '  Header always set X-Frame-Options "DENY"',
        '  Header always set X-Content-Type-Options "nosniff"',
        '  Header always set Referrer-Policy "no-referrer"',
        '  Header always set Permissions-Policy "camera=(), microphone=(), geolocation=()"',
        '  <Files "index.html">',
        '    Header always set Cache-Control "no-cache"',
        "  </Files>",
        "</IfModule>",
        "<IfModule mod_rewrite.c>",
        "  RewriteEngine On",
        "  RewriteRule (^|/)\\.(?!well-known(/|$)) - [F,L]",
        "  RewriteRule ^assets/ - [L]",
        "  RewriteCond %{REQUEST_FILENAME} !-f",
        "  RewriteCond %{REQUEST_FILENAME} !-d",
        "  RewriteRule ^ index.html [L]",
        "</IfModule>",
        "",
      ].join("\n")});
    },
  };
}

export default defineConfig(({ mode, command, isPreview }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const produccion = command==="build" && mode!=="development" || isPreview;
  const api = produccion
    ? origenHttps(process.env.ALEGIA_API_ORIGEN_PRODUCCION ?? "https://api.alegia.site","API")
    : env.VITE_API_URL ?? "http://127.0.0.1:8001";
  const supabase = produccion ? origenHttps(env.VITE_SUPABASE_URL ?? "","Supabase") : env.VITE_SUPABASE_URL;
  const publicable = produccion ? clavePublicable(env.VITE_SUPABASE_PUBLISHABLE_KEY ?? "") : env.VITE_SUPABASE_PUBLISHABLE_KEY;
  const valores = { VITE_API_URL:api, VITE_SUPABASE_URL:supabase, VITE_SUPABASE_PUBLISHABLE_KEY:publicable };
  const csp = [
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https:", "font-src 'self' data:",
    `connect-src 'self' ${api} ${supabase}`, "object-src 'none'", "base-uri 'none'",
    "frame-ancestors 'none'", "form-action 'self'",
  ].join("; ");
  const headers = produccion ? {
    "Content-Security-Policy":csp, "X-Frame-Options":"DENY", "Referrer-Policy":"no-referrer",
    "X-Content-Type-Options":"nosniff",
  } : undefined;

  return {
    envPrefix: [],
    define: Object.fromEntries(Object.entries(valores).map(([key,value]) =>
      [`import.meta.env.${key}`, value === undefined ? "undefined" : JSON.stringify(value)],
    )),
    build: {
      rolldownOptions: {
        output: {
          codeSplitting: {
            groups: [
              { name:"react",test:/node_modules[\\/](react|react-dom|react-router|react-router-dom|scheduler)[\\/]/ },
              { name:"supabase",test:/node_modules[\\/]@supabase[\\/]/ },
            ],
          },
        },
      },
    },
    server: { host:"127.0.0.1",port:8080,hmr:{overlay:false} },
    preview: { host:"127.0.0.1",headers },
    plugins: [react(), ...(produccion ? [despliegue(csp)] : [])],
    resolve: {
      alias: { "@":resolve(import.meta.dirname,"./src") },
      dedupe: ["react","react-dom","react/jsx-runtime","react/jsx-dev-runtime"],
    },
  };
});
