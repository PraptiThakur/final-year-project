from __future__ import annotations
import argparse
import csv
import random
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from torch.utils.data import Dataset, DataLoader
from transformers import SegformerForSemanticSegmentation

from evaluate_marineguard_segformer import (
    normalize_sar, evaluate_rows
)

ROOT = Path(__file__).resolve().parent


class SARDataset(Dataset):
    def __init__(self, rows, source, size=256, repeats=8):
        self.rows = rows
        self.source = source
        self.size = size
        self.repeats = repeats

    def __len__(self):
        return len(self.rows) * self.repeats

    def __getitem__(self, index):
        import rasterio

        row = self.rows[index // self.repeats]
        sid = row["sample_id"]

        path = (
            self.source / "RASTER" / "IMG-TIFF" /
            "16-BIT" / f"{sid}.tiff"
        )
        mask_path = (
            self.source / "IMAGES" / "LABELS-1D" /
            f"{sid}_1D.png"
        )

        with rasterio.open(path) as ds:
            raw = ds.read(1).astype(np.float32)

        mask = (
            np.asarray(Image.open(mask_path)) > 0
        ).astype(np.uint8)

        if raw.shape != mask.shape:
            raise ValueError(f"Shape mismatch: {sid}")

        image = normalize_sar(raw)

        _, h, w = image.shape
        size = self.size

        if h < size or w < size:
            raise ValueError(f"Image too small: {sid}")

        if random.random() < 0.65 and mask.any():
            ys, xs = np.where(mask > 0)
            j = random.randrange(len(ys))
            cy, cx = int(ys[j]), int(xs[j])
            y = max(0, min(
                h-size, cy-random.randrange(size)
            ))
            x = max(0, min(
                w-size, cx-random.randrange(size)
            ))
        else:
            y = random.randrange(h-size+1)
            x = random.randrange(w-size+1)

        image = image[:, y:y+size, x:x+size]
        mask = mask[y:y+size, x:x+size]

        if random.random() < 0.5:
            image = np.flip(image, axis=1)
            mask = np.flip(mask, axis=0)

        if random.random() < 0.5:
            image = np.flip(image, axis=2)
            mask = np.flip(mask, axis=1)

        return (
            torch.from_numpy(
                np.array(image, dtype=np.float32, copy=True)
            ),
            torch.from_numpy(
                np.array(mask, dtype=np.int64, copy=True)
            )
        )


def build_model():
    model = SegformerForSemanticSegmentation.from_pretrained(
        "nvidia/segformer-b2-finetuned-ade-512-512",
        num_labels=2,
        ignore_mismatched_sizes=True,
        id2label={0: "background", 1: "oil_spill"},
        label2id={"background": 0, "oil_spill": 1}
    )

    old = model.segformer.encoder.patch_embeddings[0].proj

    replacement = torch.nn.Conv2d(
        in_channels=2,
        out_channels=old.out_channels,
        kernel_size=old.kernel_size,
        stride=old.stride,
        padding=old.padding,
        bias=(old.bias is not None)
    )

    with torch.no_grad():
        replacement.weight.copy_(
            old.weight.mean(dim=1, keepdim=True)
            .repeat(1, 2, 1, 1) * 1.5
        )
        if old.bias is not None:
            replacement.bias.copy_(old.bias)

    model.segformer.encoder.patch_embeddings[0].proj = replacement
    model.config.num_channels = 2
    return model


def segmentation_loss(logits, target):
    logits = F.interpolate(
        logits,
        size=target.shape[-2:],
        mode="bilinear",
        align_corners=False
    )

    binary_logits = logits[:, 1] - logits[:, 0]
    binary_target = target.float()

    bce = F.binary_cross_entropy_with_logits(
        binary_logits.float(), binary_target
    )

    probability = torch.sigmoid(binary_logits.float())
    numerator = 2 * (
        probability * binary_target
    ).sum(dim=(1, 2)) + 1
    denominator = (
        probability + binary_target
    ).sum(dim=(1, 2)) + 1

    dice_loss = 1 - numerator / denominator
    return bce + dice_loss.mean()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--epochs", type=int, default=25)
    p.add_argument("--batch-size", type=int, default=1)
    p.add_argument("--size", type=int, default=256)
    p.add_argument("--lr", type=float, default=0.00006)
    args = p.parse_args()

    if args.size % 32 != 0:
        p.error("Patch size must be divisible by 32")

    torch.manual_seed(42)
    np.random.seed(42)
    random.seed(42)

    source = ROOT / "data" / "sentinel1_source"
    manifest = (
        ROOT / "data" / "sentinel1_training" /
        "metadata" / "manifest.csv"
    )

    with manifest.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    splits = {
        split: [
            row for row in rows
            if row["split"] == split
        ]
        for split in ("train", "val", "test")
    }

    groups = {
        split: {
            row["source_group"] for row in subset
        }
        for split, subset in splits.items()
    }

    assert all(splits.values())
    assert not (
        groups["train"] & groups["val"] or
        groups["train"] & groups["test"] or
        groups["val"] & groups["test"]
    ), "Source-group leakage detected"

    print(
        "Dataset splits:",
        {k: len(v) for k, v in splits.items()}
    )

    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )
    print("Device:", device)

    loader = DataLoader(
        SARDataset(
            splits["train"], source,
            size=args.size
        ),
        batch_size=args.batch_size,
        shuffle=True,
        num_workers=0,
        pin_memory=(device.type == "cuda")
    )

    model = build_model().to(device)

    optimizer = torch.optim.AdamW(
        model.parameters(), lr=args.lr,
        weight_decay=0.01
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=args.epochs
    )

    scaler = torch.amp.GradScaler(
        "cuda", enabled=(device.type == "cuda")
    )

    output = ROOT / "outputs" / "sentinel1_model_b2"
    output.mkdir(parents=True, exist_ok=True)

    checkpoint_path = (
        output / "marineguard_segformer_b2.pt"
    )

    best_iou = -1.0
    best_epoch = 0

    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        samples = 0

        for images, masks in loader:
            images = images.to(device)
            masks = masks.to(device)

            optimizer.zero_grad(set_to_none=True)

            with torch.autocast(
                device_type="cuda",
                enabled=(device.type == "cuda")
            ):
                logits = model(
                    pixel_values=images
                ).logits
                loss = segmentation_loss(logits, masks)

            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()

            total_loss += loss.item() * len(images)
            samples += len(images)

        scheduler.step()

        validation, _ = evaluate_rows(
            model,
            splits["val"],
            source,
            device,
            patch=args.size,
            stride=args.size // 2,
            batch_size=args.batch_size,
            threshold=0.5
        )

        print(
            f"Epoch {epoch:02}/{args.epochs} "
            f"train_loss={total_loss/max(samples,1):.4f} "
            f"native_val={validation}",
            flush=True
        )

        if validation["iou"] > best_iou:
            best_iou = validation["iou"]
            best_epoch = epoch

            torch.save({
                "model_state_dict": model.state_dict(),
                "config": model.config.to_dict(),
                "epoch": epoch,
                "val_metrics": validation,
                "input_size": args.size,
                "input_channels": 2,
                "normalization": "absolute_and_scene_relative",
                "mask_rule": "value>0",
                "polarization": "unknown",
                "model": "SegFormer-B2"
            }, checkpoint_path)

            print(
                "Saved best checkpoint:",
                checkpoint_path,
                flush=True
            )

    print(
        "BEST NATIVE VALIDATION IoU:",
        best_iou,
        "EPOCH:", best_epoch
    )
    print("Checkpoint:", checkpoint_path)
    print("Held-out test set not evaluated.")


if __name__ == "__main__":
    main()
