import json
import getpass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

catalog = Path("marineguard_global_search_results.geojson")

if not catalog.exists():
    raise SystemExit("Global search results not found.")

data = json.loads(catalog.read_text(encoding="utf-8-sig"))
scene = data["features"][0]

print("\n=== MARINEGUARD COPERNICUS LOGIN ===")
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
        token_data = json.load(response)
except HTTPError as exc:
    print("Login failed. HTTP status:", exc.code)
    raise SystemExit(1)
except URLError as exc:
    print("Connection failed:", exc.reason)
    raise SystemExit(1)

token = token_data.get("access_token")

if not token:
    raise SystemExit("No access token received.")

print("\nAuthentication successful!")

print("\n=== TESTING SATELLITE ASSETS ===")

for name in ["vv", "schema-calibration-vv"]:
    asset = scene["assets"][name]
    alternative = asset.get("alternate", {}).get("https")

    if isinstance(alternative, dict):
        url = alternative.get("href")
    elif isinstance(alternative, str):
        url = alternative
    else:
        url = None

    if not url:
        print(name, ": HTTPS asset missing")
        continue

    # Disable automatic redirects so the token cannot
    # be forwarded to another host.
    from urllib.request import build_opener, HTTPRedirectHandler

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = build_opener(NoRedirect)

    req = Request(
        url,
        headers={
            "Authorization": "Bearer " + token,
            "Range": "bytes=0-1023",
            "User-Agent": "MarineGuard/1.0",
        },
        method="GET",
    )

    try:
        with opener.open(req, timeout=40) as response:
            print("\nAsset:", name)
            print("HTTP status:", response.status)
            print("Content-Type:", response.headers.get("Content-Type"))
            print("Content-Range:", response.headers.get("Content-Range"))

            if response.status == 206:
                print("Result: Partial content access working")
            elif response.status == 200:
                print("Result: GET works; range support unconfirmed")

            # Read at most 1 KB, never download full image.
            response.read(1024)

    except HTTPError as exc:
        print("\nAsset:", name)
        print("HTTP status:", exc.code)

        if exc.code in (301, 302, 303, 307, 308):
            print("Download redirects; needs safe redirect handling.")
        elif exc.code in (401, 403):
            print("Authenticated access was rejected.")
        else:
            print("Asset request failed.")

    except Exception as exc:
        print("\nAsset:", name)
        print("Error:", str(exc))

print("\n=== TEST COMPLETE ===")
