# Proyecto semestral PMD — Red de buses Gran Concepción

Procesamiento Masivo de Datos · USM 2026-2 · Prof. Diego Ramírez · Paralelo 701
Integrantes: Javier Fernández · Benjamín Medina

Pipeline que combina dos familias: **Geoespacial (PostGIS)** sobre el GTFS estático de la
red RED/TransApp del Gran Concepción, y **Streaming (Redis/Upstash)** sobre la telemetría en
vivo de la misma API. Un ETL lleva la telemetría de Redis a PostGIS y las consultas cruzan ambas.
Todo en **SRID 5361** (SIRGAS-Chile / UTM 19S), como pide el curso.

```
API TransApp ──► GitHub Actions (collect.py) ──► Redis Streams (Upstash)
                                                       │  etl_redis_a_postgis.py
GTFS estático (gtfs/*.csv) ── cargar.py ──────────────►▼
                                                   PostGIS (Docker, SRID 5361)
                                                       │  consultas.py · analisis.ipynb
```

## Resultados (corrida del 02/12/2026)

| Qué | Valor |
|---|---|
| Paraderos / trazados de ruta | 2.256 / 198 (18.959 puntos) |
| Pings GPS de telemetría en PostGIS | 440.802 (187 rutas, 1.856 buses, 28/08 → 02/12/2026) |
| Paraderos a ≤300 m de Plaza Independencia | 14 (EXPLAIN ANALYZE: Bitmap Index Scan en `idx_paraderos_geom`, 0,10 ms) |
| Join espacial paraderos × telemetría (≤30 m) | 192.734 cruces en ~329 ms con `idx_telemetria_geom` |
| Ruta con más pings fuera de su trazado (>50 m) | 63G Retorno: 30,4 % (196 de 645) |

El análisis completo y explicado está en **`analisis.ipynb`** (ya ejecutado, con sus salidas).

## Qué hay en esta carpeta

| Archivo | Qué hace |
|---|---|
| `docker-compose.yml` | Levanta PostGIS (Postgres 16 + PostGIS 3.4) |
| `gtfs/` | `stop.csv`, `route.csv`, `shape.csv` (GTFS estático, versionados) |
| `cargar.py` | Carga paraderos y trazados a PostGIS en 5361, con índices GiST + ANALYZE |
| `etl_redis_a_postgis.py` | ETL incremental e idempotente: Redis Streams → tabla `telemetria` (necesita credenciales) |
| `datos/telemetria_snapshot.csv.gz` | Snapshot de la telemetría (440.802 filas) para reproducir **sin credenciales** |
| `cargar_snapshot.py` | Carga el snapshot a `telemetria` (alternativa a `etl_redis_a_postgis.py`) |
| `exportar_telemetria.py` | Genera el snapshot desde PostGIS |
| `consultas.py` | Consultas espaciales + `EXPLAIN ANALYZE` |
| `generar_mapa.py` | Genera `mapa_interactivo.html`: red completa, ruta 63G con sus pings (verde/rojo según distancia al trazado) y top 10 paraderos |
| `analisis.ipynb` | Notebook explicado con todas las consultas y resultados |
| `collect.py` | Recolector de telemetría en vivo → Redis (modo bucle: un ciclo cada 10 min) |
| `.github/workflows/collect.yml` | Ejecuta `collect.py` en GitHub Actions (el cron lo relanza cada 6 h) |
| `rutas.txt` | Las 190 rutas reales, generadas desde `route.csv` — no editar a mano |
| `verificar_rutas.py` | Diagnóstico manual: qué rutas tienen buses activos ahora |
| `requirements.txt` | Dependencias de Python |
| `.env.example` | Plantilla de `UPSTASH_REDIS_URL` (no subir el `.env` real) |

## Reproducir (sin credenciales) — camino recomendado

Requisitos: Docker y Python 3.8+. Todo lo necesario está en el repositorio.

```bash
git clone https://github.com/bm172003-beep/recolecciondatosbuses.git
cd recolecciondatosbuses
pip install -r requirements.txt

docker compose up -d --wait     # 1. levanta PostGIS
python cargar.py                # 2. GTFS -> PostGIS. Debe terminar en VALIDACION OK
python cargar_snapshot.py       # 3. telemetria -> PostGIS. Debe terminar en CARGA OK
python consultas.py             # 4. consultas + EXPLAIN ANALYZE
jupyter notebook analisis.ipynb # 5. Kernel > Restart & Run All
python generar_mapa.py          # 6. (opcional) mapa interactivo -> mapa_interactivo.html
```

