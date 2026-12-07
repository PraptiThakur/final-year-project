import argparse
import json
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path("backend/AI_model")
OUTPUT = ROOT / "outputs/global_monitoring"
OUTPUT.mkdir(parents=True, exist_ok=True)

DATABASE = OUTPUT / "marineguard_monitor.db"
STAC = "https://stac.dataspace.copernicus.eu/v1/search"

REGIONS = {
    "Arabian Sea": [60, 5, 77, 25],
    "Persian Gulf": [47, 23, 57, 31],
    "Mediterranean Sea": [-6, 30, 36, 46],
    "Gulf of Mexico": [-98, 18, -80, 31],
    "North Sea": [-5, 50, 10, 62],
}

def connect_database():
    db = sqlite3.connect(DATABASE)
    db.execute("""
        CREATE TABLE IF NOT EXISTS satellite_scenes (
            scene_id TEXT PRIMARY KEY,
            region TEXT NOT NULL,
            acquisition_time TEXT,
            discovered_at TEXT NOT NULL,
            polarization TEXT,
            processing_status TEXT NOT NULL,
            metadata_json TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS scene_regions (
            scene_id TEXT NOT NULL,
            region TEXT NOT NULL,
            PRIMARY KEY (scene_id, region)
        )
    """)
    db.commit()
    return db

def search_region(region, bbox):
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=3)

    params = {
        "collections": "sentinel-1-grd",
        "bbox": ",".join(map(str, bbox)),
        "datetime": (
            start.strftime("%Y-%m-%dT%H:%M:%SZ")
            + "/"
            + now.strftime("%Y-%m-%dT%H:%M:%SZ")
        ),
        "limit": 100,
    }

    url = STAC + "?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/geo+json",
            "User-Agent": "MarineGuard/1.0",
        },
    )

    with urllib.request.urlopen(
        request, timeout=45
    ) as response:
        data = json.load(response)

    # Initial implementation reads the first page.
    # Pagination will be added before expanding to
    # large or dense global searches.
    return data.get("features", [])

def scan(db):
    print("\n=== MARINEGUARD GLOBAL SATELLITE SCAN ===")
    print("UTC:", datetime.now(timezone.utc).isoformat())

    total_new = 0

    for region, bbox in REGIONS.items():
        print("\nRegion:", region)

        try:
            scenes = search_region(region, bbox)
        except Exception as exc:
            print("Catalog request failed:", str(exc))
            continue

        new_count = 0

        for scene in scenes:
            scene_id = scene.get("id")
            if not scene_id:
                continue

            props = scene.get("properties", {})
            polarizations = props.get(
                "sar:polarizations", []
            ) or []

            if not isinstance(polarizations, list):
                continue

            if "VV" not in polarizations:
                continue

            assets = scene.get("assets", {})

            if "vv" not in assets:
                continue

            acquired = props.get("datetime")

            # Store metadata for the future processing worker.
            metadata = json.dumps(scene)

            cursor = db.execute(
                """
                INSERT OR IGNORE INTO satellite_scenes
                (
                    scene_id, region, acquisition_time,
                    discovered_at, polarization,
                    processing_status, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    scene_id,
                    region,
                    acquired,
                    datetime.now(timezone.utc).isoformat(),
                    ",".join(polarizations),
                    "discovered",
                    metadata,
                ),
            )

            db.execute(
                """
                INSERT OR IGNORE INTO scene_regions
                (scene_id, region)
                VALUES (?, ?)
                """,
                (scene_id, region),
            )

            if cursor.rowcount == 1:
                new_count += 1
                total_new += 1
                print("NEW:", scene_id[:85])

        db.commit()

        print(
            "Matching scenes:", len(scenes),
            "| Newly stored:", new_count
        )

    total = db.execute(
        "SELECT COUNT(*) FROM satellite_scenes"
    ).fetchone()[0]

    pending = db.execute(
        """
        SELECT COUNT(*)
        FROM satellite_scenes
        WHERE processing_status = 'discovered'
        """
    ).fetchone()[0]

    print("\n=== MONITORING SUMMARY ===")
    print("New scenes this scan:", total_new)
    print("Unique scenes stored:", total)
    print("Awaiting processing worker:", pending)
    print("Database:", DATABASE)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--interval", type=int, default=900
    )
    parser.add_argument(
        "--once", action="store_true"
    )
    args = parser.parse_args()

    if args.interval < 60:
        parser.error("Interval must be >= 60 seconds")

    db = connect_database()

    try:
        while True:
            scan(db)

            if args.once:
                break

            print(
                f"\nNext scan in {args.interval} seconds."
            )

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

    finally:
        db.close()

if __name__ == "__main__":
    main()
