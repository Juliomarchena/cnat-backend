# CHANGELOG — cnat-backend
**Repositorio:** github.com/Juliomarchena/cnat-backend  
**URL producción:** https://cnat-backend-1.onrender.com  
**Stack:** FastAPI + Python + Supabase + Render (Docker)

---

## [v2.11.0] — 23/12/2026 · El registro de desbordes se llena solo
- `noticias_desbordes.py` v1.0: dos veces al día lee la prensa peruana y anota un desborde cuando dos medios distintos lo cuentan. Nadie tiene que confirmar.

## [v2.10.0] — 23/12/2026 · Los límites aprenden de los desbordes reales
- SQL `2026-12-23_registro_desbordes.sql`: tabla `desbordes` con los nueve episodios conocidos; solo un administrador activo registra o anula, y nada se borra.
- `olas_reentreno.py` v1.2: cada domingo ajusta los límites amarillo y rojo con ese registro, como mucho 3 cm por semana y solo si no empeoran.

## [v2.9.1] — 23/12/2026
- «¿Podría salirse el mar?» se calcula enseguida del pronóstico de olas; antes podía adelantarse tras un reinicio y quedar 15 minutos sin dato.

## [v2.9.0] — 23/12/2026 · ¿Podría salirse el mar?
- `desborde.py` v1.0: junta la marea alta, lo que el mar está por encima de ella (El Niño) y la ola larga; por puerto y día dice a qué hora podría salirse el mar.
- `modelo_marea.json`: marea de nueve puertos, ajustada con los mareógrafos de abril a diciembre de 2026.
- SQL `2026-12-23_mar_se_sale.sql`: columna `desborde` en `wave_estimates` y función `nivel_3_dias()`, solo para el servidor.
- No enciende la sirena ni manda avisos por Telegram.

## [v2.8.0] — 23/12/2026 · La ola larga y su efecto en la costa

### Agregado
- `olas_costa.py`: cuánto se agitará el agua en la costa frente a lo habitual, a 5 días, según los trenes de olas de la NOAA. Aprendió de ocho meses de mareógrafos por minuto en nueve puertos.
- El reentrenamiento semanal (v1.1) también aprende de los mareógrafos; los pide a `/api/olas/costa` con el pase firmado.
- `sql/2026-12-23_ola_larga.sql`: dos columnas nuevas y la función `agitacion_costa`. Va antes que el código.

---

## [v2.7.0] — 23/12/2026 · Pronóstico de oleaje calibrado con satélites

### Agregado
- `olas_modelo.py`, `olas_estimacion.py`: ola esperada por zona y tramo de 6 horas, hoy y 5 días. Parte de GFS-Wave (NOAA) y se corrige con olas medidas por diez satélites (Copernicus Marine).
- `olas_reentreno.py` y su trabajo semanal en GitHub Actions: suma las olas medidas, reentrena y reemplaza el modelo solo si acierta al menos igual. Los datos viven en la rama `datos-olas`.
- `pase_github.py`: el trabajo semanal se identifica con un pase firmado; no hay claves guardadas.
- `sql/2026-12-23_estimacion_oleaje.sql`: tablas `wave_estimates` y `wave_models`, sin acceso público. Va antes que el código.
- No toca la sirena ni Telegram. Si falla, la franja no se muestra y el resto sigue igual.

---

## [v2.6.11] — 23/12/2026 · Bot propio para los avisos

### Corregido
- Los avisos usan su propia clave, `OCEANWATCH_BOT_TOKEN`. `TELEGRAM_BOT_TOKEN` ya la usaba el lector del canal del IGP, y dos lectores con el mismo bot se quitan los mensajes.

---

## [v2.6.1] — 23/12/2026 · Avisos por Telegram

