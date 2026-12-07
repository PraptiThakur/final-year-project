import json
import urllib.request
import urllib.error
from pathlib import Path

catalog = Path("marineguard_global_search_results.geojson")

data = json.loads(catalog.read_text(encoding="utf-8-sig"))
scene = data["features"][0]

print("\n=== MARINEGUARD GLOBAL ASSET CHECK ===")
print("Satellite:", scene["id"])

names = [
    "vv",
    "vh",
    "schema-calibration-vv",
    "schema-noise-vv",
    "schema-product-vv",
]

for name in names:
    asset = scene.get("assets", {}).get(name, {})
    alternate = asset.get("alternate", {}).get("https", {})

    if isinstance(alternate, dict):
        url = alternate.get("href")
    elif isinstance(alternate, str):
        url = alternate
    else:
        url = None

    print("\n" + "=" * 55)
    print("ASSET:", name)
    print("HTTPS URL:", url or "Not provided")

    if not url:
        continue

    try:
        request = urllib.request.Request(
            url,
            method="HEAD",
            headers={"User-Agent": "MarineGuard/1.0"}
        )

        with urllib.request.urlopen(
            request, timeout=25
        ) as response:
            print("HTTP status:", response.status)
            print(
                "Content type:",
                response.headers.get("Content-Type")
            )
            print(
                "Content length:",
                response.headers.get("Content-Length")
            )
            print(
                "Accept ranges:",
                response.headers.get("Accept-Ranges")
            )

    except urllib.error.HTTPError as exc:
        print("HTTP status:", exc.code)
        print("Access may require authentication")

    except Exception as exc:
        print("Connection error:", str(exc))

print("\n=== CHECK COMPLETE ===")
