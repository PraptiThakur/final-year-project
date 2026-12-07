from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from train_marineguard_segformer_b2 import (
    SARDataset,
    build_model,
    segmentation_loss,
)
from evaluate_marineguard_segformer import evaluate_rows

ROOT = Path(__file__).resolve().parent


class StrongSARDataset(SARDataset):
    def __getitem__(self, index):
        image, mask = super().__getitem__(index)
        image = image.clone()

        # SAR intensity augmentation.
        if random.random() < 0.5:
            image[0] = (
                image[0] + random.uniform(-0.05, 0.05)
            ).clamp(0, 1)

        if random.random() < 0.35:
            scale = random.uniform(0.9, 1.1)
            image[1] = (
                0.5 + (image[1] - 0.5) * scale
            ).clamp(0, 1)

        if random.random() < 0.3:
            image = (
                image + torch.randn_like(image) * 0.015
            ).clamp(0, 1)

        return image, mask


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--size", type=int, default=256)
    parser.add_argument("--lr", type=float, default=0.00006)
    parser.add_argument("--accumulation", type=int, default=4)
    parser.add_argument("--patience", type=int, default=10)
    args = parser.parse_args()

    if args.size % 32 != 0:
        parser.error("Size must be divisible by 32")
    if args.batch_size < 1:
        parser.error("Batch size must be positive")
    if args.accumulation < 1:
        parser.error("Accumulation must be positive")
    if args.epochs < 1 or args.patience < 1:
        parser.error("Epochs and patience must be positive")

    torch.manual_seed(42)
    np.random.seed(42)
    random.seed(42)

    source = ROOT / "data" / "sentinel1_source"
    manifest = (
        ROOT / "data" / "sentinel1_training"
        / "metadata" / "manifest.csv"
    )

    with manifest.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    splits = {
        name: [r for r in rows if r["split"] == name]
        for name in ("train", "val", "test")
    }

    assert all(splits.values()), "Empty dataset split"

    groups = {
        name: {r["source_group"] for r in items}
        for name, items in splits.items()
    }

    assert not (
        groups["train"] & groups["val"]
        or groups["train"] & groups["test"]
        or groups["val"] & groups["test"]
    ), "Source-group leakage detected"

    print("Dataset:", {
        k: len(v) for k, v in splits.items()
    }, flush=True)

    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )
    print("Device:", device, flush=True)

    dataset = StrongSARDataset(
        splits["train"], source, size=args.size
    )

    loader = DataLoader(
        dataset,
        batch_size=args.batch_size,
        shuffle=True,
        num_workers=0,
        pin_memory=(device.type == "cuda")
    )

    model = build_model().to(device)

    optimizer = torch.optim.AdamW(
        [
            {
                "params": model.segformer.parameters(),
                "lr": args.lr,
            },
            {
                "params": model.decode_head.parameters(),
                "lr": args.lr * 3,
            },
        ],
        weight_decay=0.01,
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
        output / "marineguard_segformer_b2_strong.pt"
    )

    best_iou = -1.0
    best_epoch = 0
    stale_epochs = 0

    for epoch in range(1, args.epochs + 1):
        model.train()
        optimizer.zero_grad(set_to_none=True)

        total_loss = 0.0
        total_samples = 0

        for step, (images, masks) in enumerate(loader):
            images = images.to(device, non_blocking=True)
            masks = masks.to(device, non_blocking=True)

            with torch.autocast(
                device_type="cuda",
                enabled=(device.type == "cuda")
            ):
                logits = model(pixel_values=images).logits
                raw_loss = segmentation_loss(logits, masks)

            remaining = len(loader) % args.accumulation
            if remaining and step >= len(loader) - remaining:
                divisor = remaining
            else:
                divisor = args.accumulation

            scaler.scale(raw_loss / divisor).backward()

            last_batch = (step + 1 == len(loader))
            should_update = (
                (step + 1) % args.accumulation == 0
                or last_batch
            )

            if should_update:
                scaler.unscale_(optimizer)

                torch.nn.utils.clip_grad_norm_(
                    model.parameters(), max_norm=1.0
                )

                scaler.step(optimizer)
                scaler.update()
                optimizer.zero_grad(set_to_none=True)

            total_loss += raw_loss.item() * len(images)
            total_samples += len(images)

        scheduler.step()

        validation, group_results = evaluate_rows(
            model,
            splits["val"],
            source,
            device,
            patch=args.size,
            stride=args.size // 2,
            batch_size=args.batch_size,
            threshold=0.5,
        )

        print(
            f"Epoch {epoch:02}/{args.epochs} "
            f"loss={total_loss / max(total_samples, 1):.4f} "
            f"native_val={validation}",
            flush=True,
        )

        print(
            "GROUP IOU:",
            {
                r["source_group"]: r["iou"]
                for r in group_results
            },
            flush=True,
        )

        if validation["iou"] > best_iou:
            best_iou = validation["iou"]
            best_epoch = epoch
            stale_epochs = 0

            torch.save(
                {
                    "model_state_dict": model.state_dict(),
                    "config": model.config.to_dict(),
                    "epoch": epoch,
                    "val_metrics": validation,
                    "input_size": args.size,
                    "input_channels": 2,
                    "normalization":
                        "absolute_and_scene_relative",
                    "mask_rule": "value>0",
                    "polarization": "unknown",
                    "model": "SegFormer-B2",
                    "variant": "strong",
                },
                checkpoint_path,
            )

            print(
                "NEW BEST CHECKPOINT:",
                checkpoint_path,
                flush=True,
            )
        else:
            stale_epochs += 1

        if stale_epochs >= args.patience:
            print("Early stopping triggered.", flush=True)
            break

    print("BEST NATIVE VALIDATION IoU:", best_iou)
    print("BEST EPOCH:", best_epoch)
    print("CHECKPOINT:", checkpoint_path)
    print("Held-out test set not evaluated.")


if __name__ == "__main__":
    main()
