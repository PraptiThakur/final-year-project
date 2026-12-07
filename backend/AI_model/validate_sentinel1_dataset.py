from pathlib import Path

BASE = Path(
    "backend/AI_model/data/sentinel1_training"
)

images = BASE / "images"
masks = BASE / "masks"

image_files = {
    p.stem: p
    for p in images.iterdir()
    if p.suffix.lower() in {".tif", ".tiff", ".png"}
}

mask_files = {
    p.stem: p
    for p in masks.iterdir()
    if p.suffix.lower() in {".tif", ".tiff", ".png"}
}

matched = set(image_files) & set(mask_files)

missing_masks = set(image_files) - set(mask_files)
missing_images = set(mask_files) - set(image_files)

print("\n=== SENTINEL-1 DATASET VALIDATION ===")
print("Images:", len(image_files))
print("Masks:", len(mask_files))
print("Matched pairs:", len(matched))
print("Missing masks:", len(missing_masks))
print("Missing images:", len(missing_images))

if not matched:
    print("\nNo labeled training pairs available yet.")
    print("Download and prepare a labeled Sentinel-1 dataset first.")
else:
    print("\nMatched files:")
    for name in sorted(matched)[:10]:
        print(name)
