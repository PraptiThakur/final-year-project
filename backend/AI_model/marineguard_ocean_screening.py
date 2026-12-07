import json
import sqlite3
from pathlib import Path

import geopandas as gpd
from shapely.geometry import shape
from shapely.ops import transform
from pyproj import Transformer

AI = Path(__file__).resolve().parent
MONITOR = AI / "outputs/global_monitoring"
DB = MONITOR / "marineguard_monitor.db"

LAND = (
    AI / "data/environmental/world_land/ne_10m_land.zip"
)

if not LAND.exists():
    raise RuntimeError("Natural Earth land dataset missing")

print("Loading global land boundaries...")

land = gpd.read_file(LAND).to_crs("EPSG:6933")

land_union = (
    land.geometry.union_all()
    if hasattr(land.geometry, "union_all")
    else land.geometry.unary_union
)

project = Transformer.from_crs(
    "EPSG:4326",
    "EPSG:6933",
    always_xy=True
).transform

with sqlite3.connect(DB) as conn:

    rows = conn.execute("""
        SELECT s.scene_id,
               s.region,
               s.acquisition_time,
               s.metadata_json
        FROM satellite_scenes s
        JOIN processing_jobs j
        ON s.scene_id = j.scene_id
        WHERE j.state = 'queued'
        ORDER BY s.acquisition_time DESC
    """).fetchall()

results = []
errors = []

print("Screening queued satellite scenes:", len(rows))

for scene_id, region, acquired, raw in rows:

    try:
        metadata = json.loads(raw)
        geometry = shape(metadata["geometry"])

        if geometry.is_empty or not geometry.is_valid:
            raise ValueError("Invalid scene footprint")

        west, south, east, north = geometry.bounds

        if east - west > 180 or south < -86 or north > 86:
            raise ValueError("Unsupported geographic footprint")

        footprint = transform(project, geometry)

        total_area = footprint.area

        if total_area <= 0:
            raise ValueError("Invalid footprint area")

        land_area = footprint.intersection(land_union).area

        ocean_fraction = max(
            0.0,
            min(1.0, 1 - land_area / total_area)
        )

        if ocean_fraction >= 0.8:
            classification = "ocean_priority"
        elif ocean_fraction >= 0.2:
            classification = "coastal_mixed"
        else:
            classification = "land_dominant"

        results.append({
            "scene_id": scene_id,
            "region": region,
            "acquisition_time": acquired,
            "ocean_percentage": round(ocean_fraction * 100, 2),
            "classification": classification
        })

    except Exception as error:
        errors.append({
            "scene_id": scene_id,
            "error": str(error)
        })

counts = {
    category: sum(
        r["classification"] == category
        for r in results
    )
    for category in [
        "ocean_priority",
        "coastal_mixed",
        "land_dominant"
    ]
}

priority = [
    r for r in results
    if r["classification"] == "ocean_priority"
]

report = {
    "total_screened": len(results),
    "classification_counts": counts,
    "screening_errors": len(errors),
    "priority_scenes": priority,
    "all_scenes": results,
    "errors": errors
}

target = MONITOR / "ocean_screening_report.json"
temporary = target.with_suffix(".tmp")

temporary.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

temporary.replace(target)

print("\n=== OCEAN SCREENING COMPLETE ===")
print(json.dumps(counts, indent=2))
print("Screening errors:", len(errors))

print("\n=== TOP 10 RECENT OCEAN SCENES ===")

for item in priority[:10]:
    print(
        item["scene_id"],
        "|", item["region"],
        "| Ocean:", item["ocean_percentage"], "%"
    )

print("\nReport:", target)
print("Existing processing queue unchanged")
