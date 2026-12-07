import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone

import numpy as np
import rasterio
import torch

AI = Path(__file__).resolve().parent
ROOT = AI.parents[1]
OUTPUT = AI / "outputs"
MONITOR = OUTPUT / "global_monitoring"

B0 = (
    OUTPUT / "sentinel1_model"
    / "marineguard_segformer_b0_strong.pt"
)

B2 = (
    OUTPUT / "sentinel1_model_b2"
    / "marineguard_segformer_b2_strong.pt"
)

PREDICTOR = AI / "predict_marineguard_segformer_fixed.py"

THRESHOLD = 0.5

B0_WEIGHT = 0.5
B2_WEIGHT = 0.5


def verify_model(path, expected_depths):

    if not path.exists():
        raise RuntimeError(f"Checkpoint missing: {path}")

    checkpoint = torch.load(
        path,
        map_location="cpu",
        weights_only=True
    )

    configs = [
        value for value in checkpoint.values()
        if isinstance(value, dict)
        and "depths" in value
    ]

    if not configs:
        raise RuntimeError(
            f"Cannot verify architecture: {path.name}"
        )

    config = configs[0]
    depths = list(config["depths"])

    if depths != expected_depths:
        raise RuntimeError(
            f"Unexpected architecture: {depths}"
        )

    print("Verified model:", path.name)
    print("Architecture depths:", depths)

    del checkpoint


def select_raster():

    tiles = MONITOR / "multi_tile_processing"

    for marker in sorted(
        tiles.glob("*/*/tile_report.json")
    ):

        report = json.loads(
            marker.read_text(encoding="utf-8")
        )

        raster = marker.parent / "sar_geocoded.tif"

        if (
            report.get("status") == "prototype_complete"
            and raster.exists()
        ):
            return raster

    rasters = sorted(
        (MONITOR / "sar_preprocessed").glob(
            "*/vv_sigma0_geocoded_prototype.tif"
        )
    )

    if rasters:
        return rasters[0]

    raise RuntimeError("No processed SAR raster found")


def predict(raster, checkpoint, output):

    output.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [
            sys.executable,
            str(PREDICTOR),
            "--input", str(raster),
            "--checkpoint", str(checkpoint),
            "--output", str(output),
            "--threshold", str(THRESHOLD),
            "--stride", "128",
            "--batch-size", "1"
        ],
        cwd=ROOT,
        check=True
    )

    path = output / "mumbai_oil_probability.tif"

    if not path.exists():
        raise RuntimeError("Probability raster missing")

    return path


def save_raster(path, data, profile, dtype, nodata):

    settings = profile.copy()

    settings.update(
        driver="GTiff",
        count=1,
        dtype=dtype,
        nodata=nodata,
        compress="deflate"
    )

    with rasterio.open(path, "w", **settings) as dst:
        dst.write(data.astype(dtype), 1)


def main():

    print("=" * 60)
    print("MARINEGUARD ENSEMBLE AI V3")
    print("=" * 60)

    verify_model(B0, [2, 2, 2, 2])
    verify_model(B2, [3, 4, 6, 3])

    raster = select_raster()

    print("\nSelected satellite raster:", raster)

    run_id = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d_%H%M%S_%f")

    output = MONITOR / "ensemble_results" / run_id
    output.mkdir(parents=True, exist_ok=False)

    print("\n=== STAGE 1: SEGFORMER-B0 ===")

    p0 = predict(
        raster, B0, output / "b0"
    )

    print("\n=== STAGE 2: SEGFORMER-B2 ===")

    p2 = predict(
        raster, B2, output / "b2"
    )

    print("\n=== STAGE 3: MODEL FUSION ===")

    with rasterio.open(raster) as src:
        source_valid = (
            (src.read_masks(1) > 0)
            & np.isfinite(src.read(1))
        )

        with rasterio.open(p0) as a:
            with rasterio.open(p2) as b:

                for ds in (a, b):
                    if (
                        ds.shape != src.shape
                        or ds.crs != src.crs
                        or ds.transform != src.transform
                    ):
                        raise RuntimeError(
                            "Prediction raster alignment mismatch"
                        )

                x = a.read(1).astype(np.float32)
                y = b.read(1).astype(np.float32)

                profile = a.profile.copy()

                valid = (
                    source_valid
                    & (a.read_masks(1) > 0)
                    & (b.read_masks(1) > 0)
                    & np.isfinite(x)
                    & np.isfinite(y)
                    & (x >= 0) & (x <= 1)
                    & (y >= 0) & (y <= 1)
                )

    if not valid.any():
        raise RuntimeError("No valid overlapping pixels")

    fused = np.full(
        x.shape, -9999.0, dtype=np.float32
    )

    fused[valid] = (
        B0_WEIGHT * x[valid]
        + B2_WEIGHT * y[valid]
    )

    disagreement = np.full(
        x.shape, -9999.0, dtype=np.float32
    )

    disagreement[valid] = np.abs(
        x[valid] - y[valid]
    )

    mask_b0 = (x >= THRESHOLD) & valid
    mask_b2 = (y >= THRESHOLD) & valid

    consensus = mask_b0 & mask_b2
    either_model = mask_b0 | mask_b2
    conflicting = mask_b0 ^ mask_b2

    ensemble = (
        (fused >= THRESHOLD) & valid
    )

    binary = np.full(
        x.shape, 255, dtype=np.uint8
    )

    binary[valid] = ensemble[valid].astype(
        np.uint8
    )

    save_raster(
        output / "ensemble_probability.tif",
        fused, profile, "float32", -9999.0
    )

    save_raster(
        output / "ensemble_disagreement.tif",
        disagreement, profile, "float32", -9999.0
    )

    save_raster(
        output / "ensemble_mask.tif",
        binary, profile, "uint8", 255
    )

    valid_count = int(valid.sum())

    report = {
        "model": "MarineGuard Ensemble V3",
        "input": str(raster),
        "threshold": THRESHOLD,
        "weights": {
            "B0": B0_WEIGHT,
            "B2": B2_WEIGHT
        },
        "valid_pixels": valid_count,
        "b0_candidate_pixels": int(mask_b0.sum()),
        "b2_candidate_pixels": int(mask_b2.sum()),
        "ensemble_candidate_pixels": int(
            ensemble.sum()
        ),
        "both_models_positive": int(
            consensus.sum()
        ),
        "either_model_positive": int(
            either_model.sum()
        ),
        "conflicting_predictions": int(
            conflicting.sum()
        ),
        "mean_score_disagreement": float(
            disagreement[valid].mean()
        ),
        "ensemble_candidate_fraction": float(
            ensemble.sum() / valid_count
        ),
        "verification": "unverified",
        "fusion_validated": False
    }

    (output / "ensemble_report.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print("\n=== ENSEMBLE AI COMPLETE ===")

    for key, value in report.items():
        print(f"{key}: {value}")

    print("\nResults:", output)


if __name__ == "__main__":
    main()
