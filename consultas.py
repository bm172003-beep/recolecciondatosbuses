"""
consultas.py — corre las consultas espaciales y muestra el plan (EXPLAIN ANALYZE)
de al menos una de ellas, como pide la pauta del curso.
"""
import psycopg2

DB = dict(host="localhost", port=5432, dbname="transporte", user="pmd", password="pmd_pass")

Q_CERCANOS = """
-- Paraderos a <=300 m de un punto (plaza de ejemplo en Concepcion), en SRID 5361 (metrico, sin ::geography)
SELECT stop_id, name, ROUND(ST_Distance(paraderos.geom, pt.geom)::numeric, 1) AS distancia_m
FROM paraderos, (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(-73.0503, -36.8270), 4326), 5361) AS geom) pt
WHERE ST_DWithin(paraderos.geom, pt.geom, 300)
ORDER BY distancia_m;
"""

Q_LARGO_RUTAS = """
-- Largo real (m) de cada trazado de ruta, ya en metros porque 5361 es metrico
SELECT route_name, direction, ROUND(ST_Length(geom)::numeric) AS largo_m
FROM rutas_trazado
ORDER BY largo_m DESC
LIMIT 10;
"""

Q_DESVIOS = """
-- Telemetria (Redis -> PostGIS) vs trazado: pings a mas de 50 m de su ruta+direccion
SELECT t.ruta, t.direction, COUNT(*) AS pings,
       COUNT(*) FILTER (WHERE d.dist > 50) AS fuera_de_ruta,
       ROUND(100.0 * COUNT(*) FILTER (WHERE d.dist > 50) / COUNT(*), 1) AS pct_fuera
FROM telemetria t
JOIN rutas_trazado r ON r.route_name = t.ruta AND r.direction = t.direction
CROSS JOIN LATERAL (SELECT ST_Distance(t.geom, r.geom) AS dist) d
GROUP BY t.ruta, t.direction
HAVING COUNT(*) >= 100
ORDER BY pct_fuera DESC
LIMIT 10;
"""

Q_TRAFICO = """
-- Paraderos con mas pings de buses a <=30 m (join espacial paraderos x telemetria)
SELECT p.stop_id, p.name, COUNT(*) AS pings_cercanos
FROM paraderos p JOIN telemetria t ON ST_DWithin(p.geom, t.geom, 30)
GROUP BY p.stop_id, p.name
ORDER BY pings_cercanos DESC
LIMIT 10;
"""

def main():
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()

    print("== Paraderos cercanos a un punto (<=300 m) ==")
    cur.execute(Q_CERCANOS)
    for row in cur.fetchall():
        print(row)

    print("\n== Top 10 rutas mas largas (m) ==")
    cur.execute(Q_LARGO_RUTAS)
    for row in cur.fetchall():
        print(row)

    print("\n== Plan de ejecucion (EXPLAIN ANALYZE) de la consulta de cercania ==")
    cur.execute("EXPLAIN ANALYZE " + Q_CERCANOS)
    for row in cur.fetchall():
        print(row[0])

    cur.execute("SELECT to_regclass('telemetria')")
    if cur.fetchone()[0] is None:
        print("\n(Tabla telemetria no existe: correr primero etl_redis_a_postgis.py)")
    else:
        print("\n== Telemetria x trazado: top 10 rutas con mas pings a >50 m ==")
        cur.execute(Q_DESVIOS)
        for row in cur.fetchall():
            print(row)
        print("\n== Top 10 paraderos con mas paso de buses (<=30 m) ==")
        cur.execute(Q_TRAFICO)
        for row in cur.fetchall():
            print(row)
        print("\n== EXPLAIN ANALYZE del join paraderos x telemetria ==")
        cur.execute("EXPLAIN ANALYZE " + Q_TRAFICO)
        for row in cur.fetchall():
            print(row[0])

    cur.close()
    conn.close()

if __name__ == "__main__":
    main()
