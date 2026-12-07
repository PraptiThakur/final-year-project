from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
import json

import boto3
import numpy as np
import requests
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
from botocore.config import Config

SCENE_ID = (
    "S1D_IW_GRDH_1SDV_20261117T010237_"
    "20261117T010308_005500_00A83B_AA2E_COG"
)

CENTER_PIXEL = 11493
CENTER_LINE = 4016
SIZE = 512

stac_url = (
    "https://stac.opensearch.dataspace.copernicus.eu/v1/"
    f"collections/sentinel-1-grd/items/{SCENE_ID}"
)

response = requests.get(stac_url, timeout=30)
response.raise_for_status()
item = response.json()

href = item["assets"]["schema-product-vv"]["href"]
parsed = urlparse(href)

s3 = boto3.client(
    "s3",
    endpoint_url="https://eodata.dataspace.copernicus.eu",
    region_name="default",
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"}
    )
)

obj = s3.get_object(
    Bucket=parsed.netloc,
    Key=parsed.path.lstrip("/")
)

root = ET.fromstring(obj["Body"].read())

points = []

for point in root.findall(".//geolocationGridPoint"):
    line = float(point.findtext("line"))
    pixel = float(point.findtext("pixel"))
    lat = float(point.findtext("latitude"))
    lon = float(point.findtext("longitude"))
    points.append((line, pixel, lat, lon))

if len(points) < 4:
    raise RuntimeError("Insufficient geolocation points")

points = np.asarray(points)

coordinates = points[:, :2]

lat_interp = LinearNDInterpolator(
    coordinates, points[:, 2], fill_value=np.nan
)
lon_interp = LinearNDInterpolator(
    coordinates, points[:, 3], fill_value=np.nan
)

def locate(pixel, line):
    lat = float(lat_interp(line, pixel))
    lon = float(lon_interp(line, pixel))

    if not np.isfinite(lat) or not np.isfinite(lon):
        raise ValueError(
            f"Outside geolocation grid: {pixel}, {line}"
        )

    return [lon, lat]

x0 = CENTER_PIXEL - SIZE // 2
y0 = CENTER_LINE - SIZE // 2

corners = [
    locate(x0, y0),
    locate(x0 + SIZE - 1, y0),
    locate(x0 + SIZE - 1, y0 + SIZE - 1),
    locate(x0, y0 + SIZE - 1),
]

center = locate(CENTER_PIXEL, CENTER_LINE)

result = {
    "scene_id": SCENE_ID,
    "coordinate_order": "longitude, latitude",
    "center": center,
    "corners": corners,
    "geolocation_points": len(points),
    "method": "linear interpolation of Sentinel-1 geolocation grid"
}

output = Path(
    "backend/AI_model/outputs/sentinel1_calibrated/"
    "mumbai_offshore_geolocation.json"
)

output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(result, indent=2))

print(json.dumps(result, indent=2))
print("\nSaved:", output)
