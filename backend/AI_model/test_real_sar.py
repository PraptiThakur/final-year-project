import os
from pathlib import Path
from urllib.parse import urlparse

import boto3
import numpy as np
import rasterio
import requests
from botocore.config import Config
from rasterio.windows import Window
from rasterio.session import AWSSession

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "data" / "sar_tiles"
OUTPUT.mkdir(parents=True, exist_ok=True)

API = "http://127.0.0.1:8001/api/satellite/latest"
STAC = "https://stac.opensearch.dataspace.copernicus.eu/v1"

access = os.environ.get("AWS_ACCESS_KEY_ID")
secret = os.environ.get("AWS_SECRET_ACCESS_KEY")

if not access or not secret:
    raise SystemExit("Missing Copernicus S3 credentials.")

# Get the real scene from MarineGuard.
response = requests.get(API, timeout=20)
response.raise_for_status()

scenes = response.json().get("acquisitions", [])

if not scenes:
    raise SystemExit("No satellite acquisitions available.")

scene = scenes[0]
scene_id = scene["id"]

print("Selected scene:", scene_id)

# Fetch full STAC item metadata.
item_url = (
    f"{STAC}/collections/sentinel-1-grd/items/{scene_id}"
)

response = requests.get(item_url, timeout=40)
response.raise_for_status()

item = response.json()

vv_url = item["assets"]["vv"]["href"]

parsed = urlparse(vv_url)

bucket = parsed.netloc
key = parsed.path.lstrip("/")

print("Polarization: VV")
print("S3 bucket:", bucket)
print("Checking exact object...")

s3 = boto3.client(
    "s3",
    endpoint_url="https://eodata.dataspace.copernicus.eu",
    aws_access_key_id=access,
    aws_secret_access_key=secret,
    region_name="default",
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        retries={"max_attempts": 3}
    ),
)

metadata = s3.head_object(
    Bucket=bucket,
    Key=key
)

print("Object accessible!")
print("Size (MB):", round(metadata["ContentLength"] / 1048576, 2))

# Rasterio/GDAL remote S3 access.
vsi_path = f"/vsis3/{bucket}/{key}"

boto_session = boto3.Session(
    aws_access_key_id=access,
    aws_secret_access_key=secret,
    region_name="default"
)

aws_session = AWSSession(
    session=boto_session,
    aws_unsigned=False
)

with rasterio.Env(
    session=aws_session,
    AWS_S3_ENDPOINT="eodata.dataspace.copernicus.eu",
    AWS_VIRTUAL_HOSTING="FALSE",
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
):
    with rasterio.open(vsi_path) as src:
        print("Raster dimensions:", src.width, "x", src.height)
        print("CRS:", src.crs)
        print("Bounds:", src.bounds)

        width = min(512, src.width)
        height = min(512, src.height)

        window = Window(
            (src.width - width) // 2,
            (src.height - height) // 2,
            width,
            height
        )

        pixels = src.read(1, window=window)

        profile = src.profile.copy()
        profile.update(
            driver="GTiff",
            width=width,
            height=height,
            count=1,
            transform=src.window_transform(window),
            compress="deflate"
        )

        output_file = OUTPUT / "sentinel1_vv_test.tif"

        with rasterio.open(output_file, "w", **profile) as dst:
            dst.write(pixels, 1)

print("Saved:", output_file)
print("Minimum pixel value:", float(np.nanmin(pixels)))
print("Maximum pixel value:", float(np.nanmax(pixels)))
print("SUCCESS: Real Sentinel-1 VV radar tile saved!")