### Agregado
- `avisos_telegram.py` (v1.0): bot privado que avisa al celular de sismos fuertes (el criterio de la sirena), avisos de tsunami y su cancelación, avisos de oleaje de la DHN, nivel del mar sobre el límite y fuentes críticas (USGS, PTWC, IGP, mareógrafos) con más de una hora sin datos. Un aviso por evento, aunque el servidor se reinicie.
- Órdenes: /estado, /silenciar, /activar, /salir y /ayuda. Solo responde a quien se vinculó con el código.
- Variables nuevas: `TELEGRAM_BOT_TOKEN` (sin ella queda apagado) y `TELEGRAM_CODIGO` (8 caracteres o más).
- `sql/2026-12-23_telegram.sql`: dos tablas nuevas, sin acceso público.
- `tests/test_avisos_telegram.py`: pruebas con Telegram y base simulados.

### Corregido
- `fuentes_pacifico.py` (v1.1): los boletines del PTWC/NTWC se agrupan por evento. Antes una alarma ya cancelada por ellos podía seguir como vigente hasta 48 horas en ALERTAS.

---

## [v2.6.0] — 23/12/2026 · Más fuentes oficiales del Pacífico

### Agregado
- `fuentes_pacifico.py` (v1.0), cada 10 minutos. Sismos: Japón (JMA, M4 o más), Indonesia (BMKG, M5 o más) y Australia (Geoscience Australia, M4 o más en el Pacífico). Avisos de tsunami: Japón (JMA), Ecuador (INOCAR) y Colombia (DIMAR).
- De INOCAR y DIMAR se guardan los avisos con nivel de alerta y, de INOCAR, los informativos desde M5.5. Se descarta el cálculo automático del IGEPN lejos de Ecuador: el 20/11/2026 dio M7.5 en Ica cuando fue M6.7 en Junín.
- `tests/test_fuentes_pacifico.py`: prueba los lectores con respuestas reales del 23/12/2026.
- `sql/2026-12-23_fuentes.sql`: cambios de datos de la tabla `sources`.

### Modificado
- `/api/dashboard`: un solo registro por sismo aunque lo informen varias agencias (USGS, luego EMSC, luego las demás).
- `/api/dashboard`: `alerts` trae `vigente`; `active_alerts` cuenta solo avisos vigentes, no boletines informativos ni avisos ya cancelados.
- `/api/dashboard`: `sources` trae `en_linea`; `sources_online` cuenta solo las fuentes que trajeron datos dentro de su propio ritmo.
- Avisos de la DHN, mareógrafos, lista de IOC, olas de la NOAA e IGP actualizan su estado en `sources`.

### Corregido
- El nivel de los boletines del PTWC/NTWC se leía del título, que solo trae el lugar: todos quedaban como informativos. Ahora se lee de su categoría (Warning, Watch, Advisory, Threat).

### Descartado
- SNAM (Chile) e IGEPN (Ecuador) piden comprobar que el visitante es humano; KF FRC EGS (Rusia) no entrega sus datos fuera de su página; NASA NEO trata de asteroides.

---

## [v2.5.2] — 22/12/2026 · Reportes del IGP de la semana

### Agregado
- `/api/dashboard` devuelve `igp_semana`: los reportes del IGP de los últimos 7 días, para FEED SÍSMICO y el mapa. `igp_tweets` sigue igual.

---

## [v2.5.1] — 22/12/2026 · Avisos de oleaje completos

### Modificado
- `mar.py` (v1.11) — el detalle de cada zona del aviso de la DHN pasa de 400 a 1200 caracteres, para que el gráfico de OLEAJE reciba completos los avisos largos.

---

## [v2.5.0] — 22/12/2026 · Alerta del nivel del mar

### Agregado
- `mar.py` (v1.1): evalúa cada 5 minutos el nivel del mar de 10 puertos y guarda cada alerta en `sea_level_alerts`. Límite: 45 cm sobre el máximo habitual de cada puerto (percentil 99, agosto 2025 – febrero 2026). Talara e Isla Hormiga quedan fuera por calidad del sensor.
- `/api/dashboard` incluye `mar`: puertos, alertas, aviso vigente de la DHN y olas de la NOAA.
- Validación: Callao, 24/11/2026: 54 cm sobre lo normal en CNAT frente a 51,1 cm informados por la DHN.

