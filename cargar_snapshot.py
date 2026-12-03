"""
cargar_snapshot.py — carga el snapshot de telemetria (datos/telemetria_snapshot.csv.gz) a PostGIS.

Reemplaza a etl_redis_a_postgis.py cuando NO se tienen credenciales de Redis: deja la misma
tabla `telemetria` (puntos en SRID 5361, indice GiST), asi consultas.py y analisis.ipynb corren igual.

Requisito: haber corrido antes `python cargar.py` (crea la extension postgis y las tablas del GTFS).

Uso:
    python cargar_snapshot.py
"""
import gzip
import os

import psycopg2

DB = dict(host="localhost", port=5432, dbname="transporte", user="pmd", password="pmd_pass")
ARCHIVO = os.path.join("datos", "telemetria_snapshot.csv.gz")

DDL = """
CREATE EXTENSION IF NOT EXISTS postgis;

DROP TABLE IF EXISTS telemetria;
CREATE TABLE telemetria (
    id        BIGSERIAL PRIMARY KEY,
    ruta      TEXT        NOT NULL,
    direction CHAR(1),
    plate     TEXT,
    bearing   REAL,
    ts        TIMESTAMPTZ NOT NULL,
    api_ts    TEXT,
    redis_id  TEXT        NOT NULL,
    geom      GEOMETRY(Point, 5361) NOT NULL,
    UNIQUE (ruta, redis_id)
);

CREATE TEMP TABLE telemetria_stg (
    ruta TEXT, direction TEXT, plate TEXT, bearing REAL, ts TIMESTAMPTZ,
    api_ts TEXT, redis_id TEXT, lon DOUBLE PRECISION, lat DOUBLE PRECISION
);
"""

COPY_SQL = "COPY telemetria_stg FROM STDIN WITH (FORMAT csv, HEADER true)"

INSERTAR = """
INSERT INTO telemetria (ruta, direction, plate, bearing, ts, api_ts, redis_id, geom)
SELECT ruta, direction, plate, bearing, ts, api_ts, redis_id,
       ST_Transform(ST_SetSRID(ST_MakePoint(lon, lat), 4326), 5361)
FROM telemetria_stg
ON CONFLICT (ruta, redis_id) DO NOTHING
"""

INDICES = """
CREATE INDEX idx_telemetria_geom ON telemetria USING GIST (geom);
CREATE INDEX idx_telemetria_ruta_dir ON telemetria (ruta, direction);
CREATE INDEX idx_telemetria_ts ON telemetria (ts);
ANALYZE telemetria;
"""


def main():
    if not os.path.exists(ARCHIVO):
        raise SystemExit(f"No existe {ARCHIVO}. Descargar/clonar el repo completo (incluye datos/).")

    with gzip.open(ARCHIVO, "rt", encoding="utf-8") as f:
        esperadas = sum(1 for _ in f) - 1
    print(f"Filas en el snapshot: {esperadas}")

    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute(DDL)

    print("Cargando (COPY) ...")
    with gzip.open(ARCHIVO, "rb") as f:
        cur.copy_expert(COPY_SQL, f)

    cur.execute(INSERTAR)
    cur.execute(INDICES)
    conn.commit()

    cur.execute("SELECT COUNT(*) FROM telemetria")
    total = cur.fetchone()[0]
    print(f"Filas en telemetria (PostGIS): {total}")
    if total != esperadas:
        raise SystemExit("ERROR: las filas cargadas no coinciden con el snapshot")

    cur.execute("SELECT Find_SRID('public', 'telemetria', 'geom')")
    srid = cur.fetchone()[0]
    if srid != 5361:
        raise SystemExit(f"ERROR: SRID inesperado {srid}")
    print("CARGA OK (SRID 5361, indices GiST creados)")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
