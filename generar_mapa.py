"""
generar_mapa.py — genera un mapa interactivo (HTML + Leaflet) de la red y de las rutas destacadas.

Muestra: selector de rutas (Top 10 con mas desvios + Top 6 con mas pings), trazado oficial,
pings GPS (verde: <=50 m del trazado, rojo: >50 m), Top 10 paraderos con mas paso de buses
y la red completa de 198 trazados (apagada por defecto para mayor claridad).

Uso (con PostGIS arriba y telemetria cargada):
    python generar_mapa.py            # abre por defecto en 63G R
    python generar_mapa.py B02 R      # abre por defecto en otra ruta y sentido
Genera: mapa_interactivo.html  (abrirlo con doble clic)
"""
import csv
import json
from pathlib import Path
import sys

import psycopg2

DB = dict(host="localhost", port=5432, dbname="transporte", user="pmd", password="pmd_pass")
SALIDA = "mapa_interactivo.html"
RUTA_CSV = Path("gtfs/route.csv")

LINEAS = {
    "02": "Hualpensán",
    "10": "Vía Láctea",
    "11": "Vía Futuro",
    "12": "Nueva Sotrapel",
    "13": "Vía Siglo XXI",
    "14": "Chiguayante Sur",
    "16": "Vía Universo",
    "17": "Expresos Chiguayante",
    "18": "Palomares",
    "20": "Nueva Llacolén",
    "21": "Rivier",
    "22": "San Pedro",
    "23": "San Pedro del Mar",
    "24": "San Remo",
    "30": "Ruta Las Playas",
    "31": "Ruta del Mar",
    "32": "Ruta del Mar",
    "40": "Las Golondrinas",
    "41": "Mini Verde",
    "42": "Mini Buses Hualpencillo",
    "43": "Flota Las Lilas",
    "44": "Flota Centauro",
    "50": "Campanil",
    "52": "Géminis Sur",
    "56": "Base Naval",
    "60": "Tucapel",
    "62": "Mi Expreso",
    "63": "Rengo Lientur",
    "65": "Cóndor",
    "70": "Las Bahías",
    "71": "Puchacay",
    "72": "Pedro de Valdivia",
    "80": "Las Galaxias",
    "81": "Vía del Sol",
    "90": "Nueva Sol Yet",
    "B02": "Biobus",
}

Q_RUTAS = """
SELECT route_name, direction, ST_AsGeoJSON(ST_Transform(geom, 4326), 5)
FROM rutas_trazado
"""

Q_STATS = """
SELECT t.ruta, t.direction,
       COUNT(*) AS total,
       COUNT(*) FILTER (WHERE ST_Distance(t.geom, r.geom) > 50) AS lejos
FROM telemetria t
JOIN rutas_trazado r ON r.route_name = t.ruta AND r.direction = t.direction
GROUP BY t.ruta, t.direction
HAVING COUNT(*) >= 200
"""

Q_PINGS = """
SELECT ROUND(ST_Y(ST_Transform(t.geom, 4326))::numeric, 6),
       ROUND(ST_X(ST_Transform(t.geom, 4326))::numeric, 6),
       ROUND(ST_Distance(t.geom, r.geom)::numeric, 1)
FROM telemetria t
JOIN rutas_trazado r ON r.route_name = t.ruta AND r.direction = t.direction
WHERE t.ruta = %s AND t.direction = %s
"""

Q_TOP = """
SELECT p.name,
       ROUND(ST_Y(ST_Transform(p.geom, 4326))::numeric, 6),
       ROUND(ST_X(ST_Transform(p.geom, 4326))::numeric, 6),
       COUNT(*) AS pings
FROM paraderos p JOIN telemetria t ON ST_DWithin(p.geom, t.geom, 30)
GROUP BY p.stop_id
ORDER BY pings DESC
LIMIT 10
"""