---

## [v2.4.0] — 22/12/2026 · Estado del mar

### Agregado
- `mar.py` (v1.0): lectura cada 30 minutos de los avisos especiales de la DHN (`dhn_avisos`), cada 6 horas de las olas del modelo WAVEWATCH III de la NOAA (`wave_forecast`) y descarga única del nivel del mar de enero de 2025 a abril de 2026 (`sea_level_reference`), para conocer lo normal sin El Niño.
- Tablas nuevas con lectura solo para usuarios autenticados. Ninguna tabla existente cambia.

---

## [v2.3.2] — 22/12/2026

### Modificado
- `igp_stream.py`: la consulta de tweets de @Sismos_Peru_IGP pasa de cada 5 minutos a cada 1 minuto, para que el aviso de sismo llegue antes. Verificado en la consola de X: 8.650 consultas en 30 días costaron US$ 0,57; se cobra por tweet entregado, no por consulta. Límite de X: 450 consultas cada 15 minutos.

---

## [v2.3.1] — 22/12/2026

### Corregido
- Resumen diario de noticias VIGÍA: el código usaba `claude-sonnet-4-20250514`, retirado por Anthropic el 15/06/2026. Pasa a `claude-sonnet-5-6` (configurable con la variable opcional `MODELO_RESUMEN`).
- La respuesta se lee por tipo de bloque, no por posición; una respuesta cortada o vacía ya no se guarda como resumen.
- El registro de errores incluye ahora el mensaje que devuelve la API de Claude.

---

## [v2.3.0] — 27/05/2026

### Agregado
- `igp_stream.py` — Módulo independiente Twitter Filtered Stream escuchando `@Sismos_Peru_IGP`. Parser regex para formato IGP/CENSIS. Guarda en tabla `igp_tweets`.
- `igp_web.py` — Scraper secuencial de eventos IGP por número `RS 2026-XXXX` en `ultimosismo.igp.gob.pe/evento/`. Detecta nuevos reportes automáticamente.
- `telegram_igp.py` — Scraper Bot API Telegram para `@sismos_peru_igp`. Bot creado: `@cnat_igp_monitor_bot`. ⚠️ No funcional — bot no puede leer canales de terceros.
- `main.py`: import `start_igp_stream`, `fetch_telegram_igp`, `fetch_igp_web`
- Scheduler: 2 jobs nuevos — `fetch_telegram_igp` (5min), `fetch_igp_web` (5min)
- `asyncio.create_task(start_igp_stream(supabase))` en lifespan
- `asyncio.sleep(15)` en `igp_stream.py` para evitar 429 en deploys
- Endpoint `GET /api/igp-tweets` — retorna últimos tweets IGP
- Endpoint `GET /api/telegram-igp` — dispara manualmente scraper Telegram
- Variable de entorno `TELEGRAM_BOT_TOKEN` en Render
- Variable de entorno `TWITTER_BEARER_TOKEN` regenerada (token nuevo 27/05/2026)

### Estado Twitter Stream
- ❌ **429 TooManyConnections persistente**. Causa: Render inicia nuevo proceso antes de cerrar el anterior. Tier pay-per-use permite solo 1 conexión simultánea.
- **Solución pendiente:** Reemplazar Stream por polling `GET /2/tweets/search/recent` cada 5min.

### Commits
| Commit | Descripción |
|--------|-------------|
| `a3bf533` | fix: indentacion lifespan y try igp_tweets - FASE 3 v2.3.0 |
| `8529fba` | feat: Telegram IGP scraper @sismos_peru_igp - FASE 3.1 |
| `4e741aa` | feat: IGP Web scraper oficial - ultimosismo.igp.gob.pe - FASE 3.2 |
| `ef50345` | fix: IGP Web scraper por evento individual RS 2026-XXXX |
| `3f1f91b` | fix: delay 15s en IGP stream para evitar 429 TooManyConnections |

