import type { Page } from "@playwright/test";
import { expect, test as base } from "../playwright-fixture";

const api = "http://127.0.0.1:8002";
const usuario = {
  id: "11111111-1111-4111-8111-111111111111", email: "local@example.test",
  created_at: "2026-09-20T11:00:00Z", email_confirmed_at: "2026-09-20T11:00:00Z", user_metadata: { full_name: "Prueba" },
};
const sesion = { access_token: "sesion-de-prueba", refresh_token: "renovacion-de-prueba", expires_in: 3600, token_type: "bearer", user: usuario };
const predicciones = /\/prediccion(?:\?|$|-en-vivo|_)|\/pronostico(?:\?|$)|\/pronostico-previo|\/chat_ia|\/mis_predicciones/;
interface Registro {
  calculos: string[];
  permisos: string[];
  errores: string[];
}

const test = base.extend<{ registro: Registro }>({
  async registro({ page: _page }, entregar) {
    await entregar({ calculos: [], permisos: [], errores: [] });
  },
});

test.beforeEach(async ({ page, request, registro }) => {
  await request.get(api + "/__escenario/agenda?reiniciar=true");
  await request.get(api + "/__af/peru");
  page.on("pageerror", e => registro.errores.push(e.message));
  await page.route("**/*", async ruta => {
    const req = ruta.request();
    const url = new URL(req.url());
    if (/(?:checkout|stripe|payments?|pagos?|saldo|balance|creditos?|subscription|suscripcion)/i.test(url.pathname)) {
      registro.errores.push("Se solicitó un pago o cambio de saldo");
      return ruta.abort();
    }
    if (url.origin === api) {
      if (req.method() !== "GET" && !["/prediccion_debate", "/prediccion_equipos", "/chat_ia"].includes(url.pathname)) {
        registro.errores.push("Escritura inesperada en el backend");
        return ruta.abort();
      }
      if (predicciones.test(url.pathname + url.search)) {
        registro.calculos.push(url.pathname + url.search);
        registro.permisos.push(req.headers()["authorization"] ?? "");
      } else if (req.headers()["authorization"]) registro.errores.push("Token en petición pública");
      return ruta.continue();
    }
    if (url.hostname === "alegia.test") {
      if (url.pathname === "/auth/v1/authorize") {
        return ruta.fulfill({ status: 302, headers: {
          location: "http://127.0.0.1:5173/#access_token=sesion-de-prueba&refresh_token=renovacion-de-prueba&expires_in=3600&token_type=bearer",
        } });
      }
      if (url.pathname === "/auth/v1/user") return ruta.fulfill({ json: usuario });
      if (url.pathname === "/auth/v1/recover" && req.method() === "POST") return ruta.fulfill({ json: {} });
      if (url.pathname === "/auth/v1/logout") return ruta.fulfill({ status: 204 });
      if (url.pathname === "/auth/v1/signup") return ruta.fulfill({ json: { ...usuario, identities: [{ id: "local" }] } });
      if (url.pathname === "/auth/v1/resend") return ruta.fulfill({ json: {} });
      if (["/auth/v1/token", "/auth/v1/verify"].includes(url.pathname)) return ruta.fulfill({ json: sesion });
      if (url.pathname === "/rest/v1/rpc/has_role") return ruta.fulfill({ json: false });
      registro.errores.push("Petición de Supabase no esperada: " + url.pathname);
      return ruta.abort();
    }
    if (url.origin === "http://127.0.0.1:5173") return ruta.continue();
    registro.errores.push("Servicio externo no esperado: " + url.hostname);
    return ruta.abort();
  });
});

test.afterEach(async ({ registro }) => {
  expect(registro.errores).toEqual([]);
  expect(registro.permisos.every(s => s === "Bearer sesion-de-prueba")).toBeTruthy();
});

async function iniciar(page: Page) {
  await page.getByLabel("Correo electrónico").fill("local@example.test");
  await page.getByLabel("Contraseña").fill("prueba-local-123");
  await page.getByRole("dialog").getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page.locator('[aria-label="Menú de usuario"]')).toBeVisible();
}

