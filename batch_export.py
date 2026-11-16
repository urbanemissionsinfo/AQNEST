import os
import glob
import math
import fiona
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.mask import mask
import matplotlib.pyplot as plt
import contextily as cx
from weasyprint import HTML
from jinja2 import Template
from shapely.ops import unary_union

# Enable KML driver support in fiona/geopandas
fiona.drvsupport.supported_drivers['KML'] = 'rw'
fiona.drvsupport.supported_drivers['LIBKML'] = 'rw'

# ─── 1. HTML / CSS TEMPLATE (SINGLE-PAGE, UE BRAND) ──────────────────────
HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        @page {
            size: A4 portrait;
            margin: 0;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }

        :root {
            --bg:         #f5f6f4;
            --surface:    #ffffff;
            --border:     #dde0d8;
            --accent:     #164D12;
            --accent-mid: #2a7a24;
            --accent-lt:  #e8f2e7;
            --accent2:    #b84c00;
            --accent2-lt: #fdf0e8;
            --text:       #1a1e18;
            --muted:      #6b7268;
            --panel:      #f0f2ee;
        }

        html, body {
            width: 210mm;
            height: 297mm;
            font-family: 'Source Serif 4', 'Georgia', serif;
            color: var(--text);
            background: var(--surface);
        }

        body {
            display: flex;
            flex-direction: column;
        }

        /* ── MASTHEAD ─────────────────────────────────────────── */
        .masthead {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 9mm 12mm 5mm 12mm;
            border-bottom: 2.5px solid var(--accent);
            background: var(--bg);
            flex-shrink: 0;
        }
        .brand {
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .brand-logo {
            height: 64px; /* Adjust this value depending on your logo's proportions */
            width: auto;
            display: block;
        }
        .masthead-doc {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 9px;
            font-weight: 600;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: var(--muted);
            text-align: right;
        }

        /* ── TITLE BLOCK ──────────────────────────────────────── */
        .title-block {
            padding: 7mm 12mm 5mm 12mm;
            flex-shrink: 0;
        }
        .title-block h1 {
            font-size: 30px;
            font-weight: 700;
            color: var(--accent);
            letter-spacing: -0.5px;
            line-height: 1.05;
        }
        .title-block .subtitle {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 11.5px;
            font-weight: 500;
            color: var(--muted);
            margin-top: 4px;
            letter-spacing: 0.01em;
        }

        /* ── BODY ─────────────────────────────────────────────── */
        .body {
            flex: 1;
            display: flex;
            flex-direction: column;
            gap: 6mm;
            padding: 0 12mm;
        }

        .section-label {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 9.5px;
            font-weight: 700;
            color: var(--accent);
            text-transform: uppercase;
            letter-spacing: 0.09em;
            margin-bottom: 3mm;
            padding-bottom: 2mm;
            border-bottom: 1px solid var(--border);
        }

        /* ── MAP ──────────────────────────────────────────────── */
        .map-section {
            flex: 1;
            display: flex;
            flex-direction: column;
            min-height: 0;
        }
        .map-frame {
            flex: 1;
            border: 1px solid var(--border);
            border-radius: 6px;
            overflow: hidden;
            background: var(--panel);
            display: flex;
            align-items: center;
            justify-content: center;
        }
        .map-frame img {
            width: 100%;
            height: 100%;
            object-fit: contain;
            display: block;
        }

        /* ── STAT CARDS ───────────────────────────────────────── */
        .stats-grid {
            display: flex;
            gap: 5mm;
            flex-shrink: 0;
        }
        .stat-card {
            flex: 1;
            background: var(--panel);
            padding: 4mm 5mm;
            border-radius: 6px;
            border-left: 4px solid var(--accent);
        }
        .stat-card h3 {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 9px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: var(--muted);
            margin-bottom: 3px;
        }
        .stat-card .value {
            font-size: 26px;
            font-weight: 700;
            color: var(--text);
            line-height: 1.1;
        }
        .stat-card .subtext {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 9px;
            color: var(--muted);
            margin-top: 3px;
        }

        /* ── SCORE PANEL ──────────────────────────────────────── */
        .score-panel {
            background: {{ score_color }};
            color: #fff;
            border-radius: 8px;
            padding: 5mm 6mm;
            flex-shrink: 0;
            box-shadow: 0 3px 10px rgba(0,0,0,0.12);
        }
        .score-header {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            border-bottom: 1px solid rgba(255,255,255,0.3);
            padding-bottom: 3mm;
            margin-bottom: 4mm;
        }
        .score-header h2 {
            font-size: 20px;
            font-weight: 700;
        }
        .score-header .status {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 9.5px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            background: rgba(255,255,255,0.22);
            padding: 3px 10px;
            border-radius: 12px;
        }
        .sub-scores-grid {
            display: flex;
            gap: 4mm;
        }
        .sub-score-card {
            flex: 1;
            background: rgba(255,255,255,0.16);
            border-radius: 5px;
            padding: 3mm 3mm;
            text-align: center;
        }
        .sub-score-card .title {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 8.5px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            opacity: 0.92;
        }
        .sub-score-card .score {
            font-size: 19px;
            font-weight: 700;
            margin: 2px 0;
        }
        .sub-score-card .detail {
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 8.5px;
            opacity: 0.88;
        }

        /* ── NOTES STRIP ──────────────────────────────────────── */
        .notes-strip {
            display: flex;
            gap: 5mm;
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 8.5px;
            color: var(--muted);
            line-height: 1.5;
            flex-shrink: 0;
            padding-bottom: 2mm;
        }
        .notes-strip .note-col { flex: 1; }
        .notes-strip .note-col strong {
            display: block;
            color: var(--text);
            font-weight: 700;
            margin-bottom: 1mm;
        }

        /* ── FOOTER ───────────────────────────────────────────── */
        footer {
            flex-shrink: 0;
            padding: 4mm 12mm;
            border-top: 1.5px solid var(--border);
            background: var(--bg);
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-family: 'Inter', 'Helvetica Neue', sans-serif;
            font-size: 8px;
            color: var(--muted);
        }
        footer .footer-brand { font-weight: 700; color: var(--accent); }
        footer a { color: var(--muted); text-decoration: none; }
    </style>
</head>
<body>
    <div class="masthead">
        <div class="brand">
            <!-- Replace the src with the actual path to your logo file -->
            <img src="uelogo-removebg.png" alt="UrbanEmissions Logo" class="brand-logo">
        </div>
        <div class="masthead-doc">AQ-NEST &middot; Generated {{ gen_date }}</div>
    </div>

    <div class="title-block">
        <h1>{{ admin_name }}</h1>
        <div class="subtitle">Air Quality Network Evaluation &amp; Siting Tool</div>
    </div>

    <div class="body">
        <div class="map-section">
            <div class="section-label">Monitoring Network &amp; Coverage</div>
            <div class="map-frame">
                <img src="{{ map_path }}" alt="Map">
            </div>
        </div>

        <div class="stats-grid">
            <div class="stat-card">
                <h3>Population</h3>
                <div class="value">{{ total_pop }}</div>
                <div class="subtext">LandScan 2024</div>
            </div>
            <div class="stat-card">
                <h3>Required Monitors</h3>
                <div class="value">{{ required_monitors }}</div>
                <div class="subtext">CPCB Guidelines</div>
            </div>
            <div class="stat-card">
                <h3>Active Monitors</h3>
                <div class="value">{{ active_monitors }}</div>
                <div class="subtext">CPCB Network, Jul 2026</div>
            </div>
        </div>

        <div class="score-panel">
            <div class="score-header">
                <h2>Network Score: {{ total_score }} / 30</h2>
                <span class="status">{{ score_status }}</span>
            </div>
            <div class="sub-scores-grid">
                <div class="sub-score-card">
                    <div class="title">Population Represented</div>
                    <div class="score">{{ score_coverage }} / 10</div>
                    <div class="detail">{{ coverage_pct }}% Pop. Represented</div>
                </div>
                <div class="sub-score-card">
                    <div class="title">Avg. Distance</div>
                    <div class="score">{{ score_dist }} / 10</div>
                    <div class="detail">Avg {{ avg_dist }} km Inter-Station</div>
                </div>
                <div class="sub-score-card">
                    <div class="title">% Required monitors</div>
                    <div class="score">{{ score_req }} / 10</div>
                    <div class="detail">{{ active_monitors }} of {{ required_monitors }} Stations</div>
                </div>
            </div>
        </div>

        <div class="notes-strip">
            <div class="note-col">
                <strong>Coverage method</strong>
                Population represented is the LandScan population within a representativeness buffer (1&nbsp;km in dense areas, 2&nbsp;km elsewhere) around each active station, as a share of the shape's urban-weighted population.
            </div>
            <div class="note-col">
                <strong>Required monitors</strong>
                Estimated from gridded population (LandScan 2024) and an Urban Correction Factor reflecting spatial density, following CPCB siting norms.
            </div>
            <div class="note-col">
                <strong>Score bands</strong>
                22&ndash;30 Meets consistently &middot; 15&ndash;21 Meets minimum &middot;<br> 7&ndash;14 Below expectations &middot; 0&ndash;6 Fails minimum
            </div>
        </div>
    </div>

    <footer>
        <div><span class="footer-brand">Urban Emissions Info</span> &nbsp;&mdash;&nbsp; Air Quality Network Evaluation &amp; Siting Tool</div>
        <div>Map data &copy; OpenStreetMap contributors | urbanemissions.info</div>
    </footer>
</body>
</html>
"""

# ─── 2. HELPER FUNCTIONS ────────────────────────────────────────────────
# These are ported 1:1 from index.js so PDF numbers match the web tool.

def js_round(x):
    """Match JS Math.round (floor(x + 0.5)), not Python's banker's rounding."""
    return math.floor(x + 0.5)

def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

def calculate_ucf(pop_array, nodata):
    """Urban Correction Factor — matches computeUCFFromCellValues() in index.js."""
    valid_cells = pop_array[(pop_array > 0) & (pop_array != nodata)]
    if len(valid_cells) == 0:
        return 1.0

    avg_density = valid_cells.mean()
    hdf = (valid_cells > avg_density).sum() / len(valid_cells)
    uf = (valid_cells > 500).sum() / len(valid_cells)

    if uf == 0:
        return 1.0
    return 1 + (hdf / uf)

def calculate_weighted_population(pop_array, nodata):
    """Urban cells (>=500) count fully, rural cells (<500) count at 10% —
    matches computeWeightedPopulationFromRing() in index.js."""
    valid_cells = pop_array[(pop_array > 0) & (pop_array != nodata)]
    if len(valid_cells) == 0:
        return 0.0
    urban = valid_cells[valid_cells >= 500].sum()
    rural = valid_cells[valid_cells < 500].sum()
    return float(urban + 0.1 * rural)

def get_required_monitors(population, ucf):
    """Required 'spm' monitor count — matches numMonitorsCpcb('spm', ...) in
    index.js. NOTE: this sums cumulative tier contributions (not a single
    bracket formula) — that's how the JS reference does it."""
    num = [4]
    if population < 100000:
        return js_round(sum(num) * ucf)

    num.append(
        math.floor(4 + 0.6 * 900000 / 100000) + 1 if population > 1000000
        else math.floor(4 + 0.6 * (population - 100000) / 100000) + 1
    )
    num.append(
        math.floor(7.5 + 0.25 * 4000000 / 100000) + 1 if population > 5000000
        else math.floor(7.5 + 0.25 * (population - 1000000) / 100000) + 1
    )
    if population > 5000000:
        num.append(math.floor(12 + 0.16 * (population - 5000000) / 100000) + 1)

    base_count = sum(num)
    return js_round(base_count * ucf)

def get_population_at_point(src, full_array, lat, lon):
    """Nearest-pixel sample — matches getPopulationAtPoint() in index.js."""
    try:
        row, col = src.index(lon, lat)
    except Exception:
        return 0.0
    if row < 0 or row >= src.height or col < 0 or col >= src.width:
        return 0.0
    val = full_array[row, col]
    if val == src.nodata or val < 0:
        return 0.0
    return float(val)

def pixel_intersects_circle(pix_south, pix_north, pix_west, pix_east, pin_lat, pin_lon, radius_km):
    closest_lat = max(pix_south, min(pin_lat, pix_north))
    closest_lon = max(pix_west, min(pin_lon, pix_east))
    return haversine_km(pin_lat, pin_lon, closest_lat, closest_lon) <= radius_km

def circles_population(src, full_array, pins_latlon):
    """Population within the union of dynamic-radius circles around each
    monitor (1km where local pop density > 8000, else 2km) — matches
    circlesPopulation() in index.js."""
    if not pins_latlon:
        return 0.0

    pin_data = []
    for lat, lon in pins_latlon:
        local_pop = get_population_at_point(src, full_array, lat, lon)
        radius = 1.0 if local_pop > 8000 else 2.0
        pin_data.append((lat, lon, radius))

    lats = [p[0] for p in pin_data]
    lons = [p[1] for p in pin_data]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)

    max_radius_km = 2.0
    dlat = max_radius_km / 111.0
    dlon = max_radius_km / (111.0 * math.cos(math.radians((min_lat + max_lat) / 2)))
    south, north = min_lat - dlat, max_lat + dlat
    west, east = min_lon - dlon, max_lon + dlon

    row_a, col_a = src.index(west, north)
    row_b, col_b = src.index(east, south)
    row_min = max(0, min(row_a, row_b))
    row_max = min(src.height - 1, max(row_a, row_b))
    col_min = max(0, min(col_a, col_b))
    col_max = min(src.width - 1, max(col_a, col_b))
    if row_min > row_max or col_min > col_max:
        return 0.0

    transform = src.transform
    total = 0.0
    for r in range(row_min, row_max + 1):
        pix_north = transform.f + r * transform.e
        pix_south = transform.f + (r + 1) * transform.e
        for c in range(col_min, col_max + 1):
            pix_west = transform.c + c * transform.a
            pix_east = transform.c + (c + 1) * transform.a
            covered = False
            for (plat, plon, prad) in pin_data:
                if pixel_intersects_circle(min(pix_south, pix_north), max(pix_south, pix_north),
                                            min(pix_west, pix_east), max(pix_west, pix_east),
                                            plat, plon, prad):
                    covered = True
                    break
            if not covered:
                continue
            val = full_array[r, c]
            if val == src.nodata or val < 0:
                continue
            total += val
    return float(total)