PLANTILLA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Red de buses Gran Concepcion - mapa interactivo</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
 html, body, #map { height: 100%; margin: 0; }
 .leg { background: #fff; padding: 12px 14px; font: 13px/1.55 Arial, sans-serif; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.18); max-width: 340px; }
 .leg select { width: 100%; margin: 6px 0 8px; padding: 5px 6px; font-size: 13px; border: 1px solid #cbd5e1; border-radius: 5px; }
 .dot { display: inline-block; width: 11px; height: 11px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }
 .stat { margin-bottom: 6px; color: #1e293b; }
</style></head><body>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
(() => {
const D = __DATOS__;
const map = L.map('map', {preferCanvas: true}).setView([-36.82, -73.05], 12);
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
  {maxZoom: 19, attribution: 'Tiles &copy; Esri'}).addTo(map);

const red = L.layerGroup(D.rutas.map(r =>
  L.geoJSON(r.g, {style: {color: '#64748B', weight: 1.2, opacity: 0.5}})
   .bindTooltip(r.label)
));

const trazadoLayer = L.layerGroup().addTo(map);
const okLayer = L.layerGroup().addTo(map);
const fueraLayer = L.layerGroup().addTo(map);

const topParaderos = L.layerGroup(D.top.map(t =>
  L.circleMarker([t[1], t[2]], {radius: 9, color: '#B45309', fillColor: '#F5A524', fillOpacity: 0.9, weight: 2})
   .bindPopup('<b>' + t[0] + '</b><br>' + t[3] + ' pings a 30 m o menos'))).addTo(map);

L.control.layers(null, {
  'Trazado oficial (ruta elegida)': trazadoLayer,
  'Pings a 50 m o menos del trazado': okLayer,
  'Pings a mas de 50 m del trazado': fueraLayer,
  'Top 10 paraderos con mas paso de buses': topParaderos,
  'Red completa (198 trazados)': red
}, {collapsed: false}).addTo(map);

let infoEl = null;

function mostrarRuta(clave) {
  const item = D.opciones[clave];
  if (!item) return;

  trazadoLayer.clearLayers();
  okLayer.clearLayers();
  fueraLayer.clearLayers();

  const linea = L.geoJSON(item.g, {style: {color: '#111827', weight: 5, opacity: 0.9}})
    .bindTooltip('Trazado oficial: ' + item.label);
  linea.addTo(trazadoLayer);

  const pings = item.pings;
  let lejos = 0;
  for (const p of pings) {
    if (p[2] <= 50) {
      L.circleMarker([p[0], p[1]], {radius: 4, color: '#0F766E', fillColor: '#0F766E', fillOpacity: 0.7, weight: 1})
        .bindTooltip(p[2] + ' m del trazado').addTo(okLayer);
    } else {
      lejos++;
      L.circleMarker([p[0], p[1]], {radius: 5, color: '#DC2626', fillColor: '#DC2626', fillOpacity: 0.8, weight: 1})
        .bindTooltip(p[2] + ' m del trazado').addTo(fueraLayer);
    }
  }

  const total = pings.length;
  const pct = total ? (100 * lejos / total).toFixed(1) : '0.0';
  if (infoEl) {
    infoEl.innerHTML = '<b>' + item.label + '</b><br>' +
      total + ' pings, <b>' + lejos + '</b> a mas de 50 m (<b>' + pct + ' %</b>)';
  }

  const b = linea.getBounds();
  if (b.isValid()) map.fitBounds(b.pad(0.12));
}

const leg = L.control({position: 'bottomleft'});
leg.onAdd = function () {
  const d = L.DomUtil.create('div', 'leg');
  L.DomEvent.disableClickPropagation(d);
  L.DomEvent.disableScrollPropagation(d);

  const optsHtml = D.orden.map(k => {
    const it = D.opciones[k];
    const sel = k === D.inicial ? ' selected' : '';
    return '<option value="' + k + '"' + sel + '>' + it.menu + '</option>';
  }).join('');

  d.innerHTML =
    '<label for="selRuta"><b>Seleccionar micro / ruta:</b></label>' +
    '<select id="selRuta">' + optsHtml + '</select>' +
    '<div id="infoRuta" class="stat"></div>' +
    '<span class="dot" style="background:#111827"></span>trazado oficial GTFS<br>' +
    '<span class="dot" style="background:#0F766E"></span>ping cerca del trazado (&le;50 m)<br>' +
    '<span class="dot" style="background:#DC2626"></span>ping fuera de trazado (&gt;50 m)<br>' +
    '<span class="dot" style="background:#F5A524"></span>top 10 paradero con mas paso';

  infoEl = d.querySelector('#infoRuta');
  d.querySelector('#selRuta').addEventListener('change', e => mostrarRuta(e.target.value));
  return d;
};
leg.addTo(map);

mostrarRuta(D.inicial);
})();
</script></body></html>
"""


def cargar_headsigns():
    headsigns = {}
    if not RUTA_CSV.exists():
        return headsigns
    with RUTA_CSV.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            k = (row.get("route_name", "").strip(), row.get("direction", "").strip())
            hs = row.get("headsign", "").strip()
            if k[0] and hs and k not in headsigns:
                headsigns[k] = hs
    return headsigns


def etiqueta_ruta(route_name, direction, headsigns):
    linea = LINEAS.get(route_name) or LINEAS.get(route_name[:2])
    destino = headsigns.get((route_name, direction), "")
    partes = [f"{route_name} ({direction})"]
    if linea:
        partes.append(linea)
    if destino:
        partes.append(destino)
    return " — ".join(partes[:2]) + (f" · {partes[2]}" if len(partes) == 3 else "")


def main():
    ruta_ini = sys.argv[1] if len(sys.argv) > 1 else "63G"
    sentido_ini = sys.argv[2] if len(sys.argv) > 2 else "R"
    clave_ini = f"{ruta_ini}|{sentido_ini}"

    headsigns = cargar_headsigns()

    conn = psycopg2.connect(**DB)
    cur = conn.cursor()

    cur.execute(Q_RUTAS)
    rutas_raw = cur.fetchall()
    geoms = {}
    rutas_json = []
    for n, d, g_str in rutas_raw:
        g = json.loads(g_str)
        geoms[(n, d)] = g
        rutas_json.append({"n": n, "d": d, "label": etiqueta_ruta(n, d, headsigns), "g": g})

    if (ruta_ini, sentido_ini) not in geoms:
        raise SystemExit(f"No existe trazado para la ruta {ruta_ini} sentido {sentido_ini}")

    cur.execute(Q_STATS)
    stats = cur.fetchall()

    # Seleccionar Top 10 por % desvio + Top 6 por volumen de pings + ruta inicial
    top_desvio = sorted(stats, key=lambda x: x[3] / x[2], reverse=True)[:10]
    top_volumen = sorted(stats, key=lambda x: x[2], reverse=True)[:6]

    elegidas = []
    vistas = set()

    def agregar(r, d, tag):
        if (r, d) in geoms and (r, d) not in vistas:
            vistas.add((r, d))
            elegidas.append((r, d, tag))

    for r, d, tot, lej in top_desvio:
        agregar(r, d, f"{100 * lej / tot:.1f}% desvío")
    for r, d, tot, lej in top_volumen:
        agregar(r, d, f"{tot} pings")
    agregar(ruta_ini, sentido_ini, "seleccionada")

    opciones = {}
    orden = []
    for r, d, tag in elegidas:
        cur.execute(Q_PINGS, (r, d))
        pings = [[float(a), float(b), float(c)] for a, b, c in cur.fetchall()]
        clave = f"{r}|{d}"
        lbl = etiqueta_ruta(r, d, headsigns)
        opciones[clave] = {
            "n": r,
            "d": d,
            "label": lbl,
            "menu": f"{lbl} ({tag})",
            "g": geoms[(r, d)],
            "pings": pings,
        }
        orden.append(clave)

    cur.execute(Q_TOP)
    top = [[n, float(a), float(b), int(c)] for n, a, b, c in cur.fetchall()]
    cur.close()
    conn.close()

    datos = {
        "rutas": rutas_json,
        "opciones": opciones,
        "orden": orden,
        "inicial": clave_ini,
        "top": top,
    }
    html = PLANTILLA.replace("__DATOS__", json.dumps(datos, ensure_ascii=False))
    with open(SALIDA, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Trazados: {len(rutas_json)} | Rutas en selector: {len(orden)} | Paraderos top: {len(top)}")
    print(f"MAPA OK -> {SALIDA} (abrir con doble clic; necesita internet para los mosaicos)")


if __name__ == "__main__":
    main()