test("el administrador inscribe TOTP antes de cargar el panel", async ({ page }) => {
  let verificado = false;
  let lecturasPrivadas = 0;
  const factor = "11111111-1111-4111-8111-111111111112";
  await page.route("**/rest/v1/rpc/has_role", r => r.fulfill({ json:true }));
  await page.route("**/auth/v1/factors**", async r => {
    const ruta = new URL(r.request().url()).pathname;
    if (ruta.endsWith("/challenge")) return r.fulfill({ json:{id:"reto-local"} });
    if (ruta.endsWith("/verify")) {
      expect(r.request().postDataJSON()).toEqual({challenge_id:"reto-local",code:"123456"});
      verificado = true;
      return r.fulfill({json:sesion});
    }
    expect(r.request().postDataJSON().factor_type).toBe("totp");
    return r.fulfill({json:{id:factor,type:"totp",totp:{qr_code:'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"/>'}}});
  });
  await page.route(url => url.origin===api &&
    (url.pathname.startsWith("/api/admin") || url.pathname==="/api/sesion/mfa-administrativa"), async r => {
    if (r.request().method()==="OPTIONS") return r.fulfill({status:204,headers:{
      "Access-Control-Allow-Origin":"http://127.0.0.1:5173",
      "Access-Control-Allow-Methods":"GET, OPTIONS",
      "Access-Control-Allow-Headers":"authorization",
    }});
    if (r.request().url().includes("/mfa-administrativa")) return r.fulfill({json:{aal2:verificado}});
    expect(verificado).toBe(true);
    lecturasPrivadas += 1;
    return r.fulfill({status:503,json:{detail:"Datos simulados sin informe administrativo."}});
  });
  await page.goto("/admin");
  await page.getByRole("button",{name:"Ya tengo cuenta"}).click();
  const acceso = page.getByRole("dialog",{name:"Iniciar sesión"});
  await acceso.getByLabel("Correo electrónico").fill("local@example.test");
  await acceso.getByLabel("Contraseña").fill("prueba-local-123");
  await acceso.getByRole("button",{name:"Iniciar sesión"}).click();
  await page.getByRole("button",{name:"Configurar autenticador"}).click();
  await expect(page.getByRole("img",{name:"Código QR para registrar el autenticador"})).toBeVisible();
  expect(lecturasPrivadas).toBe(0);
  await page.getByLabel("Código de seis dígitos").fill("123456");
  await page.getByRole("button",{name:"Verificar código"}).click();
  await expect.poll(()=>lecturasPrivadas).toBeGreaterThan(0);
  await expect(page.getByRole("button",{name:"Verificar código"})).toHaveCount(0);
});

test("recuperación de contraseña usa Supabase simulado y vuelve a la aplicación", async ({ page }) => {
  await page.goto("/cuenta");
  await page.getByRole("button", { name: "Ya tengo cuenta" }).click();
  await page.getByRole("button", { name: "Olvidé mi contraseña" }).click();
  await page.getByLabel("Correo electrónico").fill("local@example.test");
  const peticion = page.waitForRequest(req => new URL(req.url()).pathname === "/auth/v1/recover");
  await page.getByRole("button", { name: "Enviar enlace" }).click();
  expect((await peticion).postDataJSON().email).toBe("local@example.test");
  await expect(page.getByRole("status").filter({ hasText: "recibirás el enlace" })).toBeVisible();

  await page.goto("/recuperar#access_token=sesion-de-prueba&refresh_token=renovacion-de-prueba&expires_in=3600&token_type=bearer&type=recovery");
  await page.getByLabel("Nueva contraseña").fill("prueba-nueva-123");
  await page.getByLabel("Confirma la contraseña").fill("prueba-nueva-123");
  const actualizacion = page.waitForRequest(req => new URL(req.url()).pathname === "/auth/v1/user" && req.method() === "PUT");
  await page.getByRole("button", { name: "Guardar contraseña" }).click();
  expect((await actualizacion).postDataJSON().password).toBe("prueba-nueva-123");
  await expect(page.getByRole("status").filter({ hasText: "Contraseña actualizada" })).toBeVisible();
});

async function sinDesborde(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  expect(await page.locator('[role="dialog"]').evaluateAll(items => items.every(d => d.scrollWidth <= d.clientWidth + 1))).toBe(true);
}

