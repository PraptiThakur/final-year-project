import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window
from scipy.interpolate import LinearNDInterpolator

from marineguard_cdse_auth import authenticate

ROOT = Path(__file__).resolve().parent
MONITOR = ROOT / "outputs/global_monitoring"
DB = MONITOR / "marineguard_monitor.db"
OUTPUT = MONITOR / "sar_preprocessed"

WINDOW_SIZE = 256


def child_text(element, name):
    for child in element:
        if child.tag.rsplit("}", 1)[-1] == name:
            return (child.text or "").strip()
    return None


def get_ready_scene():
    import sqlite3

    con = sqlite3.connect(
        f"file:{DB.resolve().as_posix()}?mode=ro",
        uri=True
    )
    con.row_factory = sqlite3.Row

    try:
        row = con.execute("""
            SELECT j.scene_id, s.metadata_json
            FROM processing_jobs j
            JOIN satellite_scenes s
                ON j.scene_id = s.scene_id
            WHERE j.state = 'sar_metadata_ready'
            ORDER BY j.updated_at ASC
            LIMIT 1
        """).fetchone()

        return dict(row) if row else None
    finally:
        con.close()


def parse_calibration(path):
    root = ET.parse(path).getroot()
    vectors = []

    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "calibrationVector":
            continue

        line = child_text(element, "line")
        pixel = child_text(element, "pixel")
        sigma = child_text(element, "sigmaNought")

        if not all((line, pixel, sigma)):
            continue

        columns = np.fromstring(pixel, sep=" ")
        coefficients = np.fromstring(sigma, sep=" ")

        if (
            not len(columns)
            or len(columns) != len(coefficients)
            or np.any(np.diff(columns) <= 0)
            or not np.all(np.isfinite(coefficients))
            or np.any(coefficients <= 0)
        ):
            raise ValueError("Invalid calibration LUT vector")

        vectors.append((
            int(line), columns, coefficients
        ))

    vectors.sort(key=lambda x: x[0])

    if len(vectors) < 2:
        raise RuntimeError("Insufficient calibration vectors")

    return vectors


def sigma_lut(vectors, row, col, size):
    lines = np.asarray([v[0] for v in vectors])

    rows = np.arange(row, row + size)
    cols = np.arange(col, col + size)

    result = np.empty((size, size), dtype=np.float64)

    for i, r in enumerate(rows):
        upper = np.searchsorted(lines, r, side="right")
        upper = int(np.clip(upper, 1, len(lines) - 1))
        lower = upper - 1

        l0, x0, y0 = vectors[lower]
        l1, x1, y1 = vectors[upper]

        if l1 == l0:
            raise ValueError("Duplicate calibration lines")

        a = np.interp(cols, x0, y0)
        b = np.interp(cols, x1, y1)

        t = (r - l0) / (l1 - l0)
        result[i] = a + (b - a) * t

    return result


def parse_geolocation(path):
    root = ET.parse(path).getroot()
    points = []

    for element in root.iter():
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


def create_footprint(points, row, col, size):
    image_coords = points[:, :2]

    lat_fn = LinearNDInterpolator(image_coords, points[:, 2])
    lon_fn = LinearNDInterpolator(image_coords, points[:, 3])

    def geographic(r, c):
        lat = float(lat_fn(r, c))
        lon = float(lon_fn(r, c))

        if not np.isfinite(lat) or not np.isfinite(lon):
            raise RuntimeError("Geolocation interpolation failed")

        return [lon, lat]

    corners = [
        geographic(row, col),
        geographic(row, col + size - 1),
        geographic(row + size - 1, col + size - 1),
        geographic(row + size - 1, col),
    ]

    center = geographic(
        row + (size - 1) / 2,
        col + (size - 1) / 2
    )

    polygon = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "description": "Approximate SAR window footprint"
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [corners + [corners[0]]]
            }
        }]
    }

    return polygon, center


def asset_url(scene):
    asset = scene["assets"]["vv"]
    alternate = asset.get("alternate", {}).get("https")

    if isinstance(alternate, dict):
        url = alternate.get("href")
    else:
        url = alternate

    if (
        not isinstance(url, str)
        or not url.startswith(
            "https://download.dataspace.copernicus.eu/"
        )
    ):
        raise RuntimeError("Missing approved VV HTTPS asset")

    return url


