import json
import getpass
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path("backend/AI_model")
OUTPUT = ROOT / "outputs/global_sentinel1"
OUTPUT.mkdir(parents=True, exist_ok=True)

catalog = json.loads(
    Path("marineguard_global_search_results.geojson")
    .read_text(encoding="utf-8-sig")
)
scene = catalog["features"][0]

token_url = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

print("=== MARINEGUARD CALIBRATION INSPECTION ===")
print("Scene:", scene["id"])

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
    token_url,
    data=body,
    headers={"Content-Type": "application/x-www-form-urlencoded"},
    method="POST",
)

try:
    with urlopen(req, timeout=30) as response:
        token = json.load(response)["access_token"]

except HTTPError as exc:
    import json as json_module

    print("\n=== COPERNICUS LOGIN ERROR ===")
    print("HTTP status:", exc.code)

    try:
        error_data = json_module.loads(
            exc.read().decode("utf-8")
        )

        # Never print complete server responses,
        # which could contain sensitive information.
        print("Error:", error_data.get("error", "Unknown"))
        print(
            "Description:",
            error_data.get("error_description", "Not provided")
        )

    except (ValueError, UnicodeDecodeError):
        print("Server returned a non-JSON error response.")

    raise SystemExit(
        "\nAuthentication failed. Satellite data was not downloaded."
    )

print("Authentication: SUCCESS")

def asset_url(name):
    item = scene["assets"][name]
    alternate = item["alternate"]["https"]
    return (
        alternate["href"]
        if isinstance(alternate, dict)
        else alternate
    )

def fetch(name, byte_range=None, max_bytes=3_000_000):
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "MarineGuard/1.0",
    }
    if byte_range:
        headers["Range"] = byte_range

    request = Request(asset_url(name), headers=headers)

    with urlopen(request, timeout=60) as response:
        status = response.status
        if byte_range and status != 206:
            raise RuntimeError(
                f"{name}: expected HTTP 206, got {status}"
            )
        content = response.read(max_bytes + 1)

    if len(content) > max_bytes:
        raise RuntimeError("Response exceeded safety limit")

    return content

# Download the small calibration XML.
xml_bytes = fetch(
    "schema-calibration-vv",
    max_bytes=3_000_000,
)

xml_path = OUTPUT / "vv_calibration.xml"
xml_path.write_bytes(xml_bytes)

root = ET.fromstring(xml_bytes)

def local_name(element):
    return element.tag.rsplit("}", 1)[-1]

def child_text(parent, name):
    for child in parent:
        if local_name(child) == name:
            return (child.text or "").strip()
    return None

vectors = [
    element for element in root.iter()
    if local_name(element) == "calibrationVector"
]

print("\n=== CALIBRATION XML ===")
print("XML bytes:", len(xml_bytes))
print("Calibration vectors:", len(vectors))
print("Saved:", xml_path)

for index in [0, len(vectors) - 1]:
    if not vectors:
        break

    vec = vectors[index]
    print(f"\nVector {index + 1}:")
    print("Line:", child_text(vec, "line"))
    print("Pixels:", child_text(vec, "pixel"))
    print(
        "SigmaNought LUT:",
        (child_text(vec, "sigmaNought") or "")[:180]
    )
    print(
        "BetaNought LUT:",
        (child_text(vec, "betaNought") or "")[:180]
    )

# Inspect only TIFF header bytes.
header = fetch(
    "vv",
    byte_range="bytes=0-4095",
    max_bytes=4096,
)

print("\n=== VV TIFF HEADER ===")
print("Header length:", len(header))
print("First 16 bytes:", header[:16].hex())

if header[:2] == b"II":
    endian = "<"
    print("Byte order: Little-endian")
elif header[:2] == b"MM":
    endian = ">"
    print("Byte order: Big-endian")
else:
    raise SystemExit("Unrecognized TIFF byte order")

version = struct.unpack(endian + "H", header[2:4])[0]

if version == 42:
    print("Format: Classic TIFF")
elif version == 43:
    print("Format: BigTIFF")
else:
    print("TIFF version:", version)

print("\n=== INSPECTION COMPLETE ===")