for (const width of [360, 390, 768, 1440]) {
  test("recorrido público y análisis confirmado · " + width, async ({ page, registro }, testInfo) => {
    const captura = async (nombre: string) => {
      await sinDesborde(page);
      await expect.poll(() => page.locator("button:visible, input:visible, select:visible, summary:visible").evaluateAll(
        elementos => elementos.flatMap(e => {
          const { width, height } = e.getBoundingClientRect();
          return width < 44 || height < 44 ? [{ nombre: e.getAttribute("aria-label") || e.textContent?.slice(0, 40), width, height }] : [];
        }),
      )).toEqual([]);
      if (![390, 1440].includes(width)) return;
      await page.screenshot({ path: testInfo.outputPath(nombre + "-" + (width === 390 ? "movil" : "escritorio") + ".png"), animations: "disabled" });
    };
    await page.setViewportSize({ width, height: width === 1440 ? 954 : 844 });
    await page.addInitScript(() => {
      localStorage.setItem("alegia_guest_mode", "true");
      localStorage.setItem("user", JSON.stringify({ id: "invitado" }));
    });
    await page.goto("/");
    await expect(page.locator("[data-partido-id='12']")).toBeVisible();
    await expect(partido(page, 11)).toContainText("Analizar en vivo");
    await expect(page.locator(".updated")).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await captura("inicio");
    await page.getByRole("button", { name: "Mañana" }).click();
    const busqueda = page.getByRole("searchbox", { name: "Buscar equipo o liga" });
    await busqueda.fill("alianza");
    await busqueda.fill("atletico de madrid");
    const fila = page.locator("[data-partido-id='23']");
    await expect(fila).toBeVisible();
    await busqueda.fill("la liga");
    const boton = fila.getByRole("button", { name: "Ver predicción" });
    await boton.click();
    await expect(page.getByRole("dialog")).toContainText("Atlético de Madrid");
    await expect(page.getByRole("dialog")).toContainText("Real Madrid");
    await captura("registro");
    await page.keyboard.press("Escape");
    await expect(boton).toBeFocused();
    await expect(busqueda).toHaveValue("la liga");
    expect(await page.evaluate(() => sessionStorage.getItem("alegia_prediccion_tab"))).toBeNull();
    await fila.locator(".fixture-main").click();
    await page.getByRole("button", { name: "X Empate" }).or(page.getByRole("button", { name: "XEmpate" })).first().click();
    const formularioRegistro = page.getByRole("dialog", { name: "Crear cuenta" });
    await formularioRegistro.getByRole("button", { name: "Ya tengo cuenta" }).click();
    await iniciar(page);
    await expect(page.locator(".game-dialog .pick-three [aria-pressed=true]")).toContainText("Empate");
    expect(registro.calculos).toEqual([]);
    await page.getByRole("button", { name: "Analizar partido" }).click();
    await expect(page.getByText("Probabilidad de resultado")).toBeVisible();
    expect(registro.calculos).toEqual(["/api/competiciones/17199/partidos/23/pronostico"]);
    await captura("prediccion");
    await expect(page.locator(".match-reading")).toBeVisible();
    await expect(page.getByText(/Entrenamiento antes de la prueba|Log loss|Poisson/i)).toHaveCount(0);
    await page.getByRole("button", { name: "Ver más mercados" }).click();
    await expect(page.getByText("Doble oportunidad")).toBeVisible();
    expect(registro.calculos).toHaveLength(2);
    await sinDesborde(page);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Menú de usuario" }).click();
    await page.getByRole("menuitem", { name: "Cerrar sesión" }).click();
    await expect(page.getByRole("button", { name: "Iniciar sesión" })).toBeVisible();
    await expect(page.getByText("Partidos de hoy")).toBeVisible();
    await page.locator("#planes").scrollIntoViewIfNeeded();
    await page.locator("#planes").evaluate(el => el.scrollIntoView());
    const antes = registro.calculos.length;
    if (width === 390 || width === 1440) {
      const clip = await page.locator("#planes").evaluate(el => {
        const rect = el.getBoundingClientRect();
        return { x: 0, y: rect.top + scrollY, width: document.documentElement.clientWidth, height: rect.height + 24 };
      });
      await page.screenshot({ fullPage: true, clip, path: testInfo.outputPath("planes-" + (width === 390 ? "movil" : "escritorio") + ".png"), animations: "disabled" });
    }
    await expect(page.locator("#planes article")).toHaveCount(3);
    for (const opcion of ["Ver Premium", "Ver paquete"]) {
      await page.getByRole("button", { name: opcion }).click();
      await expect(page.getByText("Los pagos aún no están habilitados")).toBeVisible();
      await page.getByRole("button", { name: "Volver", exact: true }).click();
    }
    expect(registro.calculos).toHaveLength(antes);
    await sinDesborde(page);
  });
}


