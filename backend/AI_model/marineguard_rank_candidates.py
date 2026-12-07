import json
import math
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone

from pyproj import Geod

AI = Path(__file__).resolve().parent

ROOT = AI / "outputs/global_monitoring"

SOURCE = ROOT / "detection_intelligence"
OUTPUT = ROOT / "ranked_detections"

OUTPUT.mkdir(parents=True, exist_ok=True)

GEOD = Geod(ellps="WGS84")

# Experimental review thresholds.
# These are not scientifically validated thresholds.
MIN_AREA_KM2 = 0.01
MIN_MEAN_SCORE = 0.80
MIN_MAX_SCORE = 0.90


def ring_area(ring):

    lon, lat = zip(*[point[:2] for point in ring])

    area, _ = GEOD.polygon_area_perimeter(lon, lat)

    return abs(area)


def calculate_area(geometry):

    if geometry["type"] == "Polygon":
        polygons = [geometry["coordinates"]]

    elif geometry["type"] == "MultiPolygon":
        polygons = geometry["coordinates"]

    else:
        raise ValueError("Unsupported geometry")

    total = 0.0

    for rings in polygons:

        exterior = ring_area(rings[0])

        holes = sum(
            ring_area(ring)
            for ring in rings[1:]
        )

        total += max(0.0, exterior - holes)

    return total / 1_000_000


def process_scene(scene_folder):

    source = scene_folder / "detections.geojson"
    summary_path = scene_folder / "summary.json"

    data = json.loads(
        source.read_text(encoding="utf-8")
    )

    original_summary = json.loads(
        summary_path.read_text(encoding="utf-8")
    )

    accepted = []
    rejected = Counter()

    for feature in data["features"]:

        properties = dict(feature["properties"])

        area = calculate_area(feature["geometry"])

        mean_score = float(
            properties["mean_model_score"]
        )

        max_score = float(
            properties["max_model_score"]
        )

        near_boundary = properties.get(
            "near_boundary", True
        )

        if not all(map(math.isfinite, [
            area, mean_score, max_score
        ])):
            rejected["invalid_measurements"] += 1
            continue

        if not (
            0 <= mean_score <= max_score <= 1
        ):
            rejected["invalid_scores"] += 1
            continue

        if near_boundary:
            rejected["boundary_candidate"] += 1
            continue

        if area < MIN_AREA_KM2:
            rejected["small_candidate"] += 1
            continue

        if mean_score < MIN_MEAN_SCORE:
            rejected["low_mean_score"] += 1
            continue

        if max_score < MIN_MAX_SCORE:
            rejected["low_max_score"] += 1
            continue

        # Review priority, not incident probability.
        area_weight = min(area / 0.1, 1.0)

        priority = (
            0.6 * mean_score
            + 0.2 * max_score
            + 0.2 * area_weight
        )

        properties.update({
            "estimated_area_km2": round(area, 6),
            "review_priority_score": round(priority, 6),
            "status": "unverified_candidate",
            "review_required": True,
        })

        accepted.append({
            "type": "Feature",
            "geometry": feature["geometry"],
            "properties": properties
        })

    accepted.sort(
        key=lambda x: x["properties"]["review_priority_score"],
        reverse=True
    )

    for rank, feature in enumerate(accepted, 1):
        feature["properties"]["review_rank"] = rank

    output = OUTPUT / scene_folder.name
    output.mkdir(parents=True, exist_ok=True)

    geojson = {
        "type": "FeatureCollection",
        "features": accepted
    }

    total = len(data["features"])

    valid_pixels = original_summary[
        "sampled_valid_pixels"
    ]

    candidate_pixels = original_summary[
        "sampled_candidate_pixels"
    ]

    report = {
        "scene_id": scene_folder.name,
        "raw_candidates": total,
        "selected_for_review": len(accepted),
        "excluded_candidates": sum(rejected.values()),
        "exclusion_reasons": dict(rejected),
        "sampled_valid_pixels": valid_pixels,
        "sampled_candidate_pixels": candidate_pixels,
        "raw_candidate_pixel_fraction": (
            candidate_pixels / valid_pixels
            if valid_pixels else None
        ),
        "thresholds": {
            "minimum_area_km2": MIN_AREA_KM2,
            "minimum_mean_score": MIN_MEAN_SCORE,
            "minimum_max_score": MIN_MAX_SCORE
        },
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "warnings": [
            "Experimental review thresholds",
            "Model scores are not incident probabilities",
            "Overlapping detections not deduplicated",
            "Excluded candidates are not proven false positives",
            "No oil spills independently confirmed"
        ]
    }

    for name, content in [
        ("ranked_candidates.geojson", geojson),
        ("ranking_report.json", report),
        ("top_20_candidates.json", [
            f["properties"] for f in accepted[:20]
        ])
    ]:

        target = output / name
        temporary = target.with_suffix(".tmp")

        temporary.write_text(
            json.dumps(content, indent=2, allow_nan=False),
            encoding="utf-8"
        )

        temporary.replace(target)

    print("\nScene:", scene_folder.name)
    print("Raw candidates:", total)
    print("Selected for review:", len(accepted))
    print("Excluded candidates:", sum(rejected.values()))

    print("\nExclusion reasons:")

    for reason, count in rejected.items():
        print(reason, ":", count)

    print("\nTop 10 candidates:")

    for feature in accepted[:10]:

        p = feature["properties"]

        print(
            "Rank:", p["review_rank"],
            "| Area km2:", p["estimated_area_km2"],
            "| Mean score:", round(p["mean_model_score"], 4),
            "| Priority:", p["review_priority_score"]
        )

    print("\nResults:", output)


def main():

    print("=" * 60)
    print("MARINEGUARD ADVANCED CANDIDATE RANKING")
    print("=" * 60)

    if not SOURCE.exists():
        raise SystemExit("Detection intelligence results missing")

    scenes = sorted(
        folder for folder in SOURCE.iterdir()
        if folder.is_dir()
        and (folder / "detections.geojson").exists()
    )

    if not scenes:
        raise SystemExit("No detection results found")

    for scene in scenes:
        process_scene(scene)

    print("\n=== CANDIDATE RANKING COMPLETE ===")


if __name__ == "__main__":
    main()
