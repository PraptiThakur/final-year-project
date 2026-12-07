import json
import math
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone

from shapely.geometry import shape
from shapely.ops import transform
from shapely.validation import make_valid
from pyproj import CRS, Transformer

AI = Path(__file__).resolve().parent
MONITOR = AI / "outputs/global_monitoring"

SOURCE = MONITOR / "wind_intelligence"
OUTPUT = MONITOR / "pattern_intelligence"


def analyze_geometry(geometry):

    geom = make_valid(shape(geometry))

    if geom.is_empty:
        raise ValueError("Empty geometry")

    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError("Unsupported geometry")

    center = geom.centroid

    local_crs = CRS.from_proj4(
        f"+proj=aeqd +lat_0={center.y} "
        f"+lon_0={center.x} +datum=WGS84 "
        "+units=m +no_defs"
    )

    transformer = Transformer.from_crs(
        "EPSG:4326",
        local_crs,
        always_xy=True
    )

    metric = transform(transformer.transform, geom)

    area = metric.area
    perimeter = metric.length

    rectangle = metric.minimum_rotated_rectangle

    if rectangle.geom_type != "Polygon":
        raise ValueError("Degenerate geometry")

    coords = list(rectangle.exterior.coords)

    edges = []

    for a, b in zip(coords[:-1], coords[1:]):

        dx = b[0] - a[0]
        dy = b[1] - a[1]

        distance = math.hypot(dx, dy)

        edges.append((distance, dx, dy))

    length, dx, dy = max(edges, key=lambda x: x[0])

    width = min(edge[0] for edge in edges)

    if width <= 0 or area <= 0 or perimeter <= 0:
        raise ValueError("Invalid geometric measurements")

    elongation = length / width

    compactness = min(
        1.0,
        4 * math.pi * area / perimeter**2
    )

    orientation = (
        math.degrees(math.atan2(dx, dy)) + 360
    ) % 180

    solidity = area / max(
        metric.convex_hull.area, 1e-9
    )

    components = (
        len(metric.geoms)
        if metric.geom_type == "MultiPolygon"
        else 1
    )

    if components > 1:
        pattern = "fragmented"

    elif elongation >= 4:
        pattern = "linear"

    elif elongation <= 2 and compactness >= 0.5:
        pattern = "compact"

    else:
        pattern = "irregular"

    return {
        "pattern_type": pattern,
        "estimated_area_km2": round(area / 1e6, 6),
        "length_m": round(length, 2),
        "width_m": round(width, 2),
        "perimeter_m": round(perimeter, 2),
        "elongation_ratio": round(elongation, 3),
        "compactness": round(compactness, 4),
        "solidity": round(solidity, 4),
        "orientation_deg": round(orientation, 2),
        "component_count": components,
        "pattern_method": "geometric_heuristic_v1",
        "verification": "unverified_candidate"
    }


def write_json(path, data):

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(data, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    temporary.replace(path)


def main():

    files = sorted(
        SOURCE.glob("*/wind_assessed_candidates.geojson")
    )

    if not files:
        raise RuntimeError("No wind-assessed candidates found")

    total = 0
    global_counts = Counter()

    for path in files:

        scene = path.parent.name

        print("\nAnalyzing scene:", scene)

        data = json.loads(
            path.read_text(encoding="utf-8")
        )

        features = []
        counts = Counter()
        errors = 0
        excluded = 0

        for feature in data["features"]:

            props = feature.get("properties", {})

            if props.get("environmental_classification") != \
                    "no_mapped_land_nearby":

                excluded += 1
                continue

            try:

                measurements = analyze_geometry(
                    feature["geometry"]
                )

                props.update(measurements)

                feature["properties"] = props

                features.append(feature)

                counts[measurements["pattern_type"]] += 1

            except Exception:

                errors += 1

        folder = OUTPUT / scene

        write_json(
            folder / "pattern_candidates.geojson",
            {
                "type": "FeatureCollection",
                "features": features
            }
        )

        report = {
            "scene_id": scene,
            "analyzed_candidates": len(features),
            "excluded_environmental_candidates": excluded,
            "geometry_errors": errors,
            "pattern_counts": dict(counts),
            "confirmed_oil_spills": 0,
            "updated_at": datetime.now(
                timezone.utc
            ).isoformat()
        }

        write_json(
            folder / "pattern_report.json",
            report
        )

        total += len(features)
        global_counts.update(counts)

        print(json.dumps(report, indent=2))

    summary = {
        "scenes": len(files),
        "analyzed_candidates": total,
        "pattern_counts": dict(global_counts),
        "confirmed_oil_spills": 0
    }

    write_json(
        OUTPUT / "global_pattern_summary.json",
        summary
    )

    print("\n=== GLOBAL PATTERN INTELLIGENCE ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