const boton = (pagina: Page, name: string) => pagina.getByRole("button", { name, exact: true });
const partido = (pagina: Page, id: number) => pagina.locator("[data-partido-id='" + id + "']");

test("el menú del cliente separa los próximos partidos y reserva la administración", async ({ page, request, registro }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Principal" });
  await expect(nav.getByRole("button")).toHaveText(["Inicio", "Partidos en vivo", "Próximos partidos", "Predicciones IA", "Mi historial", "Planes", "Mi cuenta"]);
  await nav.getByRole("button", { name: "Próximos partidos" }).click();
  await expect(page).toHaveURL(/\/proximos$/);
  await page.getByRole("combobox", { name: "Competición", exact: true }).selectOption("17199");
  await partido(page, 23).locator(".fixture-main").click();
  const ficha = page.getByRole("dialog", { name: "Detalle del partido" });
  await expect(ficha).toContainText("Atlético de Madrid");
  await expect(page.getByRole("combobox", { name: "Temporada" })).toHaveCount(0);
  await ficha.getByRole("button", { name: "Ver predicción" }).click();
  await expect(page.getByRole("dialog", { name: "Crear cuenta" })).toBeVisible();
  expect(registro.calculos).toEqual([]);
  expect((await request.get(api + "/api/admin/ligas")).status()).toBe(401);
});

