import { createServer } from "vite";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Entorno exclusivo de Playwright. Las peticiones de Supabase se interceptan en el navegador.
const server = await createServer({
  mode: "test",
  envDir: false,
  cacheDir: join(tmpdir(), "alegia-vite-e2e"),
  define: {
    "import.meta.env.VITE_API_URL": JSON.stringify("http://127.0.0.1:8002"),
    "import.meta.env.VITE_SUPABASE_URL": JSON.stringify("https://alegia.test"),
    "import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY": JSON.stringify("prueba-local"),
  },
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
});
await server.listen();
