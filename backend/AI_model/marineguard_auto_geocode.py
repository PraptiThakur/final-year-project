import json
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_bounds
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import map_coordinates

ROOT = Path(__file__).resolve().parent
MONITOR = ROOT / "outputs/global_monitoring"
DATABASE = MONITOR / "marineguard_monitor.db"

def child_text(parent, target):
    for child in parent:
        if child.tag.rsplit("}", 1)[-1] == target:
            return (child.text or "").strip()
    return None

def load_points(xml_path):
    tree = ET.parse(xml_path)
    points = []

    for element in tree.iter():
        if element.tag.rsplit("}", 1)[-1] != "geolocationGridPoint":
            continue

        try:
            points.append([
                float(child_text(element, "line")),
                float(child_text(element, "pixel")),
                float(child_text(element, "latitude")),
                float(child_text(element, "longitude")),
            ])
        except (TypeError, ValueError):
            continue

    points = np.asarray(points, dtype=np.float64)

    if len(points) < 4:
        raise RuntimeError("Insufficient geolocation points")

    return points

def main():
    print("\n=== MARINEGUARD AUTOMATIC GEOCODING ===")

    db = sqlite3.connect(
        f"file:{DATABASE.resolve().as_posix()}?mode=ro",
        uri=True,
    )

    row = db.execute("""
        SELECT j.scene_id
        FROM processing_jobs j
        WHERE j.state = 'sar_metadata_ready'
        ORDER BY j.updated_at DESC
        LIMIT 1
    """).fetchone()

    db.close()

    if not row:
        raise SystemExit("No SAR metadata-ready scene found")

    scene_id = row[0]

    folder = MONITOR / "sar_preprocessed" / scene_id
    report_path = folder / "processing_report.json"
    source_path = folder / "vv_sigma0_radar_window.tif"
    annotation = (
        MONITOR / "sar_metadata" / scene_id
        / "schema-product-vv.xml"
    )

    for path in (report_path, source_path, annotation):
        if not path.exists():
            raise SystemExit(f"Missing required file: {path}")

    report = json.loads(report_path.read_text(encoding="utf-8"))
    points = load_points(annotation)

    row_offset = int(report["window_row"])
    col_offset = int(report["window_col"])

    with rasterio.open(source_path) as ds:
        raw = ds.read(1).astype(np.float32)
        valid = (
            (ds.read_masks(1) > 0)
            & np.isfinite(raw)
            & (raw != ds.nodata)
        )
        height, width = raw.shape

    # Forward interpolation: radar coordinates -> geography.
    radar_coords = points[:, :2]

    lat_fn = LinearNDInterpolator(radar_coords, points[:, 2])
    lon_fn = LinearNDInterpolator(radar_coords, points[:, 3])

    # Inverse interpolation: geography -> radar coordinates.
    geo_coords = points[:, [2, 3]]

    row_fn = LinearNDInterpolator(geo_coords, points[:, 0])
    col_fn = LinearNDInterpolator(geo_coords, points[:, 1])

    t = np.linspace(0, 1, 129)

    edge_rows = np.concatenate([
        np.full(129, row_offset),
        row_offset + t * (height - 1),
        np.full(129, row_offset + height - 1),
        row_offset + t * (height - 1),
    ])

    edge_cols = np.concatenate([
        col_offset + t * (width - 1),
        np.full(129, col_offset + width - 1),
        col_offset + t * (width - 1),
        np.full(129, col_offset),
    ])

    lat = lat_fn(edge_rows, edge_cols)
    lon = lon_fn(edge_rows, edge_cols)

    if not np.all(np.isfinite(lat) & np.isfinite(lon)):
        raise RuntimeError("Geographic boundary interpolation failed")

    west, east = float(lon.min()), float(lon.max())
    south, north = float(lat.min()), float(lat.max())

    dst_transform = from_bounds(
        west, south, east, north, width, height
    )

    rows, cols = np.indices((height, width))

    longitude = west + (cols + 0.5) * (east - west) / width
    latitude = north - (rows + 0.5) * (north - south) / height

    src_rows = row_fn(latitude, longitude) - row_offset
    src_cols = col_fn(latitude, longitude) - col_offset

    inside = (
        np.isfinite(src_rows)
        & np.isfinite(src_cols)
        & (src_rows >= 0)
        & (src_rows <= height - 1)
        & (src_cols >= 0)
        & (src_cols <= width - 1)
    )

    output = np.full(
        (height, width), -9999.0, dtype=np.float32
    )

    if not np.any(inside):
        raise RuntimeError("No overlapping geographic pixels")

    coordinates = [
        src_rows[inside],
        src_cols[inside],
    ]

    # Mask-aware interpolation prevents no-data values from
    # contaminating nearby calibrated radar pixels.
    weights = map_coordinates(
        valid.astype(np.float32),
        coordinates,
        order=1,
        mode="constant",
        cval=0,
    )

    values = map_coordinates(
        np.where(valid, raw, 0).astype(np.float32),
        coordinates,
        order=1,
        mode="constant",
        cval=0,
    )

    recovered = np.full(
        values.shape, -9999.0, dtype=np.float32
    )

    good = weights > 0.999

    recovered[good] = values[good] / weights[good]
    output[inside] = recovered

    output_path = folder / "vv_sigma0_geocoded_prototype.tif"

    with rasterio.open(
        output_path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=dst_transform,
        nodata=-9999.0,
        compress="deflate",
    ) as dst:
        dst.write(output, 1)
        dst.update_tags(
            processing="prototype_geocoding",
            thermal_noise_removed="false",
            terrain_corrected="false",
        )

    geocoded_valid = output != -9999.0

    if not np.any(geocoded_valid):
        raise RuntimeError("No valid geocoded pixels")

    report["geocoded_prototype"] = True
    report["geocoded"] = False
    report["geocoded_raster"] = str(output_path)
    report["geocoded_valid_pixels"] = int(geocoded_valid.sum())
    report["geocoded_bounds"] = [west, south, east, north]

    report_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    print("Scene:", scene_id)
    print("Control points:", len(points))
    print("Output CRS: EPSG:4326")
    print("Valid pixels:", int(geocoded_valid.sum()))
    print("Median dB:", float(np.median(output[geocoded_valid])))
    print("Bounds:", [west, south, east, north])
    print("Saved:", output_path)
    print("Noise correction: NOT APPLIED")
    print("Terrain correction: NOT APPLIED")
    print("Queue state: UNCHANGED")
    print("=== GEOCODING COMPLETE ===")

if __name__ == "__main__":
    main()
