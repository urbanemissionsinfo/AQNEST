import argparse
import json
import math
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.mask import mask
from shapely.geometry import Point

# ── AREA CALCULATION (ported from index.js to guarantee numeric parity) ─
# NOTE: This intentionally mirrors the JS spherical-excess formula rather
# than using an equal-area projected CRS, so results match the JS tool
# exactly. It is NOT the same number you'd get from a proper equal-area
# projection (e.g. EPSG:7755) — that's expected.

_EARTH_R_KM = 6371.0

def haversine_km(lat1, lng1, lat2, lng2):
    """Great-circle distance in km between two lat/lng points.
    Direct port of JS haversineKm()."""
    R = _EARTH_R_KM
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)
    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lng / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def avg_nearest_neighbor_dist_km(points):
    """points: list of (lat, lng) tuples. Direct port of JS avgNearestNeighborDistKm()."""
    n = len(points)
    if n < 2:
        return float('nan')
    sum_min_distances = 0.0
    for i in range(n):
        min_dist = float('inf')
        for j in range(n):
            if i == j:
                continue
            dist = haversine_km(points[i][0], points[i][1], points[j][0], points[j][1])
            if dist < min_dist:
                min_dist = dist
        sum_min_distances += min_dist
    return sum_min_distances / n

def ring_area_km2(ring):
    """Spherical excess area of a ring [[lng, lat], ...] in km².
    Direct port of JS ringAreaKm2()."""
    area = 0.0
    n = len(ring)
    for i in range(n):
        j = (i + 1) % n
        lng1, lat1 = ring[i][0], ring[i][1]
        lng2, lat2 = ring[j][0], ring[j][1]
        lng1r, lng2r = math.radians(lng1), math.radians(lng2)
        lat1r, lat2r = math.radians(lat1), math.radians(lat2)
        area += (lng2r - lng1r) * (2 + math.sin(lat1r) + math.sin(lat2r))
    return abs(area * _EARTH_R_KM * _EARTH_R_KM / 2)

def _add_polygon_area(coords):
    """coords: list of rings, ring[0] = outer, ring[1:] = holes (subtracted)."""
    if not coords or len(coords) == 0:
        return 0.0
    total = ring_area_km2(coords[0])
    for i in range(1, len(coords)):
        total -= ring_area_km2(coords[i])
    return total

def _walk_geometry_area(geom):
    if geom is None:
        return 0.0
    gtype = geom.get('type')
    if gtype == 'Polygon':
        return _add_polygon_area(geom['coordinates'])
    elif gtype == 'MultiPolygon':
        return sum(_add_polygon_area(poly) for poly in geom['coordinates'])
    elif gtype == 'GeometryCollection':
        return sum(_walk_geometry_area(g) for g in geom.get('geometries', []))
    return 0.0

def geojson_area_km2(geojson):
    """Total area of a GeoJSON object in km², summed across every
    Polygon/MultiPolygon part in every feature (holes subtracted).
    Direct port of JS geoJsonAreaKm2()."""
    total = 0.0
    gtype = geojson.get('type')
    if gtype == 'FeatureCollection':
        for f in geojson.get('features', []):
            total += _walk_geometry_area(f.get('geometry'))
    elif gtype == 'Feature':
        total += _walk_geometry_area(geojson.get('geometry'))
    else:
        total += _walk_geometry_area(geojson)
    return abs(total)

# ── CPCB MONITOR CALCULATION LOGIC ──────────────────────────────────────

def compute_ucf(cell_values):
    """Calculate Urban Correction Factor based on population density thresholds."""
    if len(cell_values) == 0:
        return 1.0
    
    total_non_zero = len(cell_values)
    total_pop = np.sum(cell_values)
    avg_density = total_pop / total_non_zero
    
    count_high_density = np.sum(cell_values > avg_density)
    count_urban_500 = np.sum(cell_values > 500)
    
    hdf = count_high_density / total_non_zero
    uf = count_urban_500 / total_non_zero
    
    if uf == 0:
        return 1.0
    
    return 1 + (hdf / uf)

def num_monitors_cpcb(pollutant, population, ucf=1.0):
    """Calculate required monitors based on population and UCF (defaults to SPM)."""
    if pollutant == 'spm':
        num = [4]
        if population < 100000:
            return round(sum(num) * ucf)
        
        if population > 1000000:
            num.append(math.floor(4 + 0.6 * 900000 / 100000) + 1)
        else:
            num.append(math.floor(4 + 0.6 * (population - 100000) / 100000) + 1)
            
        if population > 5000000:
            num.append(math.floor(7.5 + 0.25 * 4000000 / 100000) + 1)
        elif population > 1000000:
            num.append(math.floor(7.5 + 0.25 * (population - 1000000) / 100000) + 1)
            
        if population > 5000000:
            num.append(math.floor(12 + 0.16 * (population - 5000000) / 100000) + 1)
            
        return round(sum(num) * ucf)
    
    # Add other pollutants (SO2, NO2, CO) here if needed following the JS logic
    return 0

