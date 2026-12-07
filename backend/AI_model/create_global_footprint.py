import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from scipy.interpolate import LinearNDInterpolator
from scipy.spatial import Delaunay

ROOT = Path("backend/AI_model/outputs/global_sentinel1")
XML = ROOT / "vv_product_annotation.xml"

if not XML.exists():
    raise SystemExit("Annotation XML is missing.")

tree = ET.parse(XML)
root = tree.getroot()

def local_name(element):
    return element.tag.rsplit("}", 1)[-1]

def child_text(element, name):
    for child in element:
        if local_name(child) == name:
            return child.text
    return None

points = []

for element in root.iter():
    if local_name(element) != "geolocationGridPoint":
        continue

    try:
        points.append([
            float(child_text(element, "line")),
            float(child_text(element, "pixel")),
            float(child_text(element, "latitude")),
            float(child_text(element, "longitude")),
        ])
    except (TypeError, ValueError):
        pass

points = np.asarray(points, dtype=np.float64)

if len(points) < 4:
    raise SystemExit("Insufficient geographic control points.")

# Coordinates are ordered as (row, column).
image_coordinates = points[:, :2]

triangulation = Delaunay(image_coordinates)

latitude = LinearNDInterpolator(
    triangulation, points[:, 2]
)

longitude = LinearNDInterpolator(
    triangulation, points[:, 3]
)

def geo(row, col):
    lat = float(latitude(row, col))
    lon = float(longitude(row, col))

    if not np.isfinite(lat) or not np.isfinite(lon):
        raise ValueError(
            f"Point outside interpolation area: {row}, {col}"
        )

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid geographic coordinates")

    return [lon, lat]

# Previous 256x256 window extracted from the COG.
ROW = 10301
COL = 12634
SIZE = 256

corners = [
    geo(ROW, COL),
    geo(ROW, COL + SIZE - 1),
    geo(ROW + SIZE - 1, COL + SIZE - 1),
    geo(ROW + SIZE - 1, COL),
]

center = geo(
    ROW + (SIZE - 1) / 2,
    COL + (SIZE - 1) / 2
)

ring = corners + [corners[0]]

feature = {
    "type": "Feature",
    "properties": {
        "name": "MarineGuard Sentinel-1 test window",
        "description": "Approximate interpolated SAR footprint",
        "source": "Sentinel-1 VV annotation geolocation grid",
        "window_row": ROW,
        "window_column": COL,
        "window_size": SIZE,
    },
    "geometry": {
        "type": "Polygon",
        "coordinates": [ring]
    }
}

output = ROOT / "sentinel1_window_footprint.geojson"

output.write_text(
    json.dumps(
        {
            "type": "FeatureCollection",
            "features": [feature]
        },
        indent=2
    ),
    encoding="utf-8"
)

print("\n=== MARINEGUARD GLOBAL GEOLOCATION ===")
print("Control points:", len(points))
print("Window center longitude:", center[0])
print("Window center latitude:", center[1])

print("\nWindow corners:")
for index, corner in enumerate(corners, 1):
    print(f"Corner {index}: {corner}")

print("\nGeoJSON saved:", output)
print("=== COMPLETE ===")
