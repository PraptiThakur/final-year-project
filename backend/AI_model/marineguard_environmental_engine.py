import json
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone

import geopandas as gpd

from shapely import make_valid, union_all
from shapely.geometry import shape, box
from shapely.ops import transform

from pyproj import CRS, Transformer

AI = Path(__file__).resolve().parent
MONITOR = AI / "outputs/global_monitoring"

SOURCE = MONITOR / "detection_intelligence"
OUTPUT = MONITOR / "environmental_intelligence"

LAND_FOLDER = AI / "data/environmental/world_land"

COASTAL_BUFFER_METERS = 2000


def load_land():

    files = list(LAND_FOLDER.rglob("*.shp"))

    if not files:
        raise RuntimeError("Worldwide land dataset missing")

    land = gpd.read_file(files[0])

    if land.crs is None:
        raise RuntimeError("Land dataset CRS missing")

    return land.to_crs("EPSG:4326")


def write_json(path, content):

    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(content, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    temporary.replace(path)


def process_scene(scene, land):

    data = json.loads(
        (scene / "detections.geojson").read_text(
            encoding="utf-8"
        )
    )

    features = data["features"]

    print("\nScene:", scene.name)
    print("Raw candidate polygons:", len(features))

    if not features:
        print("No candidate polygons to assess")
        return

    geometries = [
        make_valid(shape(f["geometry"]))
        for f in features
    ]

    nonempty = [
        geom for geom in geometries
        if not geom.is_empty
    ]

    if not nonempty:
        raise RuntimeError("No valid candidate geometries")

    west = min(g.bounds[0] for g in nonempty)
    south = min(g.bounds[1] for g in nonempty)
    east = max(g.bounds[2] for g in nonempty)
    north = max(g.bounds[3] for g in nonempty)

    lon = (west + east) / 2
    lat = (south + north) / 2

    if (
        east - west > 10
        or north - south > 10
        or max(abs(south), abs(north)) > 70
        or west < -179
        or east > 179
    ):
        raise RuntimeError(
            "Scene requires specialized geographic handling"
        )

    local_crs = CRS.from_proj4(
        f"+proj=laea +lat_0={lat} +lon_0={lon} "
        "+datum=WGS84 +units=m +no_defs"
    )

    project = Transformer.from_crs(
        "EPSG:4326",
        local_crs,
        always_xy=True
    ).transform

    search_area = box(
        west - 0.5,
        south - 0.5,
        east + 0.5,
        north + 0.5
    )

    nearby_land = land[
        land.geometry.intersects(search_area)
    ]

    local_parts = []

    for geometry in nearby_land.geometry:

        clipped = make_valid(geometry).intersection(
            search_area
        )

        if not clipped.is_empty:
            local_parts.append(
                transform(project, clipped)
            )

    land_geometry = (
        union_all(local_parts)
        if local_parts else None
    )

    coastal_zone = (
        land_geometry.buffer(COASTAL_BUFFER_METERS)
        if land_geometry is not None
        else None
    )

    assessed = []
    offshore = []
    counts = Counter()

    for feature, geometry in zip(
        features, geometries
    ):

        properties = dict(feature["properties"])

        if geometry.is_empty:

            classification = "invalid_geometry"
            area_km2 = None

        else:

            projected = transform(project, geometry)

            area_km2 = projected.area / 1_000_000

            if area_km2 <= 0:

                classification = "invalid_geometry"

            elif (
                land_geometry is not None
                and projected.intersects(land_geometry)
            ):

                classification = "mapped_land_overlap"

            elif (
                coastal_zone is not None
                and projected.intersects(coastal_zone)
            ):

                classification = "coastal_review_required"

            else:

                classification = "no_mapped_land_nearby"

        counts[classification] += 1

        properties.update({
            "environmental_classification": classification,
            "estimated_area_km2": area_km2,
            "land_screening_applied": True,
            "coastal_buffer_meters": COASTAL_BUFFER_METERS,
            "wind_analysis_completed": False,
            "current_analysis_completed": False,
            "vessel_analysis_completed": False,
            "verification": "unverified_candidate"
        })

        updated = {
            "type": "Feature",
            "geometry": feature["geometry"],
            "properties": properties
        }

        assessed.append(updated)

        if classification == "no_mapped_land_nearby":
            offshore.append(updated)

    output = OUTPUT / scene.name
    output.mkdir(parents=True, exist_ok=True)

    write_json(
        output / "environmental_candidates.geojson",
        {
            "type": "FeatureCollection",
            "features": assessed
        }
    )

    write_json(
        output / "offshore_candidates.geojson",
        {
            "type": "FeatureCollection",
            "features": offshore
        }
    )

    report = {
        "scene_id": scene.name,
        "total_candidates": len(features),
        "mapped_land_overlap": counts["mapped_land_overlap"],
        "coastal_review_required": counts["coastal_review_required"],
        "no_mapped_land_nearby": counts["no_mapped_land_nearby"],
        "invalid_geometry": counts["invalid_geometry"],
        "land_dataset": "Natural Earth 1:10 million",
        "coastal_buffer_meters": COASTAL_BUFFER_METERS,
        "confirmed_oil_spills": 0,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warnings": [
            "Coarse geographic screening only",
            "Coastal candidates may be genuine oil spills",
            "Offshore classification does not confirm oil",
            "Overlapping detections may remain duplicated",
            "Wind and ocean-current analysis pending"
        ]
    }

    write_json(
        output / "environmental_report.json",
        report
    )

    print("\n=== ENVIRONMENTAL ASSESSMENT ===")

    for key, value in report.items():

        if key != "warnings":
            print(f"{key}: {value}")

    print("Results:", output)


def main():

    print("=" * 60)
    print("MARINEGUARD V4 ENVIRONMENTAL INTELLIGENCE")
    print("=" * 60)

    land = load_land()

    print("Land polygons loaded:", len(land))

    scenes = sorted(
        path for path in SOURCE.iterdir()
        if path.is_dir()
        and (path / "detections.geojson").exists()
    )

    if not scenes:
        raise SystemExit("No detection intelligence results found")

    for scene in scenes:
        process_scene(scene, land)

    print("\n=== ENVIRONMENTAL INTELLIGENCE COMPLETE ===")


if __name__ == "__main__":
    main()
