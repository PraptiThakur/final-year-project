import requests
import keyring
import getpass
import json
import time
import argparse

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu"
    "/auth/realms/CDSE/protocol/openid-connect/token"
)

SERVICE = "MarineGuard-CDSE-OAuth"
ACCOUNT = "satellite-session"



import os
import win32crypt
from pathlib import Path

SESSION_FILE = (
    Path(os.environ["LOCALAPPDATA"])
    / "MarineGuard"
    / "cdse_session.enc"
)


def load_session():

    if not SESSION_FILE.exists():
        return {}

    encrypted = SESSION_FILE.read_bytes()

    _, decrypted = win32crypt.CryptUnprotectData(
        encrypted, None, None, None, 0
    )

    return json.loads(decrypted.decode("utf-8"))


def save_session(data):

    session = {
        "access_token": data["access_token"],
        "refresh_token": data["refresh_token"],
        "expires_at": time.time() + data.get("expires_in", 600)
    }

    raw = json.dumps(session).encode("utf-8")

    encrypted = win32crypt.CryptProtectData(
        raw,
        "MarineGuard Copernicus Session",
        None, None, None, 0
    )

    SESSION_FILE.parent.mkdir(
        parents=True, exist_ok=True
    )

    temp = SESSION_FILE.with_suffix(".tmp")
    temp.write_bytes(encrypted)
    os.replace(temp, SESSION_FILE)

    return session


def request_token(payload):

    response = requests.post(
        TOKEN_URL,
        data={
            "client_id": "cdse-public",
            **payload
        },
        timeout=30
    )

    if not response.ok:
        try:
            error = response.json()
            print("OAuth error:", error.get("error"))
            print("Description:", error.get("error_description"))
        except ValueError:
            print("Non-JSON authentication response")

        raise RuntimeError(
            f"Copernicus authentication HTTP {response.status_code}"
        )

    return response.json()


def login():

    email = input("Copernicus email: ").strip()

    password = getpass.getpass(
        "Copernicus password: "
    )

    otp = getpass.getpass(
        "Current 6-digit OTP: "
    ).strip()

    payload = {
        "grant_type": "password",
        "username": email,
        "password": password
    }

    if otp:
        payload["totp"] = otp

    data = request_token(payload)

    save_session(data)

    print("Copernicus authentication successful")
    print("Session securely stored")
    print("Automatic token renewal enabled")


def authenticate(force_new=False):

    session = load_session()

    if (
        not force_new
        and session.get("access_token")
        and session.get("expires_at", 0) > time.time() + 120
    ):
        return session["access_token"]

    refresh_token = session.get("refresh_token")

    if not refresh_token:
        raise RuntimeError(
            "Copernicus login required. Run marineguard_cdse_session.py --login"
        )

    try:

        data = request_token({
            "grant_type": "refresh_token",
            "refresh_token": refresh_token
        })

        if not data.get("refresh_token"):
            data["refresh_token"] = refresh_token

        session = save_session(data)

        print("Copernicus access token renewed")

        return session["access_token"]

    except RuntimeError as exc:

        raise RuntimeError(
            "Token renewal failed. Check connectivity or log in again."
        ) from exc


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--login", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--logout", action="store_true")

    args = parser.parse_args()

    if args.login:
        login()

    elif args.refresh:
        authenticate(force_new=True)
        print("Automatic renewal test: PASSED")

    elif args.test:
        authenticate()
        print("Stored session test: PASSED")

    elif args.logout:
        if load_session():
            SESSION_FILE.unlink(missing_ok=True)
        print("Local session cleared")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
