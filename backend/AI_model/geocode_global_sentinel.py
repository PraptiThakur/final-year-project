import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_bounds
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import map_coordinates

ROOT = Path("backend/AI_model/outputs/global_sentinel1")

SOURCE = ROOT / "sentinel1_vv_window_sigma0_db.tif"
ANNOTATION = ROOT / "vv_product_annotation.xml"
OUTPUT = ROOT / "sentinel1_vv_window_geocoded.tif"

ROW_OFFSET = 10301
COL_OFFSET = 12634

if not SOURCE.exists() or not ANNOTATION.exists():
    raise SystemExit("Required SAR raster or annotation is missing.")

def tag_name(element):
    return element.tag.rsplit("}", 1)[-1]

def child_value(element, target):
    for child in element:
        if tag_name(child) == target:
            return child.text
    return None

tree = ET.parse(ANNOTATION)
points = []

for element in tree.iter():
    if tag_name(element) != "geolocationGridPoint":
        continue

    try:
        points.append([
            float(child_value(element, "line")),
            float(child_value(element, "pixel")),
            float(child_value(element, "latitude")),
            float(child_value(element, "longitude")),
        ])
    except (ValueError, TypeError):
        continue

points = np.asarray(points, dtype=np.float64)

if len(points) < 4:
    raise SystemExit("Insufficient geolocation control points.")

# Forward mapping: radar row/column -> latitude/longitude
radar_coordinates = points[:, :2]
lat_interp = LinearNDInterpolator(radar_coordinates, points[:, 2])
lon_interp = LinearNDInterpolator(radar_coordinates, points[:, 3])

# Inverse mapping: latitude/longitude -> radar row/column
geographic_coordinates = points[:, [2, 3]]
row_interp = LinearNDInterpolator(geographic_coordinates, points[:, 0])
col_interp = LinearNDInterpolator(geographic_coordinates, points[:, 1])

with rasterio.open(SOURCE) as src:
    raw = src.read(1)
    height, width = raw.shape

# Sample the complete perimeter to obtain geographic bounds.
samples = np.linspace(0, 1, 129)

boundary_rows = np.concatenate([
    np.full(129, ROW_OFFSET),
    ROW_OFFSET + samples * (height - 1),
    np.full(129, ROW_OFFSET + height - 1),
    ROW_OFFSET + samples * (height - 1),
])

boundary_cols = np.concatenate([
    COL_OFFSET + samples * (width - 1),
    np.full(129, COL_OFFSET + width - 1),
    COL_OFFSET + samples * (width - 1),
    np.full(129, COL_OFFSET),
])

boundary_lat = lat_interp(boundary_rows, boundary_cols)
boundary_lon = lon_interp(boundary_rows, boundary_cols)

if not (
    np.all(np.isfinite(boundary_lat))
    and np.all(np.isfinite(boundary_lon))
):
    raise SystemExit("Geolocation interpolation failed at image boundary.")

west = float(boundary_lon.min())
east = float(boundary_lon.max())
south = float(boundary_lat.min())
north = float(boundary_lat.max())

transform = from_bounds(
    west, south, east, north, width, height
)

# Geographic pixel-center coordinates.
rows, cols = np.indices((height, width))

longitudes = west + (cols + 0.5) * (east - west) / width
latitudes = north - (rows + 0.5) * (north - south) / height

source_rows = row_interp(latitudes, longitudes) - ROW_OFFSET
source_cols = col_interp(latitudes, longitudes) - COL_OFFSET

inside = (
    np.isfinite(source_rows)
    & np.isfinite(source_cols)
    & (source_rows >= 0)
    & (source_rows <= height - 1)
    & (source_cols >= 0)
    & (source_cols <= width - 1)
)

geocoded = np.full(
    (height, width), -9999.0, dtype=np.float32
)

if not inside.any():
    raise SystemExit("No valid pixels after geocoding.")

sampled = map_coordinates(
    raw.astype(np.float32),
    [
        source_rows[inside],
        source_cols[inside]
    ],
    order=1,
    mode="nearest",
)

geocoded[inside] = sampled

with rasterio.open(
    OUTPUT,
    "w",
    driver="GTiff",
    height=height,
    width=width,
    count=1,
    dtype="float32",
    crs="EPSG:4326",
    transform=transform,
    nodata=-9999.0,
    compress="deflate",
) as dst:
    dst.write(geocoded, 1)
    dst.update_tags(
        processing="Approximate GCP geocoding",
        source="Sentinel-1 VV calibrated test window",
        validation="Not terrain corrected or noise corrected"
    )

print("\n=== MARINEGUARD GEOCODING COMPLETE ===")
print("Source GCPs:", len(points))
print("Output CRS: EPSG:4326")
print("Valid geocoded pixels:", int(inside.sum()))
print("Bounds:", (west, south, east, north))
print("Saved:", OUTPUT)
print("=== COMPLETE ===")
