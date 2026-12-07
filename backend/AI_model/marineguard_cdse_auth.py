import argparse
import getpass
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

import keyring

SERVICE = "MarineGuard-CDSE"
EMAIL_KEY = "account-email"

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)


def request_token(email, password, otp=""):
    payload = {
        "client_id": "cdse-public",
        "grant_type": "password",
        "username": email,
        "password": password,
    }

    if otp:
        payload["totp"] = otp

    encoded = urllib.parse.urlencode(payload).encode("utf-8")

    request = urllib.request.Request(
        TOKEN_URL,
        data=encoded,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            data = json.load(response)

    except urllib.error.HTTPError as exc:
        try:
            details = json.loads(exc.read(4096))
            code = details.get("error", "unknown")
        except (ValueError, UnicodeDecodeError):
            code = "unknown"

        print("Copernicus HTTP status:", exc.code)
        print("OAuth error:", code if code in {
            "invalid_grant",
            "invalid_request",
            "invalid_client",
            "temporarily_unavailable",
        } else "unknown")

        raise RuntimeError("Copernicus API authentication rejected")

    token = data.get("access_token")

    if not token:
        raise RuntimeError("No access token returned")

    return token



def authenticate(force_new=False):
    from marineguard_cdse_session import authenticate as session_auth
    return session_auth(force_new=force_new)


def clear_credentials():
    email = keyring.get_password(SERVICE, EMAIL_KEY)

    if email:
        try:
            keyring.delete_password(SERVICE, email)
        except keyring.errors.PasswordDeleteError:
            pass

        try:
            keyring.delete_password(SERVICE, EMAIL_KEY)
        except keyring.errors.PasswordDeleteError:
            pass

    print("MarineGuard saved credentials cleared")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    if args.reset:
        clear_credentials()
        sys.exit(0)

    try:
        authenticate()
        print("AUTHENTICATION TEST: SUCCESS")
    except Exception as exc:
        print("AUTHENTICATION TEST: FAILED")
        print(type(exc).__name__)
        sys.exit(1)