---

## [v2.2.0] — 22/05/2026

### Agregado
- `ANTHROPIC_API_KEY` en variables de entorno Render
- `fetch_news_rss()` ampliado: BBC Mundo + NYT Español + Washington Post → `news_raw` + `news` legacy
- `generate_daily_news_summary()` — llama Claude API, genera resumen ejecutivo sísmico, guarda en `news_summaries`
- Scheduler diario: `generate_daily_news_summary()` a las 06:00 UTC (01:00 Lima)
- `GET /fetch-summary` — dispara manualmente el resumen VIGÍA
- `GET /api/news/raw` — artículos crudos con filtro por source_id
- `GET /api/news/summary/latest` — último resumen para ARIA/VIGÍA
- `/api/dashboard` actualizado: incluye `news_summary` en respuesta
- Prompt VIGÍA estricto: solo sismos/tsunamis/volcanes, máx 250 palabras, JSON estructurado

### Commits
| Commit | Descripción |
|--------|-------------|
| `2db1edd` | FASE 2: Escucha social - news_raw, news_summaries, NYT, WaPo, resumen Claude |
| `93209ba` | Fix: URL RSS NYT corregida |
| `006916d` | VIGÍA: prompt estricto - solo noticias sísmicas |
| `eeeb8e0` | Fix: corregir triple-quote duplicado en prompt VIGÍA |

---

## [v2.1.0] — 19-20/05/2026

### Agregado
- `dhn_classifier.py` — clasificador oficial DHN (INFORMACION / ALERTA / ALARMA / NO_APLICA)
- `build_earthquake_record()` — helper centralizado con clasificación DHN
- `GET /api/earthquakes/local` — sismos locales peruanos
- `GET /api/earthquakes/by-dhn-level/{level}` — filtro por nivel DHN
- Helper `apiFetch()` centralizado con JWT en frontend
- Corrección recursión RLS `cnat_users` con función `get_mi_role()` SECURITY DEFINER

### Commits
| Commit | Descripción |
|--------|-------------|
| múltiples | FASE 1: dhn_classifier, endpoints DHN, cron automático |

---

## Fuentes activas en producción

| Fuente | Estado | Notas |
|--------|--------|-------|
| USGS GeoJSON | ✅ | 315+ sismos/semana |
| PTWC Tsunami | ✅ | Alertas Pacífico |
| NDBC DART Boyas | ⚠️ | 3/7 activas. 4 con 404 |
| IRIS FDSN | ✅ | M4+ últimas 24h |
| Chile Alerta | ❌ | 302 redirect. API muerta |
| Sea Level UNESCO | ✅ | Legacy |
| IOC v2 API | ❌ | 401 Unauthorized. Key expirada |
| BBC Mundo RSS | ✅ | Noticias sísmicas |
| NYT Español RSS | ❌ | 404 permanente |
| Washington Post RSS | ✅ | 0 artículos relevantes actualmente |
| Twitter @Sismos_Peru_IGP | ❌ | 429 TooManyConnections |
| Telegram IGP | ❌ | 401 Unauthorized |
| IGP Web | ⚠️ | Conecta pero SPA React — HTML vacío |

---

## Pendientes prioritarios

1. 🔴 Reemplazar Twitter Stream → Polling `GET /2/tweets/search/recent` (20 min)
2. 🟢 Reuters América Latina RSS (30 min)
3. 🟢 CSN Chile API oficial `api.sismologia.cl` (30 min)
4. 🟢 NOAA Tsunami Watch RSS (30 min)
5. 🟡 IGP Web con Playwright headless (2 horas)
6. 🟡 BMKG Indonesia scraping (1 hora)
7. 🟡 JMA Japón API REST (1 hora)
8. 🟢 Verificar IDs NDBC actualizados (30 min)
9. 🟢 Renovar API key IOC mareógrafos (30 min)