def calculate_score(active, required, ratio, avg_dist):
    """Sub-scores and 30-point aggregate — matches logNetworkAnalysis() in
    index.js. `ratio` is the population-represented percentage (0-100) or
    None if weighted population is 0."""
    # 1. Population Represented Score (1-10)
    if ratio is None:
        score_coverage = 1  # matches JS ternary's unconditional final fallback
    elif ratio >= 90: score_coverage = 10
    elif ratio >= 80: score_coverage = 9
    elif ratio >= 70: score_coverage = 8
    elif ratio >= 60: score_coverage = 7
    elif ratio >= 50: score_coverage = 6
    elif ratio >= 40: score_coverage = 5
    elif ratio >= 30: score_coverage = 4
    elif ratio >= 20: score_coverage = 3
    elif ratio >= 10: score_coverage = 2
    else: score_coverage = 1

    # 2. Distance Score (0-10)
    if pd.isna(avg_dist):
        score_dist = 0
    elif avg_dist < 2.0: score_dist = 10
    elif avg_dist < 2.5: score_dist = 9
    elif avg_dist < 3.0: score_dist = 8
    elif avg_dist < 3.5: score_dist = 7
    elif avg_dist < 4.0: score_dist = 6
    elif avg_dist < 5.0: score_dist = 5
    elif avg_dist < 6.0: score_dist = 4
    else: score_dist = 1

    # 3. % Required Monitors Score (0-10)
    # index.js rounds percentRequired to an integer (toFixed(0)) BEFORE
    # comparing to thresholds — replicate that rounding, not just the bands,
    # or values like 80.4% score a 10 here vs a 7 in the real tool.
    pct_req = (active / required * 100) if required > 0 else 0
    pct_req_band = js_round(pct_req)
    if pct_req_band > 80: score_req = 10
    elif pct_req_band > 70: score_req = 7
    elif pct_req_band > 60: score_req = 6
    elif pct_req_band > 50: score_req = 5
    elif pct_req_band > 40: score_req = 4
    elif pct_req_band > 30: score_req = 3
    elif pct_req_band > 20: score_req = 2
    elif pct_req_band > 10: score_req = 1
    else: score_req = 0

    total = score_coverage + score_dist + score_req

    if total >= 22:
        status, color = "Meets requirements consistently", "#164D12"
    elif total >= 15:
        status, color = "Meets minimum requirements", "#81b800"
    elif total >= 7:
        status, color = "Below expectations", "#cd8500"
    else:
        status, color = "Fails minimum requirements", "#d11111"

    return total, score_coverage, score_dist, score_req, status, color, pct_req

