import argparse
import json
import sqlite3
import subprocess
import sys
import time
import os

from pathlib import Path
from datetime import datetime, timezone

import requests

AI = Path(__file__).resolve().parent
ROOT = AI.parents[1]
BACKEND = ROOT / "backend"
MONITOR = AI / "outputs/global_monitoring"

DB = MONITOR / "marineguard_monitor.db"

PIPELINE = [
    "marineguard_detection_intelligence.py",
    "marineguard_rank_candidates.py",
    "marineguard_environmental_engine.py",
    "marineguard_wind_engine.py",
    "marineguard_pattern_engine.py"
]

OPTIONAL = [
    "marineguard_trajectory_engine.py",
    "marineguard_vessel_engine.py"
]


def run_script(name, *args):

    script = AI / name

    if not script.exists():
        raise RuntimeError(f"Missing script: {name}")

    print("\n" + "=" * 60)
    print("RUNNING:", name)
    print("=" * 60, flush=True)

    subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT,
        check=True
    )


def completed_scenes():

    if not DB.exists():
        raise RuntimeError("Monitoring database missing")

    with sqlite3.connect(DB) as conn:

        rows = conn.execute("""
            SELECT scene_id FROM processing_jobs
            WHERE state = 'prototype_window_complete'
        """).fetchall()

    return {row[0] for row in rows}


def process_next_scene(limit):

    before = completed_scenes()

    run_script(
        "marineguard_autonomous_engine.py"
    )

    after = completed_scenes()

    new = sorted(after - before)

    if len(new) != 1:
        raise RuntimeError(
            f"Expected one newly completed scene, found {len(new)}. "
            "Inspect processing queue before continuing."
        )

    scene = new[0]

    print("New scene:", scene)

    run_script(
        "marineguard_multi_tile_engine.py",
        "--scene", scene,
        "--limit", str(limit)
    )


def tile_signature():

    return tuple(
        (str(p), p.stat().st_mtime_ns, p.stat().st_size)
        for p in sorted(
            (MONITOR / "multi_tile_processing").glob(
                "*/*/tile_report.json"
            )
        )
    )


def sync_database():

    print("\n=== SYNCHRONIZING INCIDENT DATABASE ===")

    subprocess.run(
        [
            sys.executable,
            "-c",
            "import json; "
            "from app.marineguard_incidents import sync_incidents; "
            "print(json.dumps(sync_incidents(), indent=2))"
        ],
        cwd=BACKEND,
        check=True
    )


def refresh_ais(contact):

    print("\n=== REFRESHING MUMBAI AIS ===")

    response = requests.get(
        "https://ais.openwaters.io/v1/vessels",
        params={
            "bbox": "18,71,20,74",
            "max_age": "30m"
        },
        headers={
            "User-Agent": f"MarineGuard/1.0 ({contact})"
        },
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    if (
        data.get("type") != "FeatureCollection"
        or not isinstance(data.get("features"), list)
    ):
        raise RuntimeError("Invalid AIS response")

    data["metadata"] = {
        "provider": "Open Waters AIS",
        "region": "Mumbai Coast",
        "retrieved_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "requested_max_age": "30m",
        "coverage_complete": False,
        "pollution_attribution": "not_established"
    }

    folder = MONITOR / "live_vessels"
    folder.mkdir(parents=True, exist_ok=True)

    target = folder / "mumbai_vessels.geojson"
    temporary = target.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(data, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    temporary.replace(target)

    print("AIS snapshot vessels:", len(data["features"]))


def run_intelligence():

    for script in PIPELINE:
        run_script(script)

    sync_database()

    failures = []

    for script in OPTIONAL:

        try:
            run_script(script)

        except Exception as error:
            failures.append(script)
            print("Optional module failed:", error)

    return failures


def save_status(status):

    MONITOR.mkdir(parents=True, exist_ok=True)

    target = MONITOR / "master_status.json"
    temporary = target.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(status, indent=2),
        encoding="utf-8"
    )

    temporary.replace(target)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--watch", action="store_true"
    )

    parser.add_argument(
        "--next-scene", action="store_true"
    )

    parser.add_argument(
        "--tiles", type=int, default=4
    )

    parser.add_argument(
        "--interval", type=int, default=300
    )

    parser.add_argument(
        "--skip-ais", action="store_true"
    )

    args = parser.parse_args()

    if args.interval < 60 or args.tiles < 1:
        parser.error("Invalid interval or tile count")

    print("=" * 60)
    print("MARINEGUARD MASTER AUTOMATION ENGINE")
    print("=" * 60)

    contact = os.environ.get("MARINEGUARD_CONTACT", "")

    if not args.skip_ais and not contact:
        contact = input(
            "Enter project URL or contact email: "
        ).strip()

        if not contact:
            raise SystemExit("Contact required for AIS")

    if args.next_scene:
        process_next_scene(args.tiles)

    previous = None
    intelligence_errors = []

    while True:

        status = {
            "updated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "mode": "watch" if args.watch else "once"
        }

        signature = tile_signature()

        try:

            if not signature:
                raise RuntimeError(
                    "No processed tile reports available"
                )

            if signature != previous:

                intelligence_errors = run_intelligence()
                previous = signature

                status["intelligence"] = "completed"

            else:

                status["intelligence"] = "unchanged"

        except Exception as error:

            print("Intelligence error:", error)

            status["intelligence"] = "failed"
            status["intelligence_error"] = str(error)

        status["optional_module_failures"] = (
            intelligence_errors
        )

        if args.skip_ais:

            status["ais"] = "skipped"

        else:

            try:
                refresh_ais(contact)
                status["ais"] = "updated"

            except Exception as error:
                print("AIS refresh failed:", error)
                status["ais"] = "failed"

        save_status(status)

        print("\n=== MASTER CYCLE FINISHED ===")
        print(json.dumps(status, indent=2))

        if not args.watch:
            failed = (
                status["intelligence"] == "failed"
                or status["ais"] == "failed"
                or bool(intelligence_errors)
            )
            return 1 if failed else 0

        print("Next cycle in", args.interval, "seconds")
        time.sleep(args.interval)


if __name__ == "__main__":

    try:
        sys.exit(main())

    except KeyboardInterrupt:
        print("\nMarineGuard automation stopped.")
