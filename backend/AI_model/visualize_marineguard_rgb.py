"""Visualize held-out predictions from MarineGuard RGB SmallUNet.

Run from the final-year-project root:
  python backend/AI_model/visualize_marineguard_rgb.py

No training, checkpoint modification, or threshold optimization occurs.
"""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont
import torch
from torch import nn
import torch.nn.functional as F


class Block(nn.Module):
    def __init__(self, c_in, c_out):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(c_in, c_out, 3, padding=1),
            nn.BatchNorm2d(c_out), nn.ReLU(inplace=True),
            nn.Conv2d(c_out, c_out, 3, padding=1),
            nn.BatchNorm2d(c_out), nn.ReLU(inplace=True),
        )

    def forward(self, x):
        return self.net(x)


class SmallUNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.e1, self.e2, self.e3 = Block(3, 16), Block(16, 32), Block(32, 64)
        self.mid = Block(64, 128)
        self.d3, self.d2, self.d1 = Block(192, 64), Block(96, 32), Block(48, 16)
        self.out = nn.Conv2d(16, 1, 1)

    def forward(self, x):
        a = self.e1(x)
        b = self.e2(F.max_pool2d(a, 2))
        c = self.e3(F.max_pool2d(b, 2))
        z = self.mid(F.max_pool2d(c, 2))
        for skip, layer in [(c, self.d3), (b, self.d2), (a, self.d1)]:
            z = F.interpolate(z, size=skip.shape[-2:], mode="bilinear", align_corners=False)
            z = layer(torch.cat((z, skip), dim=1))
        return self.out(z)


def metrics(pred, gt):
    tp = int(np.logical_and(pred, gt).sum())
    fp = int(np.logical_and(pred, ~gt).sum())
    fn = int(np.logical_and(~pred, gt).sum())
    union = tp + fp + fn
    return {
        "iou": tp / union if union else 1.0,
        "dice": (2 * tp) / (2 * tp + fp + fn) if union else 1.0,
        "precision": tp / (tp + fp) if tp + fp else (1.0 if not gt.any() else 0.0),
        "recall": tp / (tp + fn) if tp + fn else 1.0,
        "tp": tp, "fp": fp, "fn": fn,
    }


def make_panel(image, gt, pred, sample_id, iou):
    h, w = image.shape[:2]
    gt_rgb = np.zeros((h, w, 3), dtype=np.uint8)
    gt_rgb[gt] = (255, 190, 30)
    pred_rgb = np.zeros((h, w, 3), dtype=np.uint8)
    pred_rgb[pred] = (255, 190, 30)
    comparison = np.zeros((h, w, 3), dtype=np.uint8)
    comparison[gt & pred] = (60, 205, 95)     # true positives
    comparison[pred & ~gt] = (240, 65, 65)    # false positives
    comparison[gt & ~pred] = (60, 145, 255)   # missed slick

    panels = [image, gt_rgb, pred_rgb, comparison]
    names = ["Original RGB", "Ground truth", "AI prediction", "TP green | FP red | FN blue"]
    label_h = 34
    footer_h = 36
    canvas = Image.new("RGB", (w * 4, h + label_h + footer_h), (20, 26, 34))
    draw = ImageDraw.Draw(canvas)
    for j, (panel, name) in enumerate(zip(panels, names)):
        canvas.paste(Image.fromarray(panel), (j * w, label_h))
        draw.text((j * w + 8, 10), name, fill="white")
    draw.text((12, h + label_h + 10), f"{sample_id} | IoU: {iou:.4f} | 256x256 evaluation", fill="white")
    return canvas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="backend/AI_model/data/sentinel1_training")
    parser.add_argument("--checkpoint", default="backend/AI_model/outputs/sentinel1_model/marineguard_sentinel1_rgb_v1.pt")
    parser.add_argument("--out", default="backend/AI_model/outputs/sentinel1_model/test_visualizations")
    parser.add_argument("--limit", type=int, default=0, help="0 means all test tiles")
    args = parser.parse_args()

    root = Path(args.root)
    checkpoint_path = Path(args.checkpoint)
    manifest_path = root / "metadata" / "manifest.csv"
    if not manifest_path.is_file():
        sys.exit(f"Missing manifest: {manifest_path}\nRun from the final-year-project root.")
    if not checkpoint_path.is_file():
        sys.exit(f"Missing model checkpoint: {checkpoint_path}")

    rows = pd.read_csv(manifest_path)
    rows = rows[rows["split"] == "test"].copy()
    if rows.empty:
        sys.exit("No held-out test rows in manifest.csv")
    if args.limit > 0:
        rows = rows.head(args.limit)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    if int(checkpoint.get("input_channels", 3)) != 3:
        sys.exit("This visualization script requires the RGB 3-channel checkpoint")
    size = int(checkpoint.get("input_size", 256))
    threshold = float(checkpoint.get("threshold", 0.5))
    model = SmallUNet().to(device)
    model.load_state_dict(checkpoint["model_state_dict"], strict=True)
    model.eval()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    report = []
    totals = {"tp": 0, "fp": 0, "fn": 0}
    for _, row in rows.iterrows():
        sample_id = str(row["sample_id"])
        image_path = root / str(row["image_path"])
        mask_path = root / str(row["mask_path"])
        if not image_path.is_file() or not mask_path.is_file():
            sys.exit(f"Missing image or mask for {sample_id}: {image_path}, {mask_path}")

        with Image.open(image_path) as im:
            image = np.asarray(im.convert("RGB").resize((size, size), Image.Resampling.BILINEAR), dtype=np.uint8).copy()
        with Image.open(mask_path) as im:
            gt = np.asarray(im.resize((size, size), Image.Resampling.NEAREST)) > 0

        tensor = torch.from_numpy(image.astype(np.float32).transpose(2, 0, 1).copy() / 255.0)[None].to(device)
        with torch.inference_mode():
            probs = torch.sigmoid(model(tensor))[0, 0].cpu().numpy()
        pred = probs >= threshold
        score = metrics(pred, gt)
        for key in totals:
            totals[key] += score[key]
        report.append({"sample_id": sample_id, "gt_positive_pixels": int(gt.sum()), "pred_positive_pixels": int(pred.sum()), **score})
        panel = make_panel(image, gt, pred, sample_id, score["iou"])
        panel.save(out / f"{sample_id}_comparison.png")
        print(f"{sample_id}: IoU={score['iou']:.4f} Dice={score['dice']:.4f}", flush=True)

    with (out / "per_tile_metrics.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(report[0].keys()))
        writer.writeheader()
        writer.writerows(report)

    tp, fp, fn = totals["tp"], totals["fp"], totals["fn"]
    micro_iou = tp / max(1, tp + fp + fn)
    micro_dice = 2 * tp / max(1, 2 * tp + fp + fn)
    print(f"\nDevice: {device}")
    print(f"Checkpoint epoch: {checkpoint.get('epoch', 'unknown')} | Threshold: {threshold}")
    print(f"Tiles visualized: {len(report)}")
    print(f"Micro IoU: {micro_iou:.4f} | Micro Dice: {micro_dice:.4f}")
    print(f"Comparison images and per_tile_metrics.csv: {out.resolve()}")
    print("Note: this is test-set auditing, not a new training or threshold-selection run.")


if __name__ == "__main__":
    main()
