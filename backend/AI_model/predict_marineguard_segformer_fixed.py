from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
import torch
from PIL import Image
from rasterio.enums import Resampling
from transformers import SegformerConfig, SegformerForSemanticSegmentation

from evaluate_marineguard_segformer import (
    normalize_sar,
    predict_scene,
)

ROOT = Path(__file__).resolve().parent


def load_model(checkpoint_path, device):
    checkpoint = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=True,
    )

    if checkpoint.get("input_channels") != 2:
        raise ValueError("Expected a two-channel SegFormer checkpoint")

    config = SegformerConfig.from_dict(
        checkpoint["config"]
    )

    model = SegformerForSemanticSegmentation(config)
    model.load_state_dict(checkpoint["model_state_dict"])
    model.to(device)
    model.eval()

    return model, checkpoint



def write_geotiff(path, array, profile, dtype, nodata=None):
    settings = profile.copy()

    # Remove inherited source block settings.
    for key in (
        "blockxsize",
        "blockysize",
        "tiled",
        "interleave",
        "photometric",
    ):
        settings.pop(key, None)

    height, width = array.shape

    settings.update(
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype=dtype,
        compress="deflate",
        nodata=nodata,
    )

    # Use valid GeoTIFF tiles only when dimensions permit.
    if width >= 256 and height >= 256:
        settings.update(
            tiled=True,
            blockxsize=256,
            blockysize=256,
        )
    else:
        settings.update(tiled=False)

    with rasterio.open(path, "w", **settings) as dst:
        dst.write(array.astype(dtype), 1)


