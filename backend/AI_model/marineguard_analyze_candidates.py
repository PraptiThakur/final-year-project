import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import shapes
from scipy.ndimage import label, distance_transform_edt
from pyproj import Geod

ROOT = Path("backend/AI_model/outputs/global_monitoring/sar_preprocessed")

SCENE = (
    "S1D_IW_GRDH_1SDV_20261125T013354_"
    "20261125T013417_005617_00AC59_01BF_COG"
)

FOLDER = ROOT / SCENE / "segformer_detection"
PROBABILITY = FOLDER / "mumbai_oil_probability.tif"

THRESHOLD = 0.5
MIN_DISPLAY_PIXELS = 8
EDGE_MARGIN_PIXELS = 3

if not PROBABILITY.exists():
    raise SystemExit(f"Probability raster missing: {PROBABILITY}")

with rasterio.open(PROBABILITY) as ds:
    if ds.crs is None:
        raise SystemExit("Probability raster has no CRS")

    if ds.crs.to_epsg() != 4326:
        raise SystemExit("Expected EPSG:4326 probability raster")

    probability = ds.read(1)
    valid = (ds.dataset_mask() > 0) & np.isfinite(probability)
    transform = ds.transform

mask = (probability >= THRESHOLD) & valid

structure = np.ones((3, 3), dtype=np.uint8)
components, count = label(mask, structure=structure)

sizes = np.bincount(
    components[mask],
    minlength=count + 1
)[1:]

# Distance to invalid pixels and image edges.
edge_distance = distance_transform_edt(
    np.pad(valid, 1, constant_values=False)
)[1:-1, 1:-1]

geod = Geod(ellps="WGS84")

def polygon_area_m2(geometry):
    total = 0.0

    polygons = (
        [geometry["coordinates"]]
        if geometry["type"] == "Polygon"
        else geometry["coordinates"]
    )

    for rings in polygons:
        exterior = rings[0]
        lon, lat = zip(*[point[:2] for point in exterior])
        area, _ = geod.polygon_area_perimeter(lon, lat)
        total += abs(area)

        for hole in rings[1:]:
            lon, lat = zip(*[point[:2] for point in hole])
            hole_area, _ = geod.polygon_area_perimeter(lon, lat)
            total -= abs(hole_area)

    return max(total, 0.0)

features = []
all_regions = []

for geometry, value in shapes(
    components.astype(np.int32),
    mask=mask,
    transform=transform,
    connectivity=8,
):
    region_id = int(value)

    if region_id < 1:
        continue

    region_mask = components == region_id

    pixel_count = int(region_mask.sum())
    region_probability = probability[region_mask]

    near_edge = bool(
        np.any(edge_distance[region_mask] <= EDGE_MARGIN_PIXELS)
    )

    area_m2 = polygon_area_m2(geometry)

    properties = {
        "scene_id": SCENE,
        "region_id": region_id,
        "status": "unverified_candidate",
        "pixel_count": pixel_count,
        "estimated_area_km2": round(area_m2 / 1e6, 5),
        "max_probability": float(region_probability.max()),
        "mean_probability": float(region_probability.mean()),
        "near_invalid_boundary": near_edge,
        "minimum_pixel_threshold": MIN_DISPLAY_PIXELS,
        "threshold": THRESHOLD,
        "geocoding_quality": "prototype",
        "thermal_noise_corrected": False,
        "land_mask_applied": False,
    }

    all_regions.append(properties)

    if pixel_count >= MIN_DISPLAY_PIXELS:
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": properties,
        })

collection = {
    "type": "FeatureCollection",
    "features": features,
}

geojson_path = FOLDER / "candidate_regions.geojson"
geojson_path.write_text(
    json.dumps(collection, indent=2),
    encoding="utf-8",
)

report = {
    "scene_id": SCENE,
    "valid_pixels": int(valid.sum()),
    "candidate_pixels": int(mask.sum()),
    "candidate_fraction": (
        float(mask.sum() / valid.sum())
        if valid.any() else 0.0
    ),
    "threshold": THRESHOLD,
    "total_connected_regions": int(count),
    "regions_displayed": len(features),
    "largest_region_pixels": (
        int(sizes.max()) if count else 0
    ),
    "candidate_regions_near_invalid_boundary": sum(
        r["near_invalid_boundary"] for r in all_regions
    ),
    "all_regions": sorted(
        all_regions,
        key=lambda r: r["pixel_count"],
        reverse=True,
    ),
    "warnings": [
        "Predictions are not confirmed oil spills",
        "Geocoding is approximate",
        "Thermal-noise correction not validated",
        "Land masking not applied",
        "Geographic area estimates are provisional",
    ],
}

report_path = FOLDER / "candidate_analysis.json"
report_path.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8",
)

print("\n=== MARINEGUARD DETECTION ANALYSIS ===")
print("Scene:", SCENE)
print("Valid pixels:", report["valid_pixels"])
print("Candidate pixels:", report["candidate_pixels"])
print("Connected candidate regions:", count)
print("Largest region (pixels):", report["largest_region_pixels"])
print("Regions displayed (>=8 pixels):", len(features))
print(
    "Regions near invalid boundaries:",
    report["candidate_regions_near_invalid_boundary"]
)

print("\nTop 10 regions:")
for region in report["all_regions"][:10]:
    print(
        "Region", region["region_id"],
        "| Pixels:", region["pixel_count"],
        "| Area km2:", region["estimated_area_km2"],
        "| Max probability:",
        round(region["max_probability"], 4),
        "| Near edge:", region["near_invalid_boundary"],
    )

print("\nGeoJSON:", geojson_path)
print("Analysis:", report_path)
print("=== COMPLETE ===")