# ─── 3. MAIN PIPELINE ───────────────────────────────────────────────────
def generate_infographics():
    os.makedirs('output/maps', exist_ok=True)
    os.makedirs('output/pdfs', exist_ok=True)

    kml_folder = 'data/gridextents/gridextents_kmlonly'
    kml_files = glob.glob(os.path.join(kml_folder, 'grids_*.kml'))

    if not kml_files:
        print(f"No files matching 'grids_*.kml' found in {kml_folder}/")
        return

    print(f"Found {len(kml_files)} KML files to process.")

    df_cpcb = pd.read_csv('data/monitors_india_cpcb_2026.10.csv')
    gdf_cpcb = gpd.GeoDataFrame(
        df_cpcb,
        geometry=gpd.points_from_xy(df_cpcb.longitude, df_cpcb.latitude),
        crs="EPSG:4326"
    )
    gdf_cpcb_3857 = gdf_cpcb.to_crs(epsg=3857)

    template = Template(HTML_TEMPLATE)
    gen_date = pd.Timestamp.now().strftime('%d %b %Y')

    with rasterio.open('data/landscan-india-2024-compressed.tif') as src:
        # Read the full population band once — reused for the per-monitor
        # nearest-pixel sampling and dynamic-radius circle population sums.
        full_array = src.read(1)

        for kml_path in kml_files:
            filename = os.path.basename(kml_path)
            city_name = filename.replace('grids_', '').replace('.kml', '').replace('_', ' ').title()

            print(f"Processing: {city_name} ({filename})")

            try:
                gdf_kml = gpd.read_file(kml_path, driver='KML')
            except Exception as e:
                print(f"  Skipping {filename}: Could not read KML ({e})")
                continue

            geom_4326 = gdf_kml.geometry.union_all()
            geom = [geom_4326]
            geom_3857 = gpd.GeoSeries([geom_4326], crs="EPSG:4326").to_crs(epsg=3857).iloc[0]

            # Population, UCF & weighted population
            try:
                out_image, out_transform = mask(src, geom, crop=True)
                pop_array = out_image[0]
                valid_pop = pop_array[(pop_array > 0) & (pop_array != src.nodata)]
                total_pop = int(valid_pop.sum()) if len(valid_pop) > 0 else 0
                ucf = calculate_ucf(pop_array, src.nodata)
                weighted_pop = calculate_weighted_population(pop_array, src.nodata)
            except ValueError:
                total_pop, ucf, weighted_pop = 0, 1.0, 0.0

            required_mons = get_required_monitors(total_pop, ucf)

            # Vector Spatial Math (still used for the map — buffers drawn at
            # a fixed 2km for visual clarity even though scoring below uses
            # the dynamic 1km/2km radius per monitor, matching index.js)
            monitors_inside = gdf_cpcb_3857[gdf_cpcb_3857.within(geom_3857)]
            monitors_inside_4326 = gdf_cpcb[gdf_cpcb_3857.within(geom_3857)]
            active_count = len(monitors_inside)

            if active_count > 0:
                buffers = monitors_inside.buffer(2000)  # 2km buffer, for the map only
                union_buffer = unary_union(buffers)

                pins_latlon = list(zip(monitors_inside_4326.geometry.y, monitors_inside_4326.geometry.x))

                # Nearest-neighbour distance — must use true great-circle
                # (haversine) distance on lat/lon, matching
                # avgNearestNeighborDistKm() in index.js. Using
                # geometry.distance() in EPSG:3857 meters (as before) is
                # projected distance, which is inflated relative to
                # haversine at Indian latitudes and was the source of the
                # score mismatch against the web tool.
                if len(pins_latlon) >= 2:
                    sum_min_dist = 0.0
                    for i, (lat1, lon1) in enumerate(pins_latlon):
                        min_dist = min(
                            haversine_km(lat1, lon1, lat2, lon2)
                            for j, (lat2, lon2) in enumerate(pins_latlon) if i != j
                        )
                        sum_min_dist += min_dist
                    avg_dist = round(sum_min_dist / len(pins_latlon), 1)
                else:
                    avg_dist = float('nan')

                # Population represented: covered population (dynamic-radius
                # circles) as a share of the shape's weighted population —
                # matches calculateNetwork()/logNetworkAnalysis() in index.js
                covered_pop = circles_population(src, full_array, pins_latlon)
                coverage_pct = round((covered_pop / weighted_pop) * 100, 1) if weighted_pop else None
            else:
                coverage_pct = None
                avg_dist = float('nan')

            total_score, score_cov, score_dst, score_rq, status, color, pct_req = calculate_score(
                active_count, required_mons, coverage_pct, avg_dist
            )

            # Map Generation — wide aspect ratio to fill the map frame nicely
            map_path = f"output/maps/map_{city_name.replace(' ', '_')}.png"
            fig, ax = plt.subplots(figsize=(9.5, 6.4))

            gpd.GeoSeries([geom_3857]).plot(ax=ax, facecolor="none", edgecolor='#1a1e18', linewidth=2)

            if active_count > 0:
                gpd.GeoSeries([union_buffer]).plot(ax=ax, facecolor='#164D12', alpha=0.16, edgecolor='#164D12', linestyle='--', linewidth=1.2)
                monitors_inside.plot(ax=ax, color='#164D12', markersize=45, zorder=5, edgecolor='white', linewidth=1)

            # Pad the view so the admin boundary isn't flush against the frame
            # edges (this is what was getting the top/bottom of the layer cropped).
            minx, miny, maxx, maxy = geom_3857.bounds
            pad_x = (maxx - minx) * 0.12 or 500
            pad_y = (maxy - miny) * 0.12 or 500
            ax.set_xlim(minx - pad_x, maxx + pad_x)
            ax.set_ylim(miny - pad_y, maxy + pad_y)
            ax.set_aspect('equal')

            # Add OSM basemap with fallback User-Agent header
            cx.add_basemap(
                ax,
                crs=3857,
                source=cx.providers.OpenStreetMap.Mapnik,
                headers={'User-Agent': 'AQ-NEST/1.0 (saikrishnadammalapati@gmail.com)'},
                attribution=False  # <--- Add this to hide the dynamic copyright text
            )
            ax.set_axis_off()
            plt.subplots_adjust(left=0, right=1, top=1, bottom=0)
            plt.savefig(map_path, dpi=200, pad_inches=0)
            plt.close(fig)

            # PDF Generation
            html_content = template.render(
                admin_name=city_name,
                gen_date=gen_date,
                map_path=os.path.abspath(map_path),
                total_pop=f"{total_pop:,}",
                ucf=round(ucf, 2),
                required_monitors=required_mons,
                active_monitors=active_count,
                total_score=total_score,
                score_coverage=score_cov,
                score_dist=score_dst,
                score_req=score_rq,
                score_status=status,
                score_color=color,
                coverage_pct=coverage_pct if coverage_pct is not None else "N/A",
                avg_dist=avg_dist if not pd.isna(avg_dist) else "N/A"
            )

            pdf_path = f"output/pdfs/{city_name.replace(' ', '_')}_report.pdf"
            HTML(string=html_content, base_url=os.path.abspath(".")).write_pdf(pdf_path)

if __name__ == "__main__":
    generate_infographics()
    print("Batch execution complete. Output reports saved to output/pdfs/")