# ── SCORING LOGIC ───────────────────────────────────────────────────────

def calculate_scores(ratio, avg_dist, percent_required):
    # Metric 1: Coverage Ratio
    if ratio >= 90: score_ratio = 10
    elif ratio >= 80: score_ratio = 9
    elif ratio >= 70: score_ratio = 8
    elif ratio >= 60: score_ratio = 7
    elif ratio >= 50: score_ratio = 6
    elif ratio >= 40: score_ratio = 5
    elif ratio >= 30: score_ratio = 4
    elif ratio >= 20: score_ratio = 3
    elif ratio >= 10: score_ratio = 2
    else: score_ratio = 1

    # Metric 2: Avg Distance
    if pd.isna(avg_dist) or avg_dist == 0:
        score_dist = 0
    elif avg_dist < 2: score_dist = 10
    elif avg_dist < 2.5: score_dist = 9
    elif avg_dist < 3: score_dist = 8
    elif avg_dist < 3.5: score_dist = 7
    elif avg_dist < 4: score_dist = 6
    elif avg_dist < 5: score_dist = 5
    elif avg_dist < 6: score_dist = 4
    else: score_dist = 1

    # Metric 3: Percent Required
    if percent_required > 80: score_pct = 10
    elif percent_required > 70: score_pct = 7
    elif percent_required > 60: score_pct = 6
    elif percent_required > 50: score_pct = 5
    elif percent_required > 40: score_pct = 4
    elif percent_required > 30: score_pct = 3
    elif percent_required > 20: score_pct = 2
    elif percent_required > 10: score_pct = 1
    else: score_pct = 0

    total_score = score_ratio + score_dist + score_pct

    if total_score >= 22: status = 'Meets requirements consistently'
    elif total_score >= 15: status = 'Meets minimum requirements'
    elif total_score >= 7: status = 'Below expectations'
    else: status = 'Fails minimum requirements'

    return {
        "score_coverage": score_ratio,
        "score_distance": score_dist,
        "score_required_pct": score_pct,
        "total_score": total_score,
        "status": status
    }

# ── MAIN ANALYSIS PIPELINE ──────────────────────────────────────────────

