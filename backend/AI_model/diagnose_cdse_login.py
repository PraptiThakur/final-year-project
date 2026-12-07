import getpass
import json
import urllib.parse
import urllib.request
import urllib.error

URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

print("=== MARINEGUARD AUTHENTICATION DIAGNOSTIC ===")

email = input("Copernicus email: ").strip()
password = getpass.getpass("Copernicus password: ")

print("\nPassword diagnostics:")
print("Password entered:", bool(password))
print("Leading/trailing spaces:", password != password.strip())

payload = urllib.parse.urlencode({
    "client_id": "cdse-public",
    "grant_type": "password",
    "username": email,
    "password": password,
}).encode("utf-8")

request = urllib.request.Request(
    URL,
    data=payload,
    headers={"Content-Type": "application/x-www-form-urlencoded"},
    method="POST",
)

try:
    with urllib.request.urlopen(request, timeout=40) as response:
        result = json.load(response)

    print("\nAUTHENTICATION: SUCCESS")
    print("Token received:", bool(result.get("access_token")))

except urllib.error.HTTPError as exc:
    print("\nAUTHENTICATION: FAILED")
    print("HTTP:", exc.code)

    try:
        result = json.loads(exc.read(4096))
        print("OAuth error:", result.get("error"))
    except Exception:
        print("Could not decode server error")

finally:
    del password
