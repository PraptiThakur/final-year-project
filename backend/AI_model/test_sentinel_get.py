import json
import urllib.request
import urllib.error
from pathlib import Path

catalog = Path("marineguard_global_search_results.geojson")
data = json.loads(catalog.read_text(encoding="utf-8-sig"))

scene = data["features"][0]
assets = scene["assets"]

print("\n=== MARINEGUARD GET ACCESS TEST ===")
print("Scene:", scene["id"])

for name in ["vv", "schema-calibration-vv"]:

    asset = assets[name]
    https = asset.get("alternate", {}).get("https", {})

    if isinstance(https, dict):
        url = https.get("href")
    elif isinstance(https, str):
        url = https
    else:
        url = None

    print("\n" + "=" * 50)
    print("Asset:", name)

    if not url:
        print("No HTTPS URL available")
        continue

    req = urllib.request.Request(
        url,
        headers={
            "Range": "bytes=0-1023",
            "User-Agent": "MarineGuard/1.0"
        },
        method="GET"
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            print("HTTP status:", response.status)
            print("Content type:", response.headers.get("Content-Type"))
            print("Content range:", response.headers.get("Content-Range"))
            print("Content length:", response.headers.get("Content-Length"))

            if response.status == 206:
                print("Byte-range request accepted")
            elif response.status == 200:
                print("GET accepted; byte-range support not confirmed")

    except urllib.error.HTTPError as exc:
        print("HTTP status:", exc.code)

        if exc.code in (401, 403):
            print("Authentication or access permission required")
        elif exc.code == 405:
            print("GET not supported by this endpoint")
        elif exc.code == 416:
            print("Requested byte range not satisfiable")
        else:
            print("Server rejected request")

    except Exception as exc:
        print("Connection error:", str(exc))

print("\n=== TEST FINISHED ===")
