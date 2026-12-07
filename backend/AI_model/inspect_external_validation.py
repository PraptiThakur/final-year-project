import hashlib
import json
import sqlite3
import time
import urllib.request
from pathlib import Path

ROOT = Path("backend/AI_model/data/external_validation")
ROOT.mkdir(parents=True, exist_ok=True)

FILENAME = "validation_2021_oil_spill.gpkg"
DEST = ROOT / FILENAME
PART = ROOT / (FILENAME + ".part")

API = "https://zenodo.org/api/records/23261453"
CHUNK = 1024 * 1024
MAX_ATTEMPTS = 10

print("=== MARINEGUARD RESUMABLE DOWNLOAD ===", flush=True)

request = urllib.request.Request(
    API,
    headers={"User-Agent": "MarineGuard/1.0"}
)

with urllib.request.urlopen(request, timeout=60) as response:
    record = json.load(response)

matches = [
    f for f in record.get("files", [])
    if f.get("key") == FILENAME
]

if not matches:
    raise SystemExit("Dataset file not found in Zenodo record.")

info = matches[0]
url = info["links"]["self"]
expected = int(info["size"])
checksum = info.get("checksum", "")

print("File:", FILENAME)
print("Expected bytes:", expected)
print("Checksum:", checksum or "Not provided")

# Recover a partial file left by the previous downloader.
if DEST.exists() and DEST.stat().st_size < expected:
    if not PART.exists():
        DEST.rename(PART)
        print("Recovered existing partial download")
    else:
        DEST.unlink()

def verify(path):
    if not path.exists():
        return False

    if path.stat().st_size != expected:
        return False

    if checksum:
        if ":" not in checksum:
            raise ValueError("Unrecognized checksum format")

        algorithm, expected_hash = checksum.split(":", 1)

        if algorithm.lower() not in ("md5", "sha256"):
            raise ValueError(
                f"Unsupported checksum: {algorithm}"
            )

        digest = hashlib.new(algorithm.lower())

        with path.open("rb") as f:
            while True:
                block = f.read(CHUNK)
                if not block:
                    break
                digest.update(block)

        return digest.hexdigest().lower() == expected_hash.lower()

    return True

if DEST.exists() and verify(DEST):
    print("Verified existing download")
else:
    if DEST.exists():
        DEST.unlink()

    for attempt in range(1, MAX_ATTEMPTS + 1):
        current = PART.stat().st_size if PART.exists() else 0

        if current > expected:
            PART.unlink()
            current = 0

        if current == expected:
            if verify(PART):
                break
            print("Checksum mismatch; restarting")
            PART.unlink()
            current = 0

        print(
            f"\nAttempt {attempt}/{MAX_ATTEMPTS}",
            f"Starting at {current:,} bytes",
            flush=True
        )

        headers = {"User-Agent": "MarineGuard/1.0"}

        if current:
            headers["Range"] = f"bytes={current}-"

        request = urllib.request.Request(
            url,
            headers=headers
        )

        try:
            with urllib.request.urlopen(
                request, timeout=90
            ) as response:

                status = response.status
                mode = "wb"

                if current and status == 206:
                    content_range = response.headers.get(
                        "Content-Range", ""
                    )
                    expected_prefix = f"bytes {current}-"

                    if not content_range.startswith(expected_prefix):
                        raise RuntimeError(
                            "Unexpected Content-Range: "
                            + content_range
                        )

                    mode = "ab"

                elif current and status == 200:
                    print(
                        "Server ignored Range; restarting download"
                    )
                    current = 0

                elif status not in (200, 206):
                    raise RuntimeError(
                        f"Unexpected HTTP status {status}"
                    )

                with PART.open(mode) as f:
                    while True:
                        chunk = response.read(CHUNK)

                        if not chunk:
                            break

                        f.write(chunk)

                        current += len(chunk)

                        if current > expected:
                            raise RuntimeError(
                                "Downloaded more bytes than expected"
                            )

                        percent = current / expected * 100

                        print(
                            f"\rDownloaded: {percent:.1f}% "
                            f"({current:,}/{expected:,})",
                            end="",
                            flush=True
                        )

                print()

        except Exception as exc:
            print("\nDownload interrupted:", type(exc).__name__)
            print("Retrying if attempts remain")

        if PART.exists() and PART.stat().st_size == expected:
            if verify(PART):
                print("Download verification passed")
                break

            print("Checksum mismatch; restarting")
            PART.unlink()

        if attempt < MAX_ATTEMPTS:
            time.sleep(min(attempt * 2, 10))

    if not verify(PART):
        raise SystemExit(
            "Download incomplete after retries. "
            "Partial file preserved for another run."
        )

    PART.replace(DEST)

print("\n=== DOWNLOAD COMPLETE ===")
print("Saved:", DEST)
print("Size:", DEST.stat().st_size)

connection = sqlite3.connect(
    f"file:{DEST.resolve().as_posix()}?mode=ro",
    uri=True
)

integrity = connection.execute(
    "PRAGMA quick_check"
).fetchone()[0]

print("GeoPackage integrity:", integrity)

if integrity != "ok":
    connection.close()
    raise SystemExit("GeoPackage integrity check failed")

tables = connection.execute(
    "SELECT name FROM sqlite_master "
    "WHERE type='table' ORDER BY name"
).fetchall()

print("\n=== GEOPACKAGE TABLES ===")

for (table,) in tables:
    safe = '"' + table.replace('"', '""') + '"'

    columns = connection.execute(
        f"PRAGMA table_info({safe})"
    ).fetchall()

    print("\nTable:", table)
    print("Columns:", [c[1] for c in columns])

    if table.startswith("gpkg_"):
        continue

    count = connection.execute(
        f"SELECT COUNT(*) FROM {safe}"
    ).fetchone()[0]

    print("Rows:", count)

connection.close()

print("\n=== INSPECTION COMPLETE ===")
