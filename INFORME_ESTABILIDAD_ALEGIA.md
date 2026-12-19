# Informe de estabilidad de alegIA

Actualizado el 27 de diciembre de 2026. Repositorio `Airthon18/alegia`. Rama de integración `integracion-alegia-produccion`.

## Estado

Los 21 conflictos originales se resolvieron en `57d9fe1`, con el respaldo local `28e004f` y `origin/main` en `3126b7a` como padres. La rama de origen `actualizar-partidos-en-vivo` sigue en `1ec1a75` con su trabajo local intacto. El árbol integrado conserva la agenda, predicciones, registro, recuperación, Google, historial, administración, MFA y los controles de consumo. Los datos y modelos permanecen en su almacenamiento local. La publicación en Git es independiente de la aceptación de un despliegue.

## Resolución de conflictos y procedencia

De las 122 rutas diferentes entre los commits de partida, 114 coincidían byte por byte al normalizar CRLF a LF. Se conservó LF donde correspondía. No se reescribieron de forma masiva los archivos.

| Conflicto | Resolución |
| --- | --- |
| `.gitignore` | Conservó las exclusiones locales y añadió las reglas útiles de main para ZIP y archivos auxiliares, junto con exclusiones de bases y artefactos privados. |
| `backend/app.py` | Conservó el arranque revisado de FastAPI y sus controles. Excluyó la importación y llamada del módulo de procedencia no verificada. |
| `backend/api_football.py` | Diferencia remota CRLF. Conservó caché, validación y límites de la versión comprobada. |
| `backend/db.py` | Diferencia remota CRLF. Conservó garantías de autenticación, roles y aislamiento del historial. |
| `backend/en_vivo.py` | Diferencia remota CRLF. Conservó la integración local. |
| `backend/estados_partido.py` | Diferencia remota CRLF. Conservó estados y fechas comprobados. |
| `backend/footystats.py` | Diferencia remota CRLF. Conservó normalización, caché y límites. |
| `backend/marcadores.py` | Diferencia remota CRLF. Conservó la confirmación de marcadores. |
| `backend/prediccion_fs.py` | Diferencia remota CRLF. Conservó selección por competición y datos verificables. |
| `backend/pronosticos_previos.py` | Diferencia remota CRLF. Conservó el almacenamiento y la fecha del pronóstico. |
| `backend/reloj.py` | Diferencia remota CRLF. Conservó la referencia horaria. |
| `backend/tests/harness_e2e.py` | Conservó los escenarios. Aisló configuración, cuota y SQLite temporal del arnés. |
| `backend/tests/test_en_vivo.py` | Diferencia remota CRLF. Conservó las pruebas existentes. |
| `backend/tests/test_vivo.py` | Diferencia remota CRLF. Conservó las pruebas existentes. |
| `backend/vinculos.py` | Diferencia remota CRLF. Conservó la correspondencia entre proveedores. |
| `backend/vivo_modelo.py` | Diferencia remota CRLF. Conservó la inferencia en vivo. |
| `src/components/AppLayout.tsx` | Diferencia remota CRLF. Conservó navegación y separación de administración. |
| `src/components/MasMercados.tsx` | Diferencia remota CRLF. Conservó los mercados existentes. |
| `src/lib/enVivo.test.ts` | Diferencia remota CRLF. Conservó las pruebas de hora y datos en vivo. |
| `src/lib/enVivo.ts` | Diferencia remota CRLF. Conservó la normalización y el reloj de Lima. |
| `src/pages/Prediccion.tsx` | Diferencia remota CRLF. Conservó el diseño y los flujos de predicción y retorno. |

Las ocho rutas con diferencias reales fueron `.gitignore`, `backend/app.py`, `backend/utils/__init__.py`, `backend/utils/session.py`, `backend/utils/transport.py`, `init`, `package.json` y `postcss.config.js`. La inspección estática de `backend/utils/session.py` detectó acceso a red, un archivo temporal y una llamada a subprocess dentro del flujo de arranque. No se estableció una procedencia confiable. Los otros dos módulos estaban vacíos y se excluyeron junto con ese módulo. Los scripts remotos `dev`, `build` y `build:dev` invocaban `init`. Este y la configuración PostCSS remota contenían indicios de ejecución dinámica. Se conservaron las versiones locales de los scripts npm y el PostCSS declarativo. Los objetos preexistentes permanecen en el historial; quedan excluidos del árbol ejecutable. La revisión fue estática y no confirma ejecución previa ni compromiso del equipo.

Los cambios de código de esta integración se limitan a exclusiones y aislamiento de pruebas. `backend/tests/test_seguridad.py` simula el reloj en la prueba de límites para evitar accesos externos. `backend/tests/harness_e2e.py` separa su base y configuración, y da margen al conjunto de navegadores que comparte loopback. Los controles de producción conservan sus límites. Los cambios previos en TypeScript, React, FastAPI, las migraciones y los archivos de despliegue se preservaron.

## Validación

