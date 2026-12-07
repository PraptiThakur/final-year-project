from __future__ import annotations
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import rasterio
import torch
import torch.nn.functional as F
from PIL import Image
from transformers import SegformerConfig, SegformerForSemanticSegmentation

ROOT = Path(__file__).resolve().parent


def normalize_sar(raw):
    valid = raw[np.isfinite(raw)]
    if valid.size == 0:
        raise ValueError("SAR image contains no finite pixels")

    median = float(np.median(valid))
    p05, p95 = np.percentile(valid, [5, 95])
    scale = max(float(p95 - p05), 1e-6)

    raw = np.nan_to_num(
        raw, nan=median, posinf=median, neginf=median
    )

    absolute = np.clip((raw + 40) / 40, 0, 1)
    relative = np.clip(
        0.5 + (raw - median) / scale, 0, 1
    )

    return np.stack(
        [absolute, relative], axis=0
    ).astype(np.float32)


def positions(length, patch, stride):
    if length < patch:
        raise ValueError("Image is smaller than patch size")
    values = list(range(0, length - patch + 1, stride))
    if values[-1] != length - patch:
        values.append(length - patch)
    return values


def load_scene(row, source):
    sid = row["sample_id"]

    image_path = (
        source / "RASTER" / "IMG-TIFF" /
        "16-BIT" / f"{sid}.tiff"
    )
    mask_path = (
        source / "IMAGES" / "LABELS-1D" /
        f"{sid}_1D.png"
    )

    with rasterio.open(image_path) as ds:
        raw = ds.read(1).astype(np.float32)

    mask = np.asarray(Image.open(mask_path)) > 0

    if raw.shape != mask.shape:
        raise ValueError(f"Shape mismatch: {sid}")

    return normalize_sar(raw), mask


def predict_scene(model, image, device, patch=256,
                  stride=128, batch_size=1):
    _, height, width = image.shape
    probs = np.zeros((height, width), np.float32)
    counts = np.zeros((height, width), np.float32)

    windows = [
        (y, x)
        for y in positions(height, patch, stride)
        for x in positions(width, patch, stride)
    ]

    model.eval()

    with torch.inference_mode():
        for start in range(0, len(windows), batch_size):
            batch = windows[start:start + batch_size]
            patches = np.stack([
                image[:, y:y+patch, x:x+patch]
                for y, x in batch
            ])

            tensor = torch.from_numpy(
                np.array(patches, copy=True)
            ).to(device)

            with torch.autocast(
                device_type="cuda",
                enabled=(device.type == "cuda")
            ):
                logits = model(pixel_values=tensor).logits
                logits = F.interpolate(
                    logits,
                    size=(patch, patch),
                    mode="bilinear",
                    align_corners=False
                )
                predictions = torch.softmax(
                    logits.float(), dim=1
                )[:, 1]

            predictions = predictions.cpu().numpy()

            for (y, x), pred in zip(batch, predictions):
                probs[y:y+patch, x:x+patch] += pred
                counts[y:y+patch, x:x+patch] += 1

    if np.any(counts == 0):
        raise RuntimeError("Incomplete image coverage")

    return probs / counts


def metrics(tp, fp, fn):
    return {
        "iou": round(tp / max(tp+fp+fn, 1), 5),
        "dice": round(2*tp / max(2*tp+fp+fn, 1), 5),
        "precision": round(tp / max(tp+fp, 1), 5),
        "recall": round(tp / max(tp+fn, 1), 5)
    }


