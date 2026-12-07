import os
from pathlib import Path
from urllib.parse import urlparse

import boto3
import rasterio
import requests
from rasterio.session import AWSSession
from rasterio.windows import Window

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "data" / "sar_tiles"
OUTPUT.mkdir(parents=True, exist_ok=True)

PIXEL = 11493
LINE = 4016
SIZE = 512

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
asset = item["assets"]["vh"]["href"]
parsed = urlparse(asset)

access = os.environ["AWS_ACCESS_KEY_ID"]
secret = os.environ["AWS_SECRET_ACCESS_KEY"]

session = boto3.Session(
    aws_access_key_id=access,
    aws_secret_access_key=secret,
    region_name="default"
)

aws_session = AWSSession(
    session=session,
    aws_unsigned=False
)

vsi_path = f"/vsis3/{parsed.netloc}/{parsed.path.lstrip('/')}"

print("Scene:", scene_id)
print("Target radar pixel:", PIXEL)
print("Target radar line:", LINE)

with rasterio.Env(
    session=aws_session,
    AWS_S3_ENDPOINT="eodata.dataspace.copernicus.eu",
    AWS_VIRTUAL_HOSTING="FALSE",
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
):
    with rasterio.open(vsi_path) as src:
        x = PIXEL - SIZE // 2
        y = LINE - SIZE // 2

        if x < 0 or y < 0 or x + SIZE > src.width or y + SIZE > src.height:
            raise ValueError("Requested window lies outside the raster.")

        window = Window(x, y, SIZE, SIZE)
        pixels = src.read(1, window=window)

        profile = src.profile.copy()
        profile.update(
            driver="GTiff",
            height=SIZE,
            width=SIZE,
            count=1,
            transform=src.window_transform(window),
            compress="deflate"
        )

        output = OUTPUT / "sentinel1_mumbai_offshore_vh.tif"

        with rasterio.open(output, "w", **profile) as dst:
            dst.write(pixels, 1)

print("Saved:", output)
print("Tile shape:", pixels.shape)
print("Minimum:", int(pixels.min()))
print("Maximum:", int(pixels.max()))
print("Mean:", round(float(pixels.mean()), 2))
print("SUCCESS: Offshore SAR tile extracted.")