test("la consola administrativa abre por separado y solicita evaluaciones autenticadas", async ({ page }) => {
  await page.route("**/rest/v1/rpc/has_role", r => r.fulfill({ json: true }));
  let operacion = "";
  await page.route(url => url.origin === api && (url.pathname.startsWith("/api/admin") || url.pathname === "/api/sesion/mfa-administrativa"), async r => {
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers: {
      "Access-Control-Allow-Origin": "http://127.0.0.1:5173", "Access-Control-Allow-Methods": "GET, POST",
      "Access-Control-Allow-Headers": "authorization, content-type",
    } });
    expect(r.request().headers().authorization).toBe("Bearer sesion-de-prueba");
    const ruta = new URL(r.request().url()).pathname;
    if (ruta.endsWith("/mfa-administrativa")) return r.fulfill({ json: { aal2:true } });
    if (ruta.endsWith("/seguridad")) return r.fulfill({ json: {
      uso: { eventos:{}, dia_utc: 0 }, fuentes:{}, errores:[],
      modelos:{verificados:76,rechazados:0}, mfa:{nivel:"aal2",revocacion_estricta:true},
    } });
    if (ruta.endsWith("/seguimiento")) return r.fulfill({ json: {
      registradas: 0, evaluadas: 0, ligas: [], mercados: [], evolucion: {}, alertas: [], cuotas: null,
      ciclo: { estado: { activo: false }, configuracion: { intervalo: 3600, presupuesto: 6, presupuesto_diario: 36 } },
    } });
    if (ruta.endsWith("/ligas")) return r.fulfill({ json: {
      ligas: [{ pais: "Spain", nombre: "La Liga", temporada_reciente_id: 17199, temporadas: [{ id: 17199, etiqueta: "2026/27" }] }],
    } });
    if (ruta.endsWith("/modelos-liga/17199")) return r.fulfill({ json: {
      progreso: { estado: operacion === "entrenar_liga" ? "entrenada" : "pendiente", porcentaje: 100 },
      activo: operacion === "entrenar_liga" ? {
        version: "prueba", seleccion: "dixon_coles", partidos: 450, temporadas: [17199],
        desde_prueba: 1730000000, hasta_prueba: 1740000000,
        metricas: { dixon_coles: { log_loss: 0.98, brier: 0.59, aciertos_pct: 52, partidos: 100 } },
      } : null,
    } });
    if (ruta.endsWith("/pronosticos/23")) return r.fulfill({ json: { detalle: {
      partido: { local: "Atlético de Madrid", visitante: "Real Madrid" },
      resultado_1x2: { local: 0.35, empate: 0.25, visitante: 0.4 },
      mas_2_5: { si: 0.54 }, ambos_marcan: { si: 0.59 },
      mercados: { doble_oportunidad: { "1x": 0.6, "12": 0.75, x2: 0.65 },
        empate_no_apuesta: { local: 0.45, visitante: 0.55 }, goles_totales: [],
        goles_equipo: { local: [], visitante: [] }, porteria_cero: { local: 0.2, visitante: 0.3 },
        gana_por_2: { local: 0.1, visitante: 0.12 }, ambos_marcan_y_mas_2_5: 0.4, marcadores: [] },
      cuotas: { resultado_1x2: { local: 0.35, empate: 0.3, visitante: 0.35, margen: 0.1, cuotas: [2.65, 3, 2.65] } },
    } } });
    if (ruta.endsWith("/operaciones")) {
      const datos = r.request().postDataJSON();
      operacion = datos.accion;
      if (operacion === "entrenar_liga") expect(datos.temporada).toBe(17199);
      return r.fulfill({ status: 202, json: { operacion: { estado: "en_curso" } } });
    }
    return r.fulfill({ json: {
      usuarios: [], historial: [], proveedores: {}, ia: {}, errores: [],
      modelos: { activo: null, entrenamiento: { estado: "listo" }, evaluaciones: [] },
      operacion: operacion ? { estado: "listo", accion: operacion } : { estado: "sin_ejecutar" },
      lstm_disponible: false,
    } });
  });
  await page.goto("/admin");
  await boton(page, "Ya tengo cuenta").click();
  const acceso = page.getByRole("dialog", { name: "Iniciar sesión" });
  await acceso.getByLabel("Correo electrónico").fill("local@example.test");
  await acceso.getByLabel("Contraseña").fill("prueba-local-123");
  await acceso.getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page.getByRole("heading", { name: "Administración" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Principal" })).toHaveCount(0);
  await boton(page, "Evaluar modelos").click();
  await expect(page.getByRole("status", { name: "" }).filter({ hasText: "Operación evaluar" })).toBeVisible();
  expect(operacion).toBe("evaluar");
  await page.getByRole("combobox", { name: "Competición", exact: true }).selectOption("17199");
  await boton(page, "Entrenar competición").click();
  await expect(page.getByText("dixon_coles · Activo")).toBeVisible();
  await expect(page.getByText("52.0 %")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Motor predictivo avanzado" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Seguridad", exact:true })).toBeVisible();
  await expect(page.getByText("Artefactos verificados · 76 · Rechazados · 0")).toBeVisible();
  await expect(page.getByText("Aún faltan resultados confirmados para medir el rendimiento real.")).toBeVisible();
  await page.getByText("Aprendizaje continuo · Detenido").click();
  await expect(page.getByLabel("Intervalo en minutos")).toHaveValue("60");
  await page.getByLabel("ID de partido").fill("23");
  await boton(page, "Abrir pronóstico técnico guardado").click();
  await expect(page.getByText("Modelo frente a las cuotas del mercado")).toBeVisible();
  await boton(page, "Ir a alegIA").click();
  await expect(page.getByRole("button", { name: "Menú de usuario" })).toBeVisible();
});

