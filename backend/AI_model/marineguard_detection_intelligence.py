import json
from pathlib import Path
from datetime import datetime, timezone

import numpy as np
import rasterio

from rasterio.features import shapes
from scipy.ndimage import label, distance_transform_edt

AI = Path(__file__).resolve().parent
ROOT = AI / "outputs/global_monitoring"
TILES = ROOT / "multi_tile_processing"
OUTPUT = ROOT / "detection_intelligence"

THRESHOLD = 0.5
MIN_PIXELS = 8

OUTPUT.mkdir(parents=True, exist_ok=True)

def process_scene(scene_folder):

    features = []
    completed_tiles = 0
    empty_tiles = 0
    valid_pixels = 0
    candidate_pixels = 0

    for report_path in sorted(
        scene_folder.glob("*/tile_report.json")
    ):

        report = json.loads(
            report_path.read_text(encoding="utf-8")
        )

        if report.get("scene_id") != scene_folder.name:
            raise RuntimeError("Scene ID mismatch")

        if report["status"] == "no_valid_pixels":
            empty_tiles += 1
            continue

        if report["status"] != "prototype_complete":
            continue

        tile = report_path.parent

        probability_path = (
            tile / "segformer_detection"
            / "mumbai_oil_probability.tif"
        )

        with rasterio.open(probability_path) as ds:

            if ds.crs is None or ds.crs.to_epsg() != 4326:
                raise RuntimeError("Unexpected coordinate system")

            probability = ds.read(1)

            valid = (
                (ds.read_masks(1) > 0)
                & np.isfinite(probability)
                & (probability >= 0)
                & (probability <= 1)
            )

            mask = valid & (probability >= THRESHOLD)

            if int(valid.sum()) != report["valid_pixels"]:
                raise RuntimeError("Valid pixel count mismatch")

            if int(mask.sum()) != report["candidate_pixels"]:
                raise RuntimeError("Candidate pixel count mismatch")

            valid_pixels += int(valid.sum())
            candidate_pixels += int(mask.sum())

            regions, count = label(mask)

            sizes = np.bincount(regions.ravel())

            edge_distance = distance_transform_edt(
                np.pad(valid, 1, constant_values=False)
            )[1:-1, 1:-1]

            for geometry, value in shapes(
                regions.astype(np.int32),
                mask=mask,
                transform=ds.transform,
                connectivity=4,
            ):

                region_id = int(value)

                if region_id < 1:
                    continue

                pixels = int(sizes[region_id])

                if pixels < MIN_PIXELS:
                    continue

                region_mask = regions == region_id
                scores = probability[region_mask]

                detection_id = (
                    f"{scene_folder.name}_"
                    f"{tile.name}_{region_id}"
                )

                features.append({
                    "type": "Feature",
                    "geometry": geometry,
                    "properties": {
                        "detection_id": detection_id,
                        "scene_id": scene_folder.name,
                        "tile_id": tile.name,
                        "model": "SegFormer-B0",
                        "pixel_count": pixels,
                        "mean_model_score": float(scores.mean()),
                        "max_model_score": float(scores.max()),
                        "near_boundary": bool(
                            np.any(edge_distance[region_mask] <= 3)
                        ),
                        "status": "unverified_candidate",
                    },
                })

        completed_tiles += 1

    output = OUTPUT / scene_folder.name
    output.mkdir(parents=True, exist_ok=True)

    geojson = {
        "type": "FeatureCollection",
        "features": features,
    }

    summary = {
        "scene_id": scene_folder.name,
        "completed_tiles": completed_tiles,
        "empty_tiles": empty_tiles,
        "sampled_valid_pixels": valid_pixels,
        "sampled_candidate_pixels": candidate_pixels,
        "candidate_polygons": len(features),
        "model": "SegFormer-B0",
        "verification": "unverified",
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "warnings": [
            "Overlapping tile detections not deduplicated",
            "Pixel totals are sampled, not unique coverage",
            "Prototype SAR preprocessing",
            "Not confirmed oil spills",
        ],
    }

    for name, data in [
        ("detections.geojson", geojson),
        ("summary.json", summary),
    ]:
        target = output / name
        temporary = target.with_suffix(".tmp")

        temporary.write_text(
            json.dumps(data, indent=2, allow_nan=False),
            encoding="utf-8",
        )

        temporary.replace(target)

    print("\nScene:", scene_folder.name)
    print("Completed tiles:", completed_tiles)
    print("Candidate pixels:", candidate_pixels)
    print("Candidate polygons:", len(features))
    print("Results:", output)


def main():

    print("=" * 55)
    print("MARINEGUARD DETECTION INTELLIGENCE ENGINE")
    print("=" * 55)

    if not TILES.exists():
        raise SystemExit(
            "Run the multi-tile engine first."
        )

    scenes = [
        folder for folder in TILES.iterdir()
        if folder.is_dir()
        and any(folder.glob("*/tile_report.json"))
    ]

    if not scenes:
        raise SystemExit("No completed tile reports found")

    for scene in sorted(scenes):
        process_scene(scene)

    print("\n=== DETECTION INTELLIGENCE COMPLETE ===")


if __name__ == "__main__":
    main()
