from pathlib import Path
import json

import numpy as np
import rasterio
from PIL import Image

base = Path("backend/AI_model/outputs/sentinel1_calibrated")

source = base / "mumbai_vv_georeferenced.tif"
output = base / "mumbai_satellite_overlay.png"
metadata = base / "mumbai_satellite_overlay.json"

with rasterio.open(source) as src:
    image = src.read(1)
    valid = np.isfinite(image) & (image != src.nodata)

    if not valid.any():
        raise RuntimeError("No valid radar pixels")

    # Fixed display range, not scientific normalization.
    minimum_db = -30.0
    maximum_db = -10.0

    normalized = np.clip(
        (image - minimum_db) /
        (maximum_db - minimum_db),
        0,
        1
    )

    grayscale = (normalized * 255).astype(np.uint8)

    rgba = np.zeros(
        (src.height, src.width, 4),
        dtype=np.uint8
    )

    rgba[:, :, 0] = grayscale
    rgba[:, :, 1] = grayscale
    rgba[:, :, 2] = grayscale
    rgba[:, :, 3] = np.where(valid, 220, 0).astype(np.uint8)

    Image.fromarray(rgba, "RGBA").save(output)

    bounds = src.bounds

    info = {
        "image": output.name,
        "scene_id": (
            "S1D_IW_GRDH_1SDV_20261117T010237_"
            "20261117T010308_005500_00A83B_AA2E_COG"
        ),
        "bounds": [
            [bounds.bottom, bounds.left],
            [bounds.top, bounds.right]
        ],
        "width": src.width,
        "height": src.height,
        "polarization": "VV",
        "display_range_db": [minimum_db, maximum_db],
        "georeferencing": "approximate five-GCP warp"
    }

metadata.write_text(json.dumps(info, indent=2))

print("Overlay created:", output)
print("Metadata created:", metadata)
print("Leaflet bounds:", info["bounds"])
print("Valid pixels:", int(valid.sum()))