test("enlace directo, registro, verificación y reenvío con historial insuficiente", async ({ page, registro }) => {
  await page.goto("/prediccion");
  await expect(page.locator("h1")).toContainText("Partidos de hoy");
  await expect(page.getByRole("dialog", { name: "Crear cuenta" })).toBeVisible();
  await boton(page, "Seguir explorando").click();
  await expect(page).toHaveURL("http://127.0.0.1:5173/");
  await boton(page, "Mañana").click();
  await partido(page, 22).getByText("Ver predicción").click();
  await page.getByLabel("Nombre", { exact: true }).fill("Prueba");
  await page.getByLabel("Correo electrónico").fill("local@example.test");
  await page.getByLabel("Contraseña").fill("prueba-local-123");
  await page.getByRole("dialog").getByRole("button", { name: "Crear cuenta" }).click();
  await boton(page, "Reenviar código").click();
  await expect(page.getByText("Revisa tu bandeja de entrada.")).toBeVisible();
  await page.getByLabel("Código de verificación").fill("123456");
  await boton(page, "Verificar código").click();
  await expect(boton(page, "Analizar partido")).toBeVisible();
  expect(registro.calculos).toEqual([]);
  await boton(page, "Analizar partido").click();
  await expect(page.getByText("Aún no hay datos suficientes para pronosticar este partido.")).toBeVisible();
  await boton(page, "Elegir otro encuentro").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("401 sin bucle, conserva la selección y vuelve a pedir confirmación", async ({ page }) => {
  let intentos = 0;
  await page.route("**/api/competiciones/*/partidos/*/pronostico", ruta => {
    if (++intentos > 1) return ruta.fallback();
    return ruta.fulfill({ status: 401, json: { detail: "Sesión vencida" } });
  });
  await page.goto("/");
  await boton(page, "Iniciar sesión").click();
  await iniciar(page);
  await partido(page, 12).getByText("Ver predicción").click();
  await page.getByRole("dialog").getByText("Ambos marcan").click();
  await boton(page, "Analizar partido").click();
  await expect(page.getByText(/Tu sesión venció/)).toBeVisible();
  await iniciar(page);
  await expect(page.locator(".game-dialog .pick-two [aria-pressed=true]")).toContainText("Ambos marcan");
  expect(intentos).toBe(1);
  await boton(page, "Analizar partido").click();
  await expect(page.getByText("Probabilidad de resultado")).toBeVisible();
  expect(intentos).toBe(2);
});

test("Google simulado, cambio de estado y consumo único del retorno", async ({ page, request, registro }) => {
  await page.goto("/");
  await boton(page, "Mañana").click();
  await page.getByRole("searchbox", { name: "Buscar equipo o liga" }).fill("la liga");
  await partido(page, 23).getByText("Ver predicción").click();
  await request.get(api + "/__escenario/agenda_final?reiniciar=true");
  await boton(page, "Continuar con Google").click();
  await expect(page.getByRole("dialog", { name: "Resultado final" })).toContainText("Atlético de Madrid");
  await expect(page.getByText("El partido terminó.")).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("alegia_prediccion_tab"))).toBeNull();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("searchbox", { name: "Buscar equipo o liga" })).toHaveValue("la liga");
  await page.reload();
  await expect(boton(page, "Menú de usuario")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(registro.calculos).toEqual([]);
});

test("medianoche en Lima mantiene el partido cruzado y su estimación en vivo", async ({ page, request, registro }) => {
  await request.get(api + "/__escenario/capturas?reiniciar=true&real=" + Date.parse("2026-11-20T04:59:57Z") / 1000);
  await request.get(api + "/__af/seattle_76");
  await page.goto("/");
  const seattle = partido(page, 8749311);
  await expect(seattle).toContainText("76'");
  await expect(page.locator(".date-line")).toContainText("19 de noviembre");
  await expect(partido(page, 8597530)).toHaveCount(0);
  await expect(page.locator(".date-line")).toContainText("20 de noviembre", { timeout: 7500 });
  await expect(partido(page, 8597530)).toHaveCount(1);
  await expect(seattle).toHaveCount(1);
  await expect(seattle).toContainText("76'");
  await seattle.getByText("Analizar en vivo").click();
  await boton(page, "Ya tengo cuenta").click();
  await iniciar(page);
  expect(registro.calculos).toEqual([]);
  await boton(page, "Analizar partido").click();
  await expect(page.getByRole("heading", { name: /Estimación en vivo/ })).toBeVisible({ timeout: 12000 });
  await expect(page.getByRole("heading", { name: "Pronóstico previo" })).toBeVisible();
  expect(registro.calculos).toEqual(["/api/partidos/8749311/prediccion-en-vivo"]);
});


