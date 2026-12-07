import json
import getpass
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path("backend/AI_model")
OUTPUT = ROOT / "outputs/global_sentinel1"
OUTPUT.mkdir(parents=True, exist_ok=True)

catalog_path = Path("marineguard_global_search_results.geojson")
catalog = json.loads(catalog_path.read_text(encoding="utf-8-sig"))

scene = catalog["features"][0]

asset = scene["assets"]["schema-product-vv"]
https = asset["alternate"]["https"]
url = https["href"] if isinstance(https, dict) else https

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

print("\n=== MARINEGUARD GEOLOCATION INSPECTION ===")
print("Scene:", scene["id"])

username = input("Copernicus email: ").strip()
password = getpass.getpass("Copernicus password: ")

body = urlencode({
    "client_id": "cdse-public",
    "grant_type": "password",
    "username": username,
    "password": password,
}).encode("utf-8")

del password

request = Request(
    TOKEN_URL,
    data=body,
    headers={"Content-Type": "application/x-www-form-urlencoded"},
    method="POST",
)

try:
    with urlopen(request, timeout=30) as response:
        token = json.load(response)["access_token"]
except HTTPError as exc:
    print("Authentication failed. HTTP:", exc.code)
    raise SystemExit(1)

print("Authentication: SUCCESS")

# Download the product annotation XML.
# Stop if the response exceeds 20 MB.
request = Request(
    url,
    headers={"Authorization": "Bearer " + token},
    method="GET",
)

with urlopen(request, timeout=60) as response:
    xml_bytes = response.read(20_000_001)

if len(xml_bytes) > 20_000_000:
    raise SystemExit("Annotation exceeds 20 MB limit")

output_path = OUTPUT / "vv_product_annotation.xml"
output_path.write_bytes(xml_bytes)

document = ET.fromstring(xml_bytes)

def local_name(element):
    return element.tag.rsplit("}", 1)[-1]

def child_text(parent, target):
    for child in parent:
        if local_name(child) == target:
            return (child.text or "").strip()
    return None

points = []

for element in document.iter():
    if local_name(element) != "geolocationGridPoint":
        continue

    try:
        points.append({
            "line": int(child_text(element, "line")),
            "pixel": int(child_text(element, "pixel")),
            "lat": float(child_text(element, "latitude")),
            "lon": float(child_text(element, "longitude")),
        })
    except (TypeError, ValueError):
        continue

print("\n=== GEOLOCATION RESULTS ===")
print("Annotation bytes:", len(xml_bytes))
print("Geolocation control points:", len(points))

if not points:
    raise SystemExit("No usable geolocation grid points found")

# Coordinates of the center of our previous 256x256 window.
center_row = 10301 + 128
center_col = 12634 + 128

nearest = min(
    points,
    key=lambda point:
        (point["line"] - center_row) ** 2
        + (point["pixel"] - center_col) ** 2,
)

print("\nPrevious satellite window center:")
print("Row:", center_row)
print("Column:", center_col)

print("\nNearest geographic control point:")
print(json.dumps(nearest, indent=2))

print("\nSatellite geographic extent:")
print(
    "Latitude:",
    min(p["lat"] for p in points),
    "to",
    max(p["lat"] for p in points),
)
print(
    "Longitude:",
    min(p["lon"] for p in points),
    "to",
    max(p["lon"] for p in points),
)

print("\nSaved annotation:", output_path)
print("\n=== COMPLETE ===")
