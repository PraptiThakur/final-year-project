import json
import getpass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

import numpy as np
import rasterio
from rasterio.windows import Window, transform as window_transform

ROOT = Path("backend/AI_model")
OUT = ROOT / "outputs/global_sentinel1"
OUT.mkdir(parents=True, exist_ok=True)

catalog = json.loads(
    Path("marineguard_global_search_results.geojson")
    .read_text(encoding="utf-8-sig")
)
scene = catalog["features"][0]

xml_path = OUT / "vv_calibration.xml"

if not xml_path.exists():
    raise SystemExit("Calibration XML is missing.")

asset = scene["assets"]["vv"]
alternate = asset["alternate"]["https"]

url = (
    alternate["href"]
    if isinstance(alternate, dict)
    else alternate
)

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

print("=== MARINEGUARD GLOBAL RASTER TEST ===")

username = input("Copernicus email: ").strip()
password = getpass.getpass("Copernicus password: ")

body = urlencode({
    "client_id": "cdse-public",
    "grant_type": "password",
    "username": username,
    "password": password,
}).encode()

del password

req = Request(
    TOKEN_URL,
    data=body,
    headers={
        "Content-Type": "application/x-www-form-urlencoded"
    },
    method="POST",
)

with urlopen(req, timeout=30) as response:
    token = json.load(response)["access_token"]

print("Authentication: SUCCESS")

# Parse calibration vectors.
xml_root = ET.parse(xml_path).getroot()

def localname(element):
    return element.tag.rsplit("}", 1)[-1]

def find_child(element, name):
    return next(
        (child for child in element if localname(child) == name),
        None
    )

vectors = []

for element in xml_root.iter():
    if localname(element) != "calibrationVector":
        continue

    line = find_child(element, "line")
    pixel = find_child(element, "pixel")
    sigma = find_child(element, "sigmaNought")

    if any(x is None for x in (line, pixel, sigma)):
        continue

    columns = np.fromstring(pixel.text or "", sep=" ")
    coefficients = np.fromstring(sigma.text or "", sep=" ")

    if (
        len(columns) == 0
        or len(columns) != len(coefficients)
    ):
        raise RuntimeError("Invalid calibration vector")

    vectors.append((
        int(line.text),
        columns,
        coefficients
    ))

vectors.sort(key=lambda item: item[0])

if len(vectors) < 2:
    raise RuntimeError("Insufficient calibration vectors")

lines = np.array([v[0] for v in vectors])

def calibration_lut(rows, cols):
    result = np.empty(
        (len(rows), len(cols)), dtype=np.float64
    )

    # Interpolate along range, then between azimuth lines.
    for index, row in enumerate(rows):
        upper = int(np.searchsorted(lines, row, side="right"))
        upper = min(max(upper, 1), len(vectors) - 1)
        lower = upper - 1

        line0, pixels0, sigma0 = vectors[lower]
        line1, pixels1, sigma1 = vectors[upper]

        values0 = np.interp(cols, pixels0, sigma0)
        values1 = np.interp(cols, pixels1, sigma1)

        fraction = (row - line0) / (line1 - line0)

        result[index] = (
            values0 + fraction * (values1 - values0)
        )

    return result

# GDAL reads just the requested raster window.
# Restrict forwarding the authorization header on redirects.
with rasterio.Env(
    GDAL_HTTP_HEADERS="Authorization: Bearer " + token,
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    CPL_VSIL_CURL_AUTHORIZATION_HEADER_ALLOWED_IF_REDIRECT="NO",
    GDAL_HTTP_MAX_RETRY="1",
):
    with rasterio.open("/vsicurl/" + url) as ds:
        print("\n=== REMOTE TIFF ===")
        print("Width:", ds.width)
        print("Height:", ds.height)
        print("Bands:", ds.count)
        print("Data type:", ds.dtypes)
        print("CRS:", ds.crs)
        print("NoData:", ds.nodata)
        print("TIFF tags:", ds.tags())

        size = min(256, ds.width, ds.height)

        col = (ds.width - size) // 2
        row = (ds.height - size) // 2

        window = Window(col, row, size, size)

        raw = ds.read(1, window=window, masked=True)
        transform = window_transform(window, ds.transform)
        crs = ds.crs

print("\n=== PIXEL WINDOW ===")
print("Offset:", row, col)
print("Shape:", raw.shape)

valid = ~np.ma.getmaskarray(raw)
dn = np.asarray(raw.data, dtype=np.float64)
valid &= np.isfinite(dn) & (dn > 0)

print("Valid pixels:", int(valid.sum()))

if not valid.any():
    raise SystemExit("No valid pixels in selected window.")

print("Raw min:", float(dn[valid].min()))
print("Raw max:", float(dn[valid].max()))
print("Raw median:", float(np.median(dn[valid])))

rows = np.arange(row, row + size)
cols = np.arange(col, col + size)

lut = calibration_lut(rows, cols)

if not np.all(np.isfinite(lut)) or np.any(lut <= 0):
    raise RuntimeError("Invalid sigma-nought coefficients")

# GRD amplitude DN calibration.
# This is an initial radiometric result; thermal-noise
# correction and geospatial preprocessing come later.
sigma_linear = np.zeros(dn.shape, dtype=np.float64)
sigma_linear[valid] = (dn[valid] / lut[valid]) ** 2

sigma_db = np.full(dn.shape, -9999, dtype=np.float32)

sigma_db[valid] = (
    10 * np.log10(
        np.maximum(sigma_linear[valid], 1e-20)
    )
).astype(np.float32)

values = sigma_db[valid]

print("\n=== CALIBRATED SIGMA-ZERO ===")
print("LUT median:", float(np.median(lut)))
print("Minimum dB:", float(values.min()))
print("Maximum dB:", float(values.max()))
print("Median dB:", float(np.median(values)))
print(
    "Percentiles [5, 50, 95]:",
    np.percentile(values, [5, 50, 95]).tolist()
)

output = OUT / "sentinel1_vv_window_sigma0_db.tif"

profile = {
    "driver": "GTiff",
    "width": size,
    "height": size,
    "count": 1,
    "dtype": "float32",
    "transform": transform,
    "nodata": -9999.0,
    "compress": "deflate",
}

if crs is not None:
    profile["crs"] = crs

with rasterio.open(output, "w", **profile) as dst:
    dst.write(sigma_db, 1)

print("\nSaved:", output)
print("=== COMPLETE ===")