test("filtros públicos rápidos, búsqueda sin resultados y finales ordenados", async ({ page, registro }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(partido(page, 12)).toBeVisible();
  await boton(page, "Filtros").click();
  const panel = page.getByRole("dialog");
  await panel.getByLabel("País").selectOption("Peru");
  await panel.getByRole("button", { name: /Liga 1/ }).click();
  await expect(partido(page, 12)).toBeVisible();
  await expect(partido(page, 15)).toHaveCount(0);
  await page.getByRole("searchbox").fill("zzz");
  await expect(page.getByText("Sin resultados para tu búsqueda")).toBeVisible();
  await boton(page, "Mañana").click();
  await boton(page, "Hoy").click();
  await boton(page, "Resultados recientes").click();
  await expect(page.locator(".fixture-main .home-side > span:first-child")).toHaveText(["Santos", "Independiente"]);
  await partido(page, 26).getByText("Ver resultado").click();
  await expect(panel).toContainText("Resultado final");
  await expect(panel.locator(".score b")).toHaveText(/2\s*.\s*2/);
  await page.keyboard.press("Escape");
  await sinDesborde(page);
  expect(registro.calculos).toEqual([]);
});

test("distingue límites, calendario de mañana pendiente y reintento público", async ({ page, registro }) => {
  await page.goto("/");
  await expect(partido(page, 12)).toBeVisible();
  let n = 0;
  await page.route("**/api/agenda?fecha=2026-11-20", async route => {
    n++;
    if (n === 1) return route.fulfill({ status: 429, json: { tipo: "limite" } });
    if (n === 2) {
      const response = await route.fetch();
      return route.fulfill({ response, json: { ...await response.json(), partidos: [] } });
    }
    return route.fallback();
  });
  await boton(page, "Mañana").click();
  await expect(page.getByText(/Límite de consultas/)).toBeVisible();
  await boton(page, "Reintentar").click();
  await expect(page.getByText(/El calendario de mañana aún no está disponible/)).toBeVisible();
  await boton(page, "Reintentar").click();
  await expect(partido(page, 23)).toBeVisible();
  expect(registro.calculos).toEqual([]);
});

test("próximos, competición, chat deportivo, LaLiga, cuenta y planes sin pagos", async ({ page, registro }) => {
  test.setTimeout(115000);
  await page.goto("/prediccion");
  await boton(page, "Ya tengo cuenta").click();
  await iniciar(page);
  await page.getByRole("searchbox", { name: "Buscar país o liga" }).fill("espana");
  await page.getByRole("combobox", { name: "Competición", exact: true }).selectOption("17199");
  await expect(page.getByRole("combobox", { name: "Temporada", exact: true })).toHaveCount(0);
  await page.locator('input[type="date"]').fill("2026-11-20");
  await page.getByRole("searchbox", { name: "Filtrar por equipo" }).fill("atletico");
  await expect(page.locator(".fixture")).toHaveCount(1);
  await partido(page, 23).getByText("Ver predicción").click();
  await expect(page.getByRole("dialog")).toContainText("15:00");
  await expect(boton(page, "Analizar partido")).toBeVisible();
  await page.keyboard.press("Escape");
  await boton(page, "Por equipos").click();
  await page.getByLabel("Buscar equipo local").fill("barc");
  const local = page.getByRole("combobox", { name: "Local", exact: true });
  const visita = page.getByRole("combobox", { name: "Visitante", exact: true });
  await local.selectOption({ label: "FC Barcelona" });
  await expect(visita.getByRole("option", { name: "FC Barcelona", exact: true })).toHaveCount(0);
  await visita.selectOption({ label: "Sevilla" });
  await boton(page, "Intercambiar local y visitante").click();
  await expect(local).toHaveValue("Sevilla");
  await expect(visita).toHaveValue("FC Barcelona");
  expect(registro.calculos).toEqual([]);
  await boton(page, "Analizar partido").click();
  await expect(page.getByText("marcador probable", { exact: true })).toBeVisible({ timeout: 90000 });
  await expect(page.getByText(/Validación temporal|Log loss|Poisson|Elo local/i)).toHaveCount(0);
  await sinDesborde(page);
  await page.setViewportSize({ width: 360, height: 844 });
  await sinDesborde(page);
  await boton(page, "Chat IA").click();
  const texto = page.getByLabel("Escribe un partido o una pregunta");
  await texto.fill("¿Cómo se mide el xG?");
  await boton(page, "Enviar").click();
  await expect(page.getByText("Respuesta local")).toBeVisible();
  await texto.fill("Argentina vs Francia");
  await boton(page, "Enviar").click();
  await expect(page.getByText("Análisis local")).toBeVisible();
  await page.getByText("Ver claves del encuentro").click();
  await expect(page.getByText("Prueba táctica")).toBeVisible();
  await boton(page, "Por equipos").click();
  await boton(page, "Chat IA").click();
  await expect(page.getByText("Respuesta local")).toBeVisible();
  await boton(page, "Menú de usuario").click();
  await expect(page.getByRole("menuitem", { name: "Administración" })).toHaveCount(0);
  await page.getByRole("menuitem", { name: "Mi historial" }).click();
  await expect(page.getByRole("heading", { name: "Mi historial" })).toBeVisible();
  await expect(page.getByText("Aún no tienes consultas guardadas.")).toBeVisible();
  const menu = page.getByRole("button", { name: "Menú de usuario" });
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await menu.press("Enter");
  await page.getByRole("menuitem", { name: "Mi cuenta" }).click();
  await expect(page.locator("#planes article")).toHaveCount(3);
  await boton(page, "Ver paquete").click();
  await boton(page, "Volver").click();
  await boton(page, "Explorar partidos").click();
  await expect(partido(page, 12)).toBeVisible();
  expect(registro.calculos.map(s => s.split("?")[0])).toEqual(["/prediccion_equipos", "/chat_ia", "/prediccion_debate", "/mis_predicciones"]);
});


