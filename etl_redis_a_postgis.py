"""
etl_redis_a_postgis.py — ETL que une las dos familias del proyecto:
lee la telemetria acumulada en Redis (Streams, Upstash) y la carga a PostGIS
como puntos geometricos en SRID 5361, lista para cruzarla con paraderos y rutas_trazado.

- Incremental: por cada stream recuerda el ultimo id cargado y solo trae lo nuevo.
- Idempotente: UNIQUE(ruta, redis_id) + ON CONFLICT DO NOTHING, se puede correr las veces que sea.
- Por lotes: XRANGE de 5.000 en 5.000 e insercion con execute_values (no fila por fila).
- Descarta pings invalidos (lat/lon vacios, 0 o fuera de la region del Gran Concepcion).

Uso (la URL va en variable de entorno, nunca en el codigo):
    export UPSTASH_REDIS_URL="rediss://default:<password>@<host>:6379"
    python etl_redis_a_postgis.py
"""
import os
from datetime import datetime, timezone

import psycopg2
from psycopg2.extras import execute_values
import redis

DB = dict(host="localhost", port=5432, dbname="transporte", user="pmd", password="pmd_pass")
REDIS_URL = os.environ.get("UPSTASH_REDIS_URL")
if not REDIS_URL:
    raise SystemExit("Falta la variable de entorno UPSTASH_REDIS_URL")

LOTE = 5000
# Caja aproximada del Gran Concepcion (descarta 0,0 y valores basura)
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = -37.4, -36.5, -73.5, -72.5

DDL = """
CREATE TABLE IF NOT EXISTS telemetria (
    id        BIGSERIAL PRIMARY KEY,
    ruta      TEXT        NOT NULL,
    direction CHAR(1),
    plate     TEXT,
    bearing   REAL,
    ts        TIMESTAMPTZ NOT NULL,          -- instante de captura (del id del stream)
    api_ts    TEXT,                          -- timestamp crudo que entrego la API
    redis_id  TEXT        NOT NULL,
    geom      GEOMETRY(Point, 5361) NOT NULL,
    UNIQUE (ruta, redis_id)
);
CREATE INDEX IF NOT EXISTS idx_telemetria_geom ON telemetria USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_telemetria_ruta_dir ON telemetria (ruta, direction);
CREATE INDEX IF NOT EXISTS idx_telemetria_ts ON telemetria (ts);
"""

# Los puntos se insertan en 4326 (lon,lat) y PostGIS los transforma a 5361 al cargar
INSERT = """
INSERT INTO telemetria (ruta, direction, plate, bearing, ts, api_ts, redis_id, geom)
VALUES %s
ON CONFLICT (ruta, redis_id) DO NOTHING
"""
TEMPLATE = ("(%s, %s, %s, %s, to_timestamp(%s), %s, %s, "
            "ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 5361))")


def to_float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_evento(ruta, redis_id, f):
    lat, lon = to_float(f.get("lat")), to_float(f.get("lon"))
    if lat is None or lon is None:
        return None
    if not (LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX):
        return None
    epoch = int(redis_id.split("-")[0]) / 1000.0
    return (ruta, (f.get("direction") or None), f.get("plate") or None,
            to_float(f.get("bearing")), epoch, f.get("timestamp") or None,
            redis_id, lon, lat)


def main():
    r = redis.from_url(REDIS_URL, decode_responses=True)
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute(DDL)
    conn.commit()

    cur.execute("SELECT ruta, MAX(redis_id) FROM telemetria GROUP BY ruta")
    ultimo = dict(cur.fetchall())   # (comparacion de texto basta solo para reanudar; el UNIQUE protege duplicados)

    leidos = insertados = descartados = 0
    streams = sorted(r.scan_iter(match="telemetry:*", count=500))
    print(f"Streams encontrados: {len(streams)}")

    for key in streams:
        ruta = key.split(":", 1)[1]
        desde = ultimo.get(ruta, "-")
        while True:
            lote = r.xrange(key, min=desde, max="+", count=LOTE)
            if not lote:
                break
            filas = []
            for rid, campos in lote:
                leidos += 1
                fila = parse_evento(ruta, rid, campos)
                if fila is None:
                    descartados += 1
                else:
                    filas.append(fila)
            if filas:
                execute_values(cur, INSERT, filas, template=TEMPLATE, page_size=1000)
                insertados += len(filas)
            conn.commit()
            if len(lote) < LOTE:
                break
            # siguiente lote: despues del ultimo id leido (el id repetido lo ignora ON CONFLICT)
            desde = lote[-1][0]
        # fin del stream

    cur.execute("ANALYZE telemetria")
    conn.commit()
    cur.execute("SELECT COUNT(*) FROM telemetria")
    total = cur.fetchone()[0]
    print(f"Leidos de Redis: {leidos} | enviados a insertar: {insertados} | descartados (coords invalidas): {descartados}")
    print(f"Filas totales en telemetria (PostGIS): {total}")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
