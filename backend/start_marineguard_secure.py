import os
import sys
import getpass
import subprocess

from app.core.database import get_db

generator = get_db()
db = next(generator)

try:
    url = db.get_bind().url
finally:
    generator.close()

print("\n=== MARINEGUARD DATABASE CONFIGURATION ===")
print("Host:", url.host)
print("Database:", url.database)
print("Username:", url.username)

password = getpass.getpass("\nEnter correct PostgreSQL password: ")

if not password:
    raise SystemExit("Password cannot be empty")

updated_url = url.set(password=password)

env = os.environ.copy()
env["DATABASE_URL"] = updated_url.render_as_string(
    hide_password=False
)

print("\nTesting database connection...")

test_code = """
from sqlalchemy import text
from app.core.database import get_db

generator = get_db()
db = next(generator)

try:
    db.execute(text("SELECT 1"))
    print("DATABASE CONNECTION SUCCESSFUL")
except Exception as exc:
    print("CONNECTION FAILED:", type(exc).__name__)
    raise SystemExit(1)
finally:
    generator.close()
"""

result = subprocess.run(
    [sys.executable, "-c", test_code],
    env=env
)

if result.returncode != 0:
    raise SystemExit(
        "Database connection failed. "
        "Check the password and application database settings."
    )

print("\n=== OFFICER ACCOUNT SETUP ===")

subprocess.run(
    [sys.executable, "repair_officer_auth.py"],
    env=env,
    check=True
)

print("\nOnly continue if the officer repair succeeded.")
answer = input("Start FastAPI? (y/n): ").strip().lower()

if answer != "y":
    raise SystemExit("Server not started")

subprocess.run(
    [
        sys.executable,
        "-m", "uvicorn",
        "app.main:app",
        "--reload",
        "--host", "127.0.0.1",
        "--port", "8000"
    ],
    env=env
)