test("el inicio se mantiene público durante la comprobación y descarta al usuario local inválido", async ({ page, registro }) => {
  const { promise: espera, resolve: responder } = Promise.withResolvers<void>();
  await page.addInitScript(s => localStorage.setItem("sb-alegia-auth-token", JSON.stringify(s)),
    { ...sesion, expires_at: Math.floor(Date.now() / 1000) + 3600 });
  await page.route("**/auth/v1/user", async ruta => {
    await espera;
    return ruta.fulfill({ status: 401, json: { code: "bad_jwt", message: "Invalid session" } });
  });
  await page.goto("/prediccion");
  try {
    await expect(partido(page, 12)).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(boton(page, "Menú de usuario")).toHaveCount(0);
    await expect(boton(page, "Iniciar sesión")).toHaveCount(0);
  } finally {
    responder();
  }
  await expect(page.getByRole("dialog", { name: "Crear cuenta" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(boton(page, "Iniciar sesión")).toBeVisible();
  expect(registro.calculos).toEqual([]);
});

test("posición, foco y mercado al volver de Google en móvil", async ({ page, registro }) => {
  await page.setViewportSize({ width: 360, height: 680 });
  await page.goto("/");
  const fila = partido(page, 20);
  await fila.evaluate(el => el.scrollIntoView({ block: "center" }));
  const posicion = await page.evaluate(() => window.scrollY);
  expect(posicion).toBeGreaterThan(150);
  await fila.getByText("Ver predicción").click();
  await boton(page, "Seguir explorando").click();
  await expect(fila.getByText("Ver predicción")).toBeFocused();
  expect(await page.evaluate(() => window.scrollY)).toBe(posicion);
  await fila.locator(".fixture-main").click();
  await page.getByRole("dialog").getByText("Más de 2,5 goles").click();
  await boton(page, "Continuar con Google").click();
  await expect(boton(page, "Analizar partido")).toBeVisible();
  await expect(page.locator(".game-dialog .pick-two [aria-pressed=true]")).toContainText("Más de 2,5");
  await page.keyboard.press("Escape");
  await expect(fila).toHaveClass(/selected/);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(posicion);
  expect(registro.calculos).toEqual([]);
});

test("la bienvenida abre el registro sin entregar ni descontar consultas", async ({ page, registro }) => {
  await page.goto("/");
  await boton(page, "Crear cuenta gratis").click();
  await expect(page.getByRole("dialog", { name: "Crear cuenta" })).toBeVisible();
  await boton(page, "Ya tengo cuenta").click();
  await iniciar(page);
  await expect(boton(page, "Explorar partidos")).toBeVisible();
  expect(registro.calculos).toEqual([]);
});