def run_network_analysis(geojson_path, tif_path, csv_path):
    # 1. Load Admin Layer GeoJSON
    gdf_admin = gpd.read_file(geojson_path)
    if gdf_admin.crs != "EPSG:4326":
        gdf_admin = gdf_admin.to_crs("EPSG:4326")
    
    # Area calculation ported from index.js (spherical-excess formula) so
    # results are numerically identical to the JS tool. gdf_admin is already
    # confirmed EPSG:4326 above, so geometries are in lat/lon degrees, which
    # is what geojson_area_km2 expects (same as the JS ringAreaKm2 input).
    admin_geojson = json.loads(gdf_admin.to_json())
    area_sq_km = geojson_area_km2(admin_geojson)
    
    admin_geom = [mapping for mapping in gdf_admin.geometry]

    # 2. Extract Population Data from LandScan TIF
    with rasterio.open(tif_path) as src:
        nodata = src.nodata
        # Mask the raster with the GeoJSON geometry
        out_image, out_transform = mask(src, admin_geom, crop=True)
        data = out_image[0]
        
        # Filter valid cells
        valid_mask = (data != nodata) & (data >= 0)
        cell_values = data[valid_mask]
        
        # Calculate standard population
        total_population = int(np.sum(cell_values))
        
        # Calculate Weighted Population and Area
        urban_cells = cell_values[cell_values >= 500]
        rural_cells = cell_values[cell_values < 500]
        
        pop_urb = np.sum(urban_cells) if len(urban_cells) > 0 else 0
        pop_rur = np.sum(rural_cells) if len(rural_cells) > 0 else 0
        weighted_population = pop_urb + (0.1 * pop_rur)
        
        cell_area_km2 = 0.798
        weighted_area = (cell_area_km2 * len(urban_cells)) + (0.1 * cell_area_km2 * len(rural_cells))
        
        # Calculate UCF
        ucf = compute_ucf(cell_values)
        
    # 3. Calculate Required Monitors
    required_monitors = num_monitors_cpcb('spm', total_population, ucf)
    background_stations = 1 + round(0.05 * required_monitors)
    
    # 4. Load CSV and Spatial Join with Admin Layer
    df_csv = pd.read_csv(csv_path)
    gdf_sites = gpd.GeoDataFrame(
        df_csv, 
        geometry=gpd.points_from_xy(df_csv.longitude, df_csv.latitude),
        crs="EPSG:4326"
    )
    
    # Get monitors strictly inside the boundary
    sites_in_target = gpd.sjoin(gdf_sites, gdf_admin, predicate='within')
    num_monitors = len(sites_in_target)
    
    avg_nn_dist_km = float('nan')
    covered_population = 0
    ratio = 0.0
    percent_required = 0.0
    
    if num_monitors > 0:
        # A. Calculate Average Nearest Neighbor Distance
        # Ported from JS avgNearestNeighborDistKm(): haversine great-circle
        # distance on raw lat/lng, NOT a projected/planar distance. The
        # previous version used pdist() on unprojected EPSG:4326 coordinates
        # (i.e. Euclidean distance in degrees) then divided by 1000 as if it
        # were meters — that's why it was coming out ~0.
        if num_monitors > 1:
            latlng_points = [(geom.y, geom.x) for geom in sites_in_target.geometry]
            avg_nn_dist_km = avg_nearest_neighbor_dist_km(latlng_points)
            
        # B. Calculate Covered Population (Dynamic Radius Buffer)
        buffered_geoms = []
        with rasterio.open(tif_path) as src:
            for idx, row in sites_in_target.iterrows():
                # Sample local population at monitor point
                sample = list(src.sample([(row.geometry.x, row.geometry.y)]))
                local_pop = sample[0][0] if len(sample) > 0 else 0
                
                # Dynamic radius: 1km if > 8000 pop, else 2km
                radius_m = 1000 if local_pop > 8000 else 2000
                
                # Buffer in projected CRS, then convert back
                pt_proj = gpd.GeoSeries([row.geometry], crs="EPSG:4326").to_crs("EPSG:7755")
                buf_proj = pt_proj.buffer(radius_m)
                buf_4326 = buf_proj.to_crs("EPSG:4326").iloc[0]
                buffered_geoms.append(buf_4326)
                
        # Union all monitor buffers to prevent double-counting overlapping areas
        union_buffer = gpd.GeoSeries(buffered_geoms).unary_union
        
        # Mask the TIF with the unionized coverage area
        with rasterio.open(tif_path) as src:
            out_image_cov, _ = mask(src, [union_buffer], crop=True, all_touched=True)
            cov_data = out_image_cov[0]
            valid_cov = (cov_data != nodata) & (cov_data >= 0)
            covered_population = int(np.sum(cov_data[valid_cov]))

        # C. Network Metrics
        if weighted_population > 0:
            ratio = (covered_population / weighted_population) * 100
        if required_monitors > 0:
            percent_required = (num_monitors / required_monitors) * 100

    # 5. Compile Final Results and Scores
    scores = calculate_scores(ratio, avg_nn_dist_km, percent_required)

    results = {
        "geography": {
            "total_area_sq_km": round(area_sq_km, 2),
            "weighted_area_sq_km": round(weighted_area, 2),
            "total_population": total_population,
            "weighted_population": round(weighted_population, 2),
            "ucf": round(ucf, 3)
        },
        "network_requirements": {
            "min_required_monitors": required_monitors,
            "background_stations": background_stations
        },
        "network_metrics": {
            "active_monitors_found": num_monitors,
            "percent_of_required_monitors": round(percent_required, 2),
            "average_nearest_neighbor_dist_km": round(avg_nn_dist_km, 2) if not pd.isna(avg_nn_dist_km) else None,
            "population_represented_percent": round(ratio, 2)
        },
        "scoring": scores
    }

    return results

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Calculate Network Coverage based on GeoJSON and LandScan TIF.")
    parser.add_argument("geojson", help="Path to the Admin layer GeoJSON file.")
    parser.add_argument("--csv", default="data/monitors_india_cpcb_2026.10.csv", help="Path to the CSV containing monitor sites.")
    parser.add_argument("--tif", default="data/landscan-india-2024-compressed.tif", help="Path to the LandScan GeoTIFF.")
    
    args = parser.parse_args()
    
    try:
        final_output = run_network_analysis(args.geojson, args.tif, args.csv)
        print(json.dumps(final_output, indent=4))
    except Exception as e:
        print(json.dumps({"error": str(e)}))