def evaluate_rows(model, rows, source, device,
                  patch=256, stride=128,
                  batch_size=1, threshold=0.5,
                  output=None, save_visuals=0,
                  split="val"):
    totals = [0, 0, 0]
    groups = defaultdict(lambda: [0, 0, 0])
    records = []

    for index, row in enumerate(rows):
        image, target = load_scene(row, source)

        probability = predict_scene(
            model, image, device,
            patch, stride, batch_size
        )
        prediction = probability >= threshold

        tp = int(np.count_nonzero(prediction & target))
        fp = int(np.count_nonzero(prediction & ~target))
        fn = int(np.count_nonzero(~prediction & target))

        for i, value in enumerate((tp, fp, fn)):
            totals[i] += value
            groups[row["source_group"]][i] += value

        result = {
            "sample_id": row["sample_id"],
            "source_group": row["source_group"],
            "tp": tp, "fp": fp, "fn": fn,
            **metrics(tp, fp, fn)
        }
        records.append(result)

        if output is not None:
            print(
                f"{split.upper()} {index+1}/{len(rows)} "
                f"{row['sample_id']} "
                f"IoU={result['iou']:.4f}",
                flush=True
            )

            if index < save_visuals:
                gray = np.uint8(image[1] * 255)
                original = np.repeat(
                    gray[:, :, None], 3, axis=2
                )
                truth_rgb = original.copy()
                pred_rgb = original.copy()
                error_rgb = np.zeros_like(original)

                truth_rgb[target] = [255, 210, 0]
                pred_rgb[prediction] = [255, 210, 0]
                error_rgb[prediction & target] = [0, 190, 80]
                error_rgb[prediction & ~target] = [230, 50, 50]
                error_rgb[~prediction & target] = [40, 110, 255]

                comparison = np.concatenate(
                    [original, truth_rgb, pred_rgb, error_rgb],
                    axis=1
                )
                Image.fromarray(comparison).save(
                    output / f"{split}_{row['sample_id']}.png"
                )

    group_records = [
        {
            "source_group": group,
            "tp": values[0],
            "fp": values[1],
            "fn": values[2],
            **metrics(*values)
        }
        for group, values in sorted(groups.items())
    ]

    if output is not None:
        for filename, data in (
            (f"{split}_per_scene.csv", records),
            (f"{split}_per_group.csv", group_records)
        ):
            if data:
                with (output / filename).open(
                    "w", newline="", encoding="utf-8"
                ) as f:
                    writer = csv.DictWriter(
                        f, fieldnames=list(data[0].keys())
                    )
                    writer.writeheader()
                    writer.writerows(data)

    return metrics(*totals), group_records


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["val", "test"],
                   default="val")
    p.add_argument("--batch-size", type=int, default=1)
    p.add_argument("--stride", type=int, default=128)
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--save-visuals", type=int, default=8)
    args = p.parse_args()

    checkpoint_path = (
        ROOT / "outputs" / "sentinel1_model_b2" /
        "marineguard_segformer_b2_strong.pt"
    )
    checkpoint = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=True
    )

    config = SegformerConfig.from_dict(
        checkpoint["config"]
    )
    model = SegformerForSemanticSegmentation(config)
    model.load_state_dict(checkpoint["model_state_dict"])

    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )
    model.to(device).eval()

    patch = int(checkpoint["input_size"])

    if not 0 < args.stride <= patch:
        p.error("Invalid stride")
    if not 0 <= args.threshold <= 1:
        p.error("Invalid threshold")
    if args.batch_size < 1:
        p.error("Batch size must be positive")

    source = ROOT / "data" / "sentinel1_source"
    manifest = (
        ROOT / "data" / "sentinel1_training" /
        "metadata" / "manifest.csv"
    )

    with manifest.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    selected = [
        row for row in rows
        if row["split"] == args.split
    ]

    output = (
        ROOT / "outputs" / "sentinel1_model_b2" /
        f"segformer_b0_strong_{args.split}_threshold_{args.threshold:g}"
    )
    output.mkdir(parents=True, exist_ok=True)

    overall, groups = evaluate_rows(
        model, selected, source, device,
        patch=patch,
        stride=args.stride,
        batch_size=args.batch_size,
        threshold=args.threshold,
        output=output,
        save_visuals=args.save_visuals,
        split=args.split
    )

    print("FULL-RES METRICS:", overall)
    print("GROUP METRICS:", json.dumps(groups, indent=2))
    print("Results saved to:", output)


if __name__ == "__main__":
    main()
