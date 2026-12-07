from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image
import rasterio
import torch

from train_marineguard_sar_v3 import SmallUNet


ROOT = Path(__file__).resolve().parent


def positions(length, patch, stride):
    result = list(range(0, length - patch + 1, stride))
    if result[-1] != length - patch:
        result.append(length - patch)
    return result


def predict_full_image(model, image, device, patch, stride, batch_size):
    _, height, width = image.shape

    probabilities = np.zeros((height, width), dtype=np.float32)
    counts = np.zeros((height, width), dtype=np.float32)

    windows = [
        (y, x)
        for y in positions(height, patch, stride)
        for x in positions(width, patch, stride)
    ]

    with torch.inference_mode():
        for start in range(0, len(windows), batch_size):
            batch_windows = windows[start:start + batch_size]

            patches = np.stack([
                image[:, y:y + patch, x:x + patch]
                for y, x in batch_windows
            ])

            tensor = torch.from_numpy(
                np.array(patches, dtype=np.float32, copy=True)
            ).to(device)

            predictions = torch.sigmoid(model(tensor))
            predictions = predictions.cpu().numpy()[:, 0]

            for (y, x), prediction in zip(batch_windows, predictions):
                probabilities[y:y + patch, x:x + patch] += prediction
                counts[y:y + patch, x:x + patch] += 1

    if np.any(counts == 0):
        raise RuntimeError("Some image pixels were not evaluated.")

    return probabilities / counts


def calculate_metrics(tp, fp, fn):
    return {
        "iou": round(tp / max(tp + fp + fn, 1), 5),
        "dice": round(2 * tp / max(2 * tp + fp + fn, 1), 5),
        "precision": round(tp / max(tp + fp, 1), 5),
        "recall": round(tp / max(tp + fn, 1), 5),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["val", "test", "both"], default="val")
    parser.add_argument("--stride", type=int, default=128)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--save-visuals", type=int, default=8)
    args = parser.parse_args()

    checkpoint_path = (
        ROOT / "outputs" / "sentinel1_model" /
        "marineguard_sar_2ch_v3.pt"
    )

    checkpoint = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=True
    )

    patch_size = int(checkpoint["input_size"])

    if not 0 < args.stride <= patch_size:
        parser.error("Stride must be between 1 and patch size.")

    if not 0 <= args.threshold <= 1:
        parser.error("Threshold must be between 0 and 1.")

    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )

    model = SmallUNet().to(device)
    model.load_state_dict(checkpoint["model_state_dict"])
    model.eval()

    source = ROOT / "data" / "sentinel1_source"

    manifest_path = (
        ROOT / "data" / "sentinel1_training" /
        "metadata" / "manifest.csv"
    )

    with manifest_path.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    output = (
        ROOT / "outputs" / "sentinel1_model" /
        "native_evaluation_v3"
    )
    output.mkdir(parents=True, exist_ok=True)

    splits = ["val", "test"] if args.split == "both" else [args.split]

    print("Device:", device)
    print("Patch size:", patch_size)
    print("Stride:", args.stride)
    print("Threshold:", args.threshold)

    for split in splits:
        selected = [r for r in rows if r["split"] == split]

        total_tp = total_fp = total_fn = 0
        group_totals = defaultdict(lambda: [0, 0, 0])
        records = []

        for index, row in enumerate(selected):
            sample_id = row["sample_id"]
            group = row["source_group"]

            image_path = (
                source / "RASTER" / "IMG-TIFF" /
                "16-BIT" / f"{sample_id}.tiff"
            )

            mask_path = (
                source / "IMAGES" / "LABELS-1D" /
                f"{sample_id}_1D.png"
            )

            with rasterio.open(image_path) as dataset:
                image = dataset.read(1).astype(np.float32)

            target = np.asarray(Image.open(mask_path)) > 0

            if image.shape != target.shape:
                raise ValueError(f"Shape mismatch: {sample_id}")

            valid = image[np.isfinite(image)]
            if valid.size == 0:
                raise ValueError(f"No valid SAR pixels: {sample_id}")
            median = float(np.median(valid))
            p05, p95 = np.percentile(valid, [5, 95])
            scale = max(float(p95 - p05), 1e-6)
            image = np.nan_to_num(
                image, nan=median, posinf=median, neginf=median
            )
            image = np.stack([
                np.clip((image + 40) / 40, 0, 1),
                np.clip(0.5 + (image - median) / scale, 0, 1)
            ], axis=0).astype(np.float32)

            probabilities = predict_full_image(
                model,
                image,
                device,
                patch_size,
                args.stride,
                args.batch_size
            )

            prediction = probabilities >= args.threshold

            tp = int(np.count_nonzero(prediction & target))
            fp = int(np.count_nonzero(prediction & ~target))
            fn = int(np.count_nonzero(~prediction & target))

            total_tp += tp
            total_fp += fp
            total_fn += fn

            group_totals[group][0] += tp
            group_totals[group][1] += fp
            group_totals[group][2] += fn

            metrics = calculate_metrics(tp, fp, fn)

            records.append({
                "sample_id": sample_id,
                "source_group": group,
                "tp": tp,
                "fp": fp,
                "fn": fn,
                **metrics
            })

            print(
                f"{split.upper()} {index + 1}/{len(selected)} "
                f"{sample_id} IoU={metrics['iou']:.4f} "
                f"Precision={metrics['precision']:.4f} "
                f"Recall={metrics['recall']:.4f}",
                flush=True
            )

            if index < args.save_visuals:
                gray = np.uint8(np.clip(image[1] * 255, 0, 255))
                original = np.repeat(gray[:, :, None], 3, axis=2)

                ground_truth = original.copy()
                ground_truth[target] = [255, 210, 0]

                predicted = original.copy()
                predicted[prediction] = [255, 210, 0]

                errors = np.zeros_like(original)
                errors[prediction & target] = [0, 190, 80]
                errors[prediction & ~target] = [230, 50, 50]
                errors[~prediction & target] = [40, 110, 255]

                comparison = np.concatenate(
                    [original, ground_truth, predicted, errors],
                    axis=1
                )

                Image.fromarray(comparison).save(
                    output / f"{split}_{sample_id}.png"
                )

        with (output / f"{split}_per_scene.csv").open(
            "w", newline="", encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(
                file, fieldnames=list(records[0].keys())
            )
            writer.writeheader()
            writer.writerows(records)

        group_records = []

        for group, (tp, fp, fn) in sorted(group_totals.items()):
            group_records.append({
                "source_group": group,
                "tp": tp,
                "fp": fp,
                "fn": fn,
                **calculate_metrics(tp, fp, fn)
            })

        with (output / f"{split}_per_group.csv").open(
            "w", newline="", encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(
                file, fieldnames=list(group_records[0].keys())
            )
            writer.writeheader()
            writer.writerows(group_records)

        print(
            f"\n{split.upper()} FULL-RES METRICS:",
            calculate_metrics(total_tp, total_fp, total_fn)
        )

        print(
            "GROUP METRICS:",
            json.dumps(group_records, indent=2)
        )

    print("\nResults saved to:", output)


if __name__ == "__main__":
    main()
