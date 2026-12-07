import json
from pathlib import Path

import numpy as np
import rasterio

from rasterio.control import GroundControlPoint
from rasterio.crs import CRS
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling

BASE = Path("backend/AI_model/outputs/sentinel1_calibrated")

geo = json.loads(
    (BASE / "mumbai_offshore_geolocation.json").read_text()
)

corners = geo["corners"]
center = geo["center"]

SIZE = 512
LAST = SIZE - 1
CRS_WGS84 = CRS.from_epsg(4326)
NODATA = -9999.0

locations = [
    (0, 0, corners[0]),
    (0, LAST, corners[1]),
    (LAST, LAST, corners[2]),
    (LAST, 0, corners[3]),
    (SIZE // 2, SIZE // 2, center),
]

gcps = [
    GroundControlPoint(
        row=row,
        col=col,
        x=coord[0],
        y=coord[1],
        z=0
    )
    for row, col, coord in locations
]

west = min(p[0] for p in corners)
east = max(p[0] for p in corners)
south = min(p[1] for p in corners)
north = max(p[1] for p in corners)

OUTPUT_SIZE = 640

dst_transform = from_bounds(
    west, south, east, north,
    OUTPUT_SIZE, OUTPUT_SIZE
)

for pol in ("vv", "vh"):
    print(f"\n=== GEOREFERENCING {pol.upper()} ===")

    input_path = BASE / f"mumbai_{pol}_sigma0_db.tif"
    output_path = BASE / f"mumbai_{pol}_georeferenced.tif"

    with rasterio.open(input_path) as src:
        image = src.read(1).astype(np.float32)

    if image.shape != (SIZE, SIZE):
        raise ValueError(
            f"Unexpected image shape: {image.shape}"
        )

    image = np.where(
        np.isfinite(image),
        image,
        NODATA
    ).astype(np.float32)

    with MemoryFile() as memfile:
        with memfile.open(
            driver="GTiff",
            width=SIZE,
            height=SIZE,
            count=1,
            dtype="float32",
            nodata=NODATA
        ) as temp:
            temp.write(image, 1)

            # Explicitly attach the geolocation control points.
            temp.gcps = (gcps, CRS_WGS84)

        with memfile.open() as source:
            source_gcps, source_gcp_crs = source.gcps

            print("Source GCP count:", len(source_gcps))
            print("Source GCP CRS:", source_gcp_crs)

            if len(source_gcps) != 5:
                raise RuntimeError("Source GCPs were not saved")

            if source_gcp_crs != CRS_WGS84:
                raise RuntimeError("Incorrect source GCP CRS")

            destination = np.full(
                (OUTPUT_SIZE, OUTPUT_SIZE),
                NODATA,
                dtype=np.float32
            )

            reproject(
                source=rasterio.band(source, 1),
                destination=destination,
                src_nodata=NODATA,
                dst_transform=dst_transform,
                dst_crs=CRS_WGS84,
                dst_nodata=NODATA,
                resampling=Resampling.bilinear,
                MAX_GCP_ORDER=1
            )

    valid = (
        np.isfinite(destination)
        & (destination != NODATA)
    )

    if not valid.any():
        raise RuntimeError(
            f"No valid pixels after {pol} reprojection"
        )

    with rasterio.open(
        output_path,
        "w",
        driver="GTiff",
        width=OUTPUT_SIZE,
        height=OUTPUT_SIZE,
        count=1,
        dtype="float32",
        crs=CRS_WGS84,
        transform=dst_transform,
        nodata=NODATA,
        compress="deflate"
    ) as dst:
        dst.write(destination, 1)

    print("Output dimensions:", destination.shape)
    print("CRS:", CRS_WGS84)
    print("Valid pixels:", int(valid.sum()))
    print("Minimum dB:", round(float(destination[valid].min()), 2))
    print("Maximum dB:", round(float(destination[valid].max()), 2))
    print("Saved:", output_path)

print("\nGeoreferencing completed successfully.")
