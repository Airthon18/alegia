# Actualizar FastAPI en el servicio existente de Render

## Render Free con descarga privada desde Supabase

El commit \`b38641c\` reintrodujo scripts de arranque sin verificar e impide importar FastAPI por un error de indentación. Usa la revisión corregida para cualquier nuevo build.

El servicio Free instala los modelos durante el build desde el bucket privado `alegia-modelos`. Este modo se autentica con la clave de servicio del mismo Supabase del backend y no requiere renovar enlaces. El instalador valida el origen, rechaza redirecciones y comprueba el SHA-256 del ZIP, su estructura y las huellas de los activos antes de instalar. El entrenamiento y el historial prospectivo siguen en el equipo local. [Descargas privadas en Supabase](https://supabase.com/docs/guides/storage/serving/downloads#private-buckets) · [Render Free](https://render.com/docs/free)

| Ajuste en Render | Valor |
| --- | --- |
| Root Directory | Vacío, desde la raíz del repositorio |
| Runtime | Python |
| Start Command | `python -B backend/arrancar_render.py` |
| Health Check Path | `/health` |
| `PYTHON_VERSION` | Conserva `3.12.16` |
| `ALEGIA_RENDER_MODO` | `inferencia` |
| `ALEGIA_HOST_API` | `alegia.onrender.com` |
| `CORS_ORIGINS` | `https://alegia.site` |
| `ALEGIA_CICLO_AUTOARRANQUE` | `0` |
| **Agregar** `ALEGIA_MODELOS_OBJETO` | `render-free-619514843012e568.zip` |
| **Eliminar** `ALEGIA_MODELOS_URL` | La URL firmada y el nombre de objeto son alternativas exclusivas. |
| **Verificar** `ALEGIA_MODELOS_SHA256` | `619514843012e568c756e8f2ba975ebd943a2e5762d48cd1b0afe2e2b6ab9f17` |
| **Conservar** `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` | Origen HTTPS y clave de servicio existentes del proyecto, en la configuración privada de Render. |
| **Conservar** `FOOTYSTATS_API_KEY` | Clave existente para agenda y ligas. |

Deja `PORT` en manos de Render. Free no requiere `ALEGIA_RENDER_DISCO`. El modo autenticado está disponible en la revisión con este cambio. Las revisiones anteriores siguen utilizando su modo de URL firmada.

**Build Command**

```bash
python -m pip install -c backend/requirements-verificado.txt -r backend/requirements-render.txt && python -m pip check && python -B backend/paquete_inferencia.py instalar && python -B backend/arrancar_render.py --verificar
```

Con Auto-Deploy apagado, guarda la configuración con **Save only**. Cuando se autorice el despliegue, elige la revisión publicada que incluya el cambio. Comprueba en los logs las fases de descarga, validación del ZIP y comprobación de manifiestos. El resultado esperado es **39 activos instalados, 39 verificados y 0 rechazados**. Luego comprueba `/health`, `/api/ligas`, la agenda y una predicción con una cuenta autorizada. El backend distingue rechazos por credencial, acceso, objeto, cuota, redirección e integridad sin registrar claves ni URLs.

## Alternativa con disco persistente

La configuración siguiente corresponde al perfil persistente y al dominio personalizado previsto en esa configuración.

## Configuración del servicio

Configura estos valores solo cuando se autorice la actualización del servicio existente.

| Ajuste | Valor |
|---|---|
| Root Directory | Raíz del repositorio |
| Runtime | Python |
| Build Command | `python -m pip install -c backend/requirements-verificado.txt -r backend/requirements-render.txt && python -m pip check && python -c "import sklearn, xgboost, lightgbm, catboost"` |
| Start Command | `python -B backend/arrancar_render.py` |
| Health Check Path | `/health` |
| PYTHON_VERSION | `3.12.16` |
| ALEGIA_RENDER_DISCO | `/var/data` |
| ALEGIA_HOST_API | `api.alegia.site` |
| CORS_ORIGINS | `https://alegia.site` |
| ALEGIA_CICLO_AUTOARRANQUE | `0` durante aceptación, `1` cuando se autorice el ciclo periódico |

El perfil CPU usa `xgboost-cpu` 3.4.1. Mantiene la versión del módulo `xgboost` y evita instalar NCCL en Linux. PyPI ofrece wheels Linux x86-64 para la combinación revisada. La verificación de bibliotecas nativas y archivos joblib debe hacerse en el runtime real.