| Comprobación | Resultado |
| --- | --- |
| `npm.cmd run typecheck` y `npm.cmd run lint` | Aprobadas. |
| `npm.cmd run test` | 33 pruebas de frontend en 3 archivos. |
| `npx.cmd --no-install playwright test --reporter=list` | 18 recorridos en Chrome, con autenticación y proveedores simulados, más lectura de los modelos aprobados. La primera ejecución reveló una base de pruebas fuera del directorio temporal y un límite de IP compartido por los casos. La repetición aprobó tras aislar el arnés. |
| `python -B -m unittest discover -s backend/tests` | 129 pruebas. Se usó `PYTHONPATH=backend`, dotenv deshabilitado y estado de prueba temporal. |
| Compilación de cada fuente Python en memoria y `python -m pip check` | Aprobadas. Sin `IndentationError`. |
| PostgreSQL en memoria | 10 comprobaciones de RLS, sesiones, MFA, rol y aislamiento entre identidades sintéticas. |
| Arranque de FastAPI TCP en loopback con estado temporal | GET y HEAD en `/health`, validación de Host y CORS para orígenes admitidos y rechazados. |
| `npm.cmd run build` y `python despliegue/hostinger/verificar_dist.py` | 19 archivos, incluidos `index.html`, assets y `.htaccess`. CSP y orígenes verificados; ninguna coincidencia con secretos privados locales. |
| Chrome sobre el paquete de producción, HTTPS simulado | `/`, `/proximos`, `/recuperar` y `/admin` montaron con la CSP prevista. |
| Dependencias Linux | 43 de 43 pins del perfil revisado con wheels Linux x86-64 compatibles con CPython 3.12 según metadatos públicos. Instalación y carga en Render quedan pendientes. |
| Artefactos y SQLite | 38 modelos activos y el general cargados; 35 sombras verificadas y 3 bloqueadas. SQLite pasó `quick_check` en solo lectura. |

Los tres candidatos bloqueados pertenecen a Colombia Categoria Primera A, Ecuador Primera Categoría Serie A y Europe UEFA Champions League. Los activos de esas ligas pasaron. Sus versiones en sombra necesitan evidencia independiente de procedencia o referencias verificadas antes de aceptar el disco. La lógica predictiva y los datos históricos se mantuvieron. La prueba de carga recorrió 38 activos en unos 2 segundos de CPU. En Windows se observaron 142,5 MiB residentes al importar y 153,5 MiB tras la carga; esas cifras no miden entrenamiento concurrente ni estiman el pico real de Linux. Los archivos locales inspeccionados suman unos 313 MiB de modelos y 19 MiB de caché. El disco debe contemplar también copias consistentes, crecimiento y archivos temporales.

## Entrega, respaldo y recuperación

La compilación y sus huellas están en el árbol de trabajo de integración. Git incluye la guía, los ejemplos y el verificador de Hostinger y Render. Mantiene fuera del índice los paquetes públicos compilados, la caché, SQLite, modelos y configuración privada. El respaldo de código previo se conserva en `%TEMP%\alegia-integracion-respaldo-1797653882554` con `fuentes.zip` y `manifest.json`. Se comprobó SHA-256 de cada archivo contra el manifiesto. Los commits y el worktree original permiten recuperar el código. Los modelos y los datos originales permanecen en sus directorios, fuera del respaldo Git. Antes de una futura migración de entorno, respalda SQLite con su API de backup y conserva la copia privada de modelos, catálogo, caché y registro de confianza.

**Hostinger.** Usa el artefacto tras aceptar el backend. Ejecuta `python despliegue/hostinger/verificar_dist.py`, respalda el sitio vigente y transfiere el contenido de `dist`, incluido `.htaccess`, a `public_html` en una ventana autorizada. Comprueba HTTPS, CSP, cabeceras y reescrituras SPA del servidor real. El paquete usa `https://api.alegia.site`. Si se confirma otro origen, por ejemplo el servicio `https://alegia.onrender.com`, recompila con `ALEGIA_API_ORIGEN_PRODUCCION` y el origen público de Supabase, genera el manifiesto correspondiente y repite las pruebas.

**Render.** El servicio existente debe seguir con Auto-Deploy apagado. El perfil comprobado localmente exige un disco real en `/var/data`. Render Free ofrece 512 MB y 0,1 CPU, suspende por inactividad y carece de disco persistente. Puede servir una demo compatible con estado efímero, pero el arranque de este proyecto exige el montaje y el ciclo necesita persistencia y continuidad. Un servicio existente con disco compatible u otro alojamiento con almacenamiento duradero permitiría mantener el comportamiento actual. Externalizar SQLite y modelos requeriría un proyecto de arquitectura separado. No se cambió el plan, el arranque ni la arquitectura. [Render Free](https://render.com/docs/free) · [Planes de cómputo](https://render.com/docs/compute-plans) · [Discos](https://render.com/docs/disks)

Tras autorizar y resolver la persistencia, usa `PYTHON_VERSION=3.12.16`, el origen admitido en `ALEGIA_HOST_API`, `CORS_ORIGINS=https://alegia.site`, `ALEGIA_RENDER_DISCO=/var/data`, `ALEGIA_CICLO_AUTOARRANQUE=0` y `/health`. Ejecuta desde la raíz:

```bash
python -m pip install -c backend/requirements-verificado.txt -r backend/requirements-render.txt && python -m pip check && python -c "import sklearn, xgboost, lightgbm, catboost"
python -B backend/arrancar_render.py --verificar
python -B backend/arrancar_render.py
```

El comando de verificación se ejecuta con el disco montado. El despliegue debe confirmar la instalación y el consumo en el runtime real. [Versión de Python en Render](https://render.com/docs/python-version) · [CPython 3.12.16](https://www.python.org/downloads/release/python-31216/)

Pendientes de producción: persistencia en Render, procedencia de las tres sombras, DNS y TLS para el origen elegido, reescrituras de Hostinger, Supabase Auth real con correo y Google, TOTP y RPC de sesión, permisos efectivos de la función Edge y lecturas mínimas de proveedores. La migración y cualquier activación del ciclo deben contar con autorización independiente. Ante fallos, recupera la compilación previa y una revisión de backend verificada, preservando la copia de datos más reciente. Las revisiones antiguas con scripts no verificados requieren revisión antes de considerarlas candidatas de recuperación.

## Publicación Git

La base revisada de main es `3126b7a`. El estado remoto final, el commit de entrega y el enlace del PR se registrarán tras comprobar GitHub.