def main():
    print("\n=== MARINEGUARD AUTOMATIC SAR PROCESSING ===")

    job = get_ready_scene()

    if job is None:
        raise SystemExit("No SAR metadata-ready scenes")

    scene_id = job["scene_id"]
    scene = json.loads(job["metadata_json"])

    print("Selected scene:", scene_id)

    metadata_dir = MONITOR / "sar_metadata" / scene_id

    calibration = metadata_dir / "schema-calibration-vv.xml"
    annotation = metadata_dir / "schema-product-vv.xml"
    noise = metadata_dir / "schema-noise-vv.xml"

    for file in (calibration, annotation, noise):
        if not file.exists():
            raise SystemExit(f"Required metadata missing: {file}")

    vectors = parse_calibration(calibration)
    points = parse_geolocation(annotation)

    print("Calibration vectors:", len(vectors))
    print("Geolocation points:", len(points))
    print("Noise metadata: present, correction not yet applied")

    token = authenticate()

    url = asset_url(scene)

    # Read a bounded COG window using remote byte ranges.
    with rasterio.Env(
        GDAL_HTTP_HEADERS="Authorization: Bearer " + token,
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_AUTHORIZATION_HEADER_ALLOWED_IF_REDIRECT="NO",
        GDAL_HTTP_MAX_RETRY="2",
    ):
        with rasterio.open("/vsicurl/" + url) as ds:
            if ds.count != 1:
                raise RuntimeError("Expected single-band VV raster")

            if ds.dtypes[0] != "uint16":
                raise RuntimeError(
                    f"Unexpected raster type: {ds.dtypes[0]}"
                )

            if ds.width < WINDOW_SIZE or ds.height < WINDOW_SIZE:
                raise RuntimeError("Satellite raster too small")

            col = (ds.width - WINDOW_SIZE) // 2
            row = (ds.height - WINDOW_SIZE) // 2

            window = Window(
                col, row, WINDOW_SIZE, WINDOW_SIZE
            )

            image = ds.read(
                1, window=window, masked=True
            )

            raster_description = ds.tags().get(
                "TIFFTAG_IMAGEDESCRIPTION", ""
            )

            print("Satellite raster:", ds.width, "x", ds.height)
            print("Raster type:", ds.dtypes[0])
            print("Window offset:", row, col)
            print("Embedded description:", raster_description)

    dn = np.asarray(image.data, dtype=np.float64)
    valid = (
        ~np.ma.getmaskarray(image)
        & np.isfinite(dn)
        & (dn > 0)
    )

    if not valid.any():
        raise RuntimeError("No valid pixels in SAR window")

    lut = sigma_lut(vectors, row, col, WINDOW_SIZE)

    if not np.all(np.isfinite(lut)) or np.any(lut <= 0):
        raise RuntimeError("Invalid interpolated calibration LUT")

    sigma = np.full(
        dn.shape, -9999.0, dtype=np.float32
    )

    # Preliminary sigma-zero calibration.
    # Thermal-noise removal is NOT applied here.
    linear = (dn[valid] / lut[valid]) ** 2

    sigma[valid] = (
        10.0 * np.log10(np.maximum(linear, 1e-20))
    ).astype(np.float32)

    footprint, center = create_footprint(
        points, row, col, WINDOW_SIZE
    )

    output_dir = OUTPUT / scene_id
    output_dir.mkdir(parents=True, exist_ok=True)

    # Remains in radar coordinates.
    # Do not assign a fictitious geographic transform.
    raster_path = output_dir / "vv_sigma0_radar_window.tif"

    with rasterio.open(
        raster_path,
        "w",
        driver="GTiff",
        width=WINDOW_SIZE,
        height=WINDOW_SIZE,
        count=1,
        dtype="float32",
        nodata=-9999.0,
        compress="deflate",
    ) as dst:
        dst.write(sigma, 1)
        dst.update_tags(
            processing="preliminary_sigma0",
            thermal_noise_removed="false",
            geocoded="false",
        )

    geojson_path = output_dir / "footprint.geojson"
    geojson_path.write_text(
        json.dumps(footprint, indent=2),
        encoding="utf-8"
    )

    values = sigma[valid]

    report = {
        "scene_id": scene_id,
        "window_size": WINDOW_SIZE,
        "window_row": row,
        "window_col": col,
        "valid_pixels": int(valid.sum()),
        "median_sigma0_db": float(np.median(values)),
        "p05_sigma0_db": float(np.percentile(values, 5)),
        "p95_sigma0_db": float(np.percentile(values, 95)),
        "approximate_center_lonlat": center,
        "thermal_noise_corrected": False,
        "geocoded": False,
        "raster_description": raster_description,
        "raster": str(raster_path),
        "footprint": str(geojson_path),
    }

    report_path = output_dir / "processing_report.json"

    report_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print("\n=== SAR WINDOW PROCESSING COMPLETE ===")
    print("Valid pixels:", report["valid_pixels"])
    print("Median sigma0 dB:", report["median_sigma0_db"])
    print("P05:", report["p05_sigma0_db"])
    print("P95:", report["p95_sigma0_db"])
    print("Approximate center:", center)
    print("Radar-coordinate TIFF:", raster_path)
    print("Geographic footprint:", geojson_path)
    print("Report:", report_path)
    print("Queue state unchanged: sar_metadata_ready")


if __name__ == "__main__":
    main()
