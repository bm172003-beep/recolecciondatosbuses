"""
exportar_telemetria.py — saca un snapshot de la tabla `telemetria` (PostGIS) a un CSV comprimido.

Para qué sirve: la telemetria original vive en Redis (Upstash), que es privado (requiere
credenciales). Este snapshot permite que cualquiera reproduzca el analisis SIN credenciales:
se carga con cargar_snapshot.py.

Guarda lon/lat en WGS84 (EPSG:4326), asi el archivo no depende del SRID interno (5361).

Uso (con PostGIS arriba y la tabla telemetria ya cargada):
    python exportar_telemetria.py
Genera: datos/telemetria_snapshot.csv.gz
"""
import gzip
import os

import psycopg2

DB = dict(host="localhost", port=5432, dbname="transporte", user="pmd", password="pmd_pass")
SALIDA = os.path.join("datos", "telemetria_snapshot.csv.gz")

SQL = """
COPY (
    SELECT ruta, direction, plate, bearing, ts, api_ts, redis_id,
           ROUND(ST_X(ST_Transform(geom, 4326))::numeric, 7) AS lon,
           ROUND(ST_Y(ST_Transform(geom, 4326))::numeric, 7) AS lat
    FROM telemetria
    ORDER BY id
) TO STDOUT WITH (FORMAT csv, HEADER true)
"""


def main():
    os.makedirs("datos", exist_ok=True)
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM telemetria")
    esperadas = cur.fetchone()[0]
    print(f"Filas en telemetria: {esperadas}")
    if esperadas == 0:
        raise SystemExit("La tabla telemetria esta vacia: correr primero etl_redis_a_postgis.py")

    with gzip.open(SALIDA, "wb") as f:
        cur.copy_expert(SQL, f)
    cur.close()
    conn.close()

    # verificacion: contar lineas del archivo (menos el encabezado)
    with gzip.open(SALIDA, "rt", encoding="utf-8") as f:
        escritas = sum(1 for _ in f) - 1
    mb = os.path.getsize(SALIDA) / 1e6
    print(f"Escritas en {SALIDA}: {escritas} filas ({mb:.1f} MB)")
    if escritas != esperadas:
        raise SystemExit("ERROR: el numero de filas del archivo no coincide con la tabla")
    print("EXPORTACION OK")


if __name__ == "__main__":
    main()