Resultado esperado: 2.256 paraderos, 198 trazados, 440.802 pings de telemetría.
(`python -m pip install ...` si `pip` está bloqueado por la política de la máquina en Windows.)

Consola SQL: `docker compose exec db psql -U pmd -d transporte`.
Apagar: `docker compose down` (conserva datos) · `docker compose down -v` (borra todo).

## Reproducir con datos en vivo (necesita Upstash)

1. Crear una base Redis gratis en https://upstash.com y copiar la URL (`rediss://...`).
2. Definir la variable de entorno (nunca escribirla en el código ni subirla al repo):
   - Linux/Mac: `export UPSTASH_REDIS_URL="rediss://default:...@....upstash.io:6379"`
   - Windows PowerShell: `$env:UPSTASH_REDIS_URL="rediss://default:...@....upstash.io:6379"`
3. Probar el recolector: `python collect.py` → imprime `Eventos insertados en este ciclo: N`
   (N > 0 en horario de operación; de madrugada casi no hay buses).
4. Automatizar: en GitHub, Settings → Secrets and variables → Actions → secret
   `UPSTASH_REDIS_URL`. El workflow `collect.yml` queda corriendo solo. Si GitHub muestra
   "This scheduled workflow is disabled" (repos sin actividad por 60 días), reactivarlo desde Actions.
5. Cargar a PostGIS: `python etl_redis_a_postgis.py` (puede repetirse; solo trae lo nuevo).
6. Regenerar el snapshot si se quiere versionar más datos: `python exportar_telemetria.py`.

## Fuentes

| Fuente | Qué es |
|---|---|
| GTFS estático RED/TransApp | `stop.csv` (2.256 paraderos), `route.csv` (190 rutas / 560 variantes), `shape.csv` (~19.000 puntos). Zona `f083f24e-7fee-4fdc-9520-dbbdae877f07` |
| API en vivo (no oficial) | `synoptic/machines`: posición, patente y rumbo de cada bus activo. Direcciones válidas: `I` (Ida) y `R` (Retorno) |

## Decisiones

- **SRID 5361** (métrico): todo se transforma desde 4326 al cargar; las distancias salen en metros.
- **`rutas_trazado` por `shape_id`**: una `LineString` por ruta+dirección, ordenando los puntos por `sequence`.
- **Telemetría**: el instante `ts` es el de captura (id del stream de Redis); el ETL descarta pings con
  coordenadas vacías o fuera del Gran Concepción. Clave única `(ruta, redis_id)` → carga idempotente.
- **Muestreo**: el cron de GitHub Actions es de mejor esfuerzo y dejó huecos de 5–9 h antes del
  20/11/2026; desde entonces el recolector hace su propio bucle de 10 min. Las consultas espaciales
  no dependen del intervalo entre pings; un análisis de tiempos de viaje sí lo requeriría.
- **Qué es un ping**: la posición actual de un bus en el instante de la consulta, no un evento de paradero:
  solo el 37,3 % de los pings cae a ≤30 m de un paradero. El 19,9 % de las lecturas (`plate`, `api_ts`) se repite
  (bus sin posición nueva entre capturas, o el mismo bus devuelto bajo varias rutas). No se sabe si `api_ts` es hora
  del GPS o del servidor (API no documentada).
- **Riesgo**: la API de telemetría no es oficial y puede cambiar; por eso el pipeline conserva todo en Redis y PostGIS.

## Qué no funcionó (y se corrigió)

- `collect.py` consultaba direcciones `["I", "V"]`; la API solo acepta `I` y `R`, así que la mitad de
  las llamadas nunca trajo datos. Corregido a `["I", "R"]`.
- Un `rutas.txt` generado por IA traía nombres de ruta que no existen en `route.csv` y omitía rutas
  reales. Se reemplazó por uno generado directo desde `route.csv` (190 líneas, verificado).
- No todas las rutas tienen trazado en ambos sentidos (p. ej. `12A` solo tiene Retorno): hay 198
  trazados para 190 rutas. Una consulta filtrando el sentido ausente devuelve 0 filas.
- "Fuera de trazado" (>50 m) no equivale a desvío: incluye cocheras, terminales y ruido GPS.