Render proporciona `PORT`. El proceso atiende en `0.0.0.0:$PORT` y usa un solo worker. Permite el dominio configurado y el hostname exacto de Render para sus comprobaciones. Limita `FORWARDED_ALLOW_IPS` a proxies de confianza si conoces y compruebas sus direcciones. El valor conservador del arranque confía solo en loopback y puede agrupar las IP públicas en la del proxy hasta verificar ese ajuste. Los límites por cuenta y por proveedor siguen activos. [Variables de Render](https://render.com/docs/environment-variables) · [Health checks](https://render.com/docs/health-checks)

Registra `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `FOOTYSTATS_API_KEY` y las claves opcionales en el gestor del servicio. Usa el Supabase que corresponde a la compilación y conserva los secretos existentes. FastAPI exige AAL2 y verificación de sesión administrativa. La RPC de sesión requiere la migración preparada, cuya aplicación sigue sujeta a autorización. Configura Google y las redirecciones de Supabase antes de la aceptación. Si la aplicación ya funciona en Render, conserva registro de los comandos, el despliegue anterior y las variables de configuración sin exportar sus valores privados.

## Disco y recuperación

Un disco persistente requiere un servicio compatible de pago en Render. Usa el disco existente si está disponible. Si falta el disco, detén la preparación para producción hasta que se apruebe una solución de persistencia. El arranque comprueba el punto de montaje en Render y se detiene si faltan los archivos esenciales. El build no usa ni restaura datos del disco. Usa una sola instancia porque el disco y SQLite deben permanecer juntos. [Discos persistentes](https://render.com/docs/disks)

1. Antes del cambio, conserva una copia privada y consistente de datos y modelos. Detén el ciclo anterior de forma cooperativa o usa el mecanismo de backup de SQLite. Confirma que el backend anterior puede restaurarse con su configuración.
2. Desde la instancia con acceso al disco, restaura `/var/data/modelos/` con sus manifiestos y versiones, `/var/data/footystats/` con el catálogo, las temporadas y `predicciones_reales.sqlite3`, y `/var/data/datos/laliga_es_final.csv`. Conserva también `pronosticos_previos.json` y `marcadores_confirmados.json` si existen en la caché. Copia el registro de artefactos adicionales a `/var/data/confianza/modelos_aprobados.json` y la base de contadores previa a `/var/data/rate/seguridad.sqlite3` si corresponden. Verifica propietario y accesos de escritura del usuario del servicio. Los secretos y datos se transfieren por canal privado, fuera de Git y `public_html`.
3. Ejecuta `python -B backend/arrancar_render.py --verificar` desde una shell con el disco montado. Comprueba que el recuento de versiones coincide con la copia respaldada. Los candidatos de procedencia no verificada se conservan como archivos de evidencia y quedan bloqueados por el inventario. Antes de aprobar el estado para Render, recupera una referencia en sombra de confianza o verifica la procedencia de los candidatos rechazados mediante un canal independiente. Esta comprobación no inicia Uvicorn ni llama a los proveedores. Después valida una carga real por liga con las bibliotecas del entorno Linux. Realiza un arranque de prueba con el ciclo apagado. Si alguna biblioteca nativa falla al importar, corrige el runtime Linux antes de activar la API.
4. Con el sitio y API listos, verifica `curl -fsS https://api.alegia.site/health` y el preflight desde `https://alegia.site`. Comprueba agenda, selector, pronóstico, historial, registro, Google, recuperación y administración MFA con cuentas autorizadas. Realiza lecturas mínimas de FootyStats y API-Football si están configuradas.
5. Con la aplicación aceptada, activa el ciclo desde el panel o configura `ALEGIA_CICLO_AUTOARRANQUE=1` para recuperarlo en los arranques del servicio. El ciclo comparte el disco y el candado con el panel. Un proceso separado de Render carecería de acceso al mismo disco. Evita ejecutar dos ciclos contra el mismo conjunto de proveedores y determina cuándo detener el ciclo local de Windows.
6. Antes de subir, ejecuta `python despliegue/hostinger/verificar_dist.py`. Sube a Hostinger el contenido de `dist`, incluido `.htaccess`, siguiendo la guía de Hostinger. Conserva un respaldo de la compilación publicada. Si falla la verificación en producción, restaura el frontend anterior y la revisión anterior del backend. Conserva la copia de datos más reciente y coordina cualquier restauración de SQLite antes de escribir encima del disco.

### Comprobación de CORS

```bash
curl -i -X OPTIONS https://api.alegia.site/chat_ia \
  -H 'Origin: https://alegia.site' \
  -H 'Access-Control-Request-Method: POST' \
  -H 'Access-Control-Request-Headers: authorization,content-type'
```

La respuesta al origen autorizado debe incluir `Access-Control-Allow-Origin: https://alegia.site`. Repite con `https://externo.invalid` y confirma la ausencia de esa cabecera. Desde Hostinger comprueba el certificado, la recarga de rutas SPA y la CSP. Las integraciones remotas requieren estos ensayos después de aprobar los cambios.
