import os
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import boto3
import numpy as np
import rasterio
import requests
from scipy.interpolate import RegularGridInterpolator
from botocore.config import Config

BASE = Path(__file__).resolve().parent
INPUT = BASE / "data" / "sar_tiles"
OUTPUT = BASE / "outputs" / "sentinel1_calibrated"
OUTPUT.mkdir(parents=True, exist_ok=True)

# Original raster coordinates of the offshore tile.
CENTER_PIXEL = 11493
CENTER_LINE = 4016
SIZE = 512

X0 = CENTER_PIXEL - SIZE // 2
Y0 = CENTER_LINE - SIZE // 2

scene_response = requests.get(
    "http://127.0.0.1:8001/api/satellite/latest",
    timeout=20
)
scene_response.raise_for_status()

scene_id = scene_response.json()["acquisitions"][0]["id"]

stac_url = (
    "https://stac.opensearch.dataspace.copernicus.eu/v1/"
    f"collections/sentinel-1-grd/items/{scene_id}"
)

response = requests.get(stac_url, timeout=30)
response.raise_for_status()
item = response.json()

s3 = boto3.client(
    "s3",
    endpoint_url="https://eodata.dataspace.copernicus.eu",
    region_name="default",
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"}
    )
)

def calibration_grid(pol):
    href = item["assets"][f"schema-calibration-{pol}"]["href"]
    parsed = urlparse(href)

    obj = s3.get_object(
        Bucket=parsed.netloc,
        Key=parsed.path.lstrip("/")
    )

    root = ET.fromstring(obj["Body"].read())
    vectors = root.findall(".//calibrationVector")

    lines = []
    pixel_rows = []
    sigma_rows = []

    for vector in vectors:
        line = int(vector.findtext("line"))

        pixels = np.fromstring(
            vector.findtext("pixel"),
            sep=" "
        )

        sigma = np.fromstring(
            vector.findtext("sigmaNought"),
            sep=" "
        )

        if len(pixels) != len(sigma):
            raise ValueError("Calibration vector length mismatch.")

        lines.append(line)
        pixel_rows.append(pixels)
        sigma_rows.append(sigma)

    reference_pixels = pixel_rows[0]

    if not all(
        np.array_equal(reference_pixels, p)
        for p in pixel_rows
    ):
        raise ValueError(
            "Calibration pixel grids differ between lines."
        )

    return (
        np.asarray(lines, dtype=np.float64),
        reference_pixels,
        np.stack(sigma_rows)
    )

for pol in ("vv", "vh"):
    print(f"\n=== CALIBRATING {pol.upper()} ===")

    path = INPUT / f"sentinel1_mumbai_offshore_{pol}.tif"

    with rasterio.open(path) as src:
        dn = src.read(1).astype(np.float64)
        valid = src.read_masks(1) > 0

    lines, pixels, sigma_lut = calibration_grid(pol)

    interpolator = RegularGridInterpolator(
        (lines, pixels),
        sigma_lut,
        method="linear",
        bounds_error=True
    )

    yy, xx = np.meshgrid(
        np.arange(Y0, Y0 + SIZE),
        np.arange(X0, X0 + SIZE),
        indexing="ij"
    )

    coordinates = np.column_stack(
        (yy.ravel(), xx.ravel())
    )

    calibration = interpolator(
        coordinates
    ).reshape(SIZE, SIZE)

    sigma0 = np.full(
        dn.shape, np.nan, dtype=np.float32
    )

    good = valid & (dn > 0) & (calibration > 0)

    sigma0[good] = (
        (dn[good] / calibration[good]) ** 2
    ).astype(np.float32)

    sigma_db = np.full(
        dn.shape, np.nan, dtype=np.float32
    )

    sigma_db[good] = (
        10 * np.log10(sigma0[good])
    ).astype(np.float32)

    # This TIFF remains in radar pixel coordinates.
    # It is NOT a geographically projected raster.
    output = OUTPUT / f"mumbai_{pol}_sigma0_db.tif"

    with rasterio.open(
        output,
        "w",
        driver="GTiff",
        height=SIZE,
        width=SIZE,
        count=1,
        dtype="float32",
        nodata=np.nan,
        compress="deflate"
    ) as dst:
        dst.write(sigma_db, 1)

    print("Valid calibrated pixels:", int(good.sum()))
    print("Minimum dB:", round(float(np.nanmin(sigma_db)), 2))
    print("Maximum dB:", round(float(np.nanmax(sigma_db)), 2))
    print("Mean dB:", round(float(np.nanmean(sigma_db)), 2))
    print("Saved:", output)

print("\nExperimental calibration completed.")
