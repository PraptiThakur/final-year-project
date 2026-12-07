from pathlib import Path

import py7zr
import tifffile
import numpy as np

archive = Path(
    "ml/data/archives/01_Train_Val_Oil_Spill_mask.7z"
)
destination = Path("ml/data/extracted/masks")

destination.mkdir(parents=True, exist_ok=True)

print("Extracting mask archive...")

with py7zr.SevenZipFile(archive, mode="r") as z:
    z.extractall(path=destination)

files = sorted(
    p for p in destination.rglob("*")
    if p.suffix.lower() in {".tif", ".tiff"}
)

print("TIFF masks found:", len(files))

if not files:
    raise RuntimeError("No TIFF masks found")

for path in files[:5]:
    image = tifffile.imread(path)

    print()
    print("File:", path.name)
    print("Shape:", image.shape)
    print("Data type:", image.dtype)
    print("Unique values:", np.unique(image).tolist())
