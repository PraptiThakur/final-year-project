import argparse
import secrets
import time
import uuid
from urllib.parse import urlsplit

import uvicorn
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse

from app.main import app
from app.marineguard_monitoring import require_officer

parser = argparse.ArgumentParser()
parser.add_argument("--demo", action="store_true", required=True)
parser.parse_args()

COOKIE = "marineguard_local_demo_session"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
TTL = 28800

sessions = {}

def get_session(request):
    token = request.cookies.get(COOKIE)
    entry = sessions.get(token)

    if entry and entry["expires"] > time.monotonic():
        return entry["user"]

    if token:
        sessions.pop(token, None)

    return None


async def demo_officer(request: Request):
    user = get_session(request)

    if user is None:
        raise HTTPException(401, "Demo login required")

    return user


app.dependency_overrides[require_officer] = demo_officer


@app.middleware("http")
async def demo_authentication(request: Request, call_next):

    origin = request.headers.get("origin")

    if request.url.hostname not in LOCAL_HOSTS:
        return JSONResponse(
            {"detail": "Local demo only"},
            status_code=403
        )

    if origin and urlsplit(origin).hostname not in LOCAL_HOSTS:
        return JSONResponse(
            {"detail": "Local demo only"},
            status_code=403
        )

    path = request.url.path.rstrip("/")
    method = request.method

    if path == "/api/auth/login" and method == "POST":

        try:
            data = await request.json()

            email = str(data.get("email", "")).strip().lower()
            password = str(data.get("password", ""))

            if "@" not in email or not password:
                raise ValueError

        except (ValueError, TypeError, AttributeError):
            return JSONResponse(
                {"detail": "Enter any email and password"},
                status_code=400
            )

        now = time.monotonic()

        for key in list(sessions):
            if sessions[key]["expires"] <= now:
                sessions.pop(key, None)

        sessions.pop(request.cookies.get(COOKIE), None)

        if len(sessions) >= 1024:
            return JSONResponse(
                {"detail": "Demo session limit reached"},
                status_code=503
            )

        token = secrets.token_urlsafe(32)

        user = {
            "id": str(uuid.uuid4()),
            "email": email,
            "full_name": "Demo Officer",
            "role": "officer",
            "is_active": True,
            "demo": True
        }

        sessions[token] = {
            "user": user,
            "expires": now + TTL
        }

        response = JSONResponse(user)

        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            secure=False,
            samesite="lax",
            max_age=TTL,
            path="/"
        )

        print("DEMO OFFICER LOGIN SUCCESSFUL")

        return response

    if path == "/api/auth/me" and method == "GET":

        user = get_session(request)

        if user is None:
            return JSONResponse(
                {"detail": "Not logged in"},
                status_code=401
            )

        return JSONResponse(user)

    if path == "/api/auth/logout" and method == "POST":

        sessions.pop(request.cookies.get(COOKIE), None)

        response = JSONResponse({
            "message": "Logged out successfully"
        })

        response.delete_cookie(COOKIE, path="/")

        return response

    if path == "/api/auth/register" and method == "POST":
        return JSONResponse(
            {"detail": "Registration disabled in demo mode"},
            status_code=403
        )

    return await call_next(request)


if __name__ == "__main__":

    print("=" * 50)
    print("MARINEGUARD LOCAL DEMO MODE")
    print("Random email and password accepted")
    print("No PostgreSQL required for officer login")
    print("Satellite monitoring API connected")
    print("=" * 50)

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000
    )