def make_overlay(image, probability, threshold, output):
    background = np.uint8(
        np.clip(image[1] * 255, 0, 255)
    )
    rgb = np.repeat(
        background[:, :, None], 3, axis=2
    )

    # Yellow: candidate oil spill.
    detected = probability >= threshold

    rgb = rgb.astype(np.float32)
    rgb[detected] = (
        0.35 * rgb[detected]
        + 0.65 * np.array([255, 190, 0])
    )

    Image.fromarray(
        np.uint8(np.clip(rgb, 0, 255))
    ).save(output)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=(
            ROOT / "outputs" / "sentinel1_calibrated"
            / "mumbai_vv_sigma0_db.tif"
        ),
    )

    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=(
            ROOT / "outputs" / "sentinel1_model"
            / "marineguard_segformer_b0_strong.pt"
        ),
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=(
            ROOT / "outputs"
            / "segformer_mumbai_inference_fixed"
        ),
    )

    parser.add_argument(
        "--threshold",
        type=float,
        default=0.5,
    )

    parser.add_argument(
        "--stride",
        type=int,
        default=128,
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=1,
    )

    parser.add_argument(
        "--max-pixels",
        type=int,
        default=12000000,
        help="Safety limit for full-scene RAM usage",
    )

    args = parser.parse_args()

    if not 0 <= args.threshold <= 1:
        parser.error("Threshold must be between 0 and 1")

    if args.batch_size < 1:
        parser.error("Batch size must be positive")

    if not args.input.is_file():
        raise FileNotFoundError(
            f"Satellite image not found: {args.input}"
        )

    if not args.checkpoint.is_file():
        raise FileNotFoundError(
            f"SegFormer checkpoint not found: {args.checkpoint}"
        )

    args.output.mkdir(
        parents=True,
        exist_ok=True,
    )

    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )

    print("Device:", device, flush=True)
    print("Loading SegFormer checkpoint...", flush=True)

    model, checkpoint = load_model(
        args.checkpoint, device
    )

    patch_size = int(checkpoint["input_size"])

    if not 0 < args.stride <= patch_size:
        parser.error(
            "Stride must be positive and no larger than patch size"
        )

    print(
        "Checkpoint epoch:",
        checkpoint.get("epoch"),
        flush=True,
    )

    print(
        "Validation metrics:",
        checkpoint.get("val_metrics"),
        flush=True,
    )

    print("Reading Mumbai Sentinel-1 scene...", flush=True)

    with rasterio.open(args.input) as src:
        width = src.width
        height = src.height
        pixel_count = width * height

        print(
            f"Scene dimensions: {width} x {height}",
            flush=True,
        )
        print("CRS:", src.crs, flush=True)

        if src.crs is None:
            raise ValueError(
                "Input has no CRS; cannot create "
                "georeferenced detection products"
            )

        if min(width, height) < patch_size:
            raise ValueError(
                "Scene is smaller than the model patch size"
            )

        if pixel_count > args.max_pixels:
            raise RuntimeError(
                f"Scene has {pixel_count:,} pixels, "
                f"exceeding the {args.max_pixels:,}-pixel "
                "RAM safety limit. Use a smaller "
                "georeferenced crop or implement "
                "windowed inference."
            )

        raw = src.read(
            1,
            masked=True,
        )

        valid_mask = ~np.ma.getmaskarray(raw)

        raw = np.asarray(
            raw.filled(np.nan),
            dtype=np.float32,
        )

        profile = src.profile.copy()
        bounds = src.bounds

    if not np.any(valid_mask & np.isfinite(raw)):
        raise ValueError("No valid SAR pixels found")

    # Exclude source no-data pixels before normalization.
    # Training used finite pixels from each full SAR scene.
    # We retain that normalization for valid satellite pixels.
    valid_values = raw[valid_mask & np.isfinite(raw)]

    if valid_values.size == 0:
        raise ValueError("No valid satellite pixels")

    median = float(np.median(valid_values))
    p05, p95 = np.percentile(valid_values, [5, 95])
    scale = max(float(p95 - p05), 1e-6)

    clean = np.where(valid_mask, raw, median)
    clean = np.nan_to_num(
        clean, nan=median, posinf=median, neginf=median
    )

    absolute = np.clip(
        (clean + 40.0) / 40.0, 0, 1
    )

    relative = np.clip(
        0.5 + (clean - median) / scale, 0, 1
    )

    image = np.stack(
        [absolute, relative], axis=0
    ).astype(np.float32)

    print(
        "Valid SAR median:", round(median, 4),
        "P05:", round(float(p05), 4),
        "P95:", round(float(p95), 4),
        flush=True
    )

    print(
        "Running overlapping SegFormer inference...",
        flush=True,
    )

    probability = predict_scene(
        model,
        image,
        device,
        patch=patch_size,
        stride=args.stride,
        batch_size=args.batch_size,
    )

    probability = probability.astype(np.float32)

    # No-data regions must never become candidate detections.
    valid_mask &= np.isfinite(raw)

    probability[~valid_mask] = 0.0

    detected = (
        (probability >= args.threshold)
        & valid_mask
    )

    binary_mask = detected.astype(np.uint8)

    probability_path = (
        args.output / "mumbai_oil_probability.tif"
    )

    mask_path = (
        args.output / "mumbai_oil_mask.tif"
    )

    overlay_path = (
        args.output / "mumbai_oil_overlay.png"
    )

    metadata_path = (
        args.output / "mumbai_inference_metadata.json"
    )

    write_geotiff(
        probability_path,
        probability,
        profile,
        "float32",
        nodata=None,
    )

    write_geotiff(
        mask_path,
        binary_mask,
        profile,
        "uint8",
        nodata=255,
    )

    # Explicitly mark invalid input regions as no-data.
    with rasterio.open(probability_path, "r+") as dst:
        dst.write_mask(
            (valid_mask.astype(np.uint8) * 255)
        )

    with rasterio.open(mask_path, "r+") as dst:
        dst.write_mask(
            (valid_mask.astype(np.uint8) * 255)
        )

    make_overlay(
        image,
        probability,
        args.threshold,
        overlay_path,
    )

    valid_count = int(valid_mask.sum())
    detected_count = int(detected.sum())

    metadata = {
        "model": "SegFormer-B0 Strong",
        "checkpoint_epoch": checkpoint.get("epoch"),
        "checkpoint_validation_metrics": checkpoint.get(
            "val_metrics"
        ),
        "input": str(args.input),
        "polarization": "VV",
        "input_units_assumed": "sigma0_dB",
        "training_polarization": "unknown",
        "threshold": args.threshold,
        "width": width,
        "height": height,
        "crs": str(profile.get("crs")),
        "bounds": [
            bounds.left,
            bounds.bottom,
            bounds.right,
            bounds.top,
        ],
        "valid_pixels": valid_count,
        "candidate_pixels": detected_count,
        "candidate_pixel_fraction": (
            detected_count / valid_count
            if valid_count else 0
        ),
        "warning": (
            "Unverified candidate dark-spot segmentation. "
            "Not confirmed oil-spill detection. "
            "Training polarization is unknown and "
            "real-scene domain shift has not been validated."
        ),
    }

    metadata_path.write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )

    print("\n========== INFERENCE COMPLETE ==========")
    print("Valid pixels:", valid_count)
    print("Candidate pixels:", detected_count)
    print(
        "Candidate pixel fraction:",
        round(metadata["candidate_pixel_fraction"], 6),
    )
    print("Probability GeoTIFF:", probability_path)
    print("Binary mask GeoTIFF:", mask_path)
    print("Overlay PNG:", overlay_path)
    print("Metadata:", metadata_path)


if __name__ == "__main__":
    main()
