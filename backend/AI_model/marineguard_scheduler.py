import argparse
import json
import sqlite3
import subprocess
import sys
import time

from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing

AI = Path(__file__).resolve().parent
ROOT = AI.parents[1]

MONITOR = AI / "outputs/global_monitoring"
DB = MONITOR / "marineguard_monitor.db"
MASTER = AI / "marineguard_master.py"


def queue_status():

    if not DB.exists():
        raise RuntimeError("Monitoring database missing")

    with closing(sqlite3.connect(DB, timeout=15)) as conn:

        return dict(conn.execute("""
            SELECT state, COUNT(*)
            FROM processing_jobs
            GROUP BY state
        """).fetchall())


def completed_scenes():

    with closing(sqlite3.connect(DB, timeout=15)) as conn:

        return {
            row[0] for row in conn.execute("""
                SELECT scene_id
                FROM processing_jobs
                WHERE state = 'prototype_window_complete'
            """)
        }


def save_status(data):

    data["updated_at"] = datetime.now(
        timezone.utc
    ).isoformat()

    target = MONITOR / "scheduler_status.json"
    temporary = target.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(data, indent=2),
        encoding="utf-8"
    )

    temporary.replace(target)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--max-scenes", type=int, default=1
    )

    parser.add_argument(
        "--tiles", type=int, default=4
    )

    parser.add_argument(
        "--interval", type=int, default=300
    )

    args = parser.parse_args()

    if (
        args.max_scenes < 0
        or args.tiles < 1
        or args.interval < 60
    ):
        parser.error("Invalid settings")

    if not MASTER.exists():
        raise RuntimeError("Master engine missing")

    processed = 0
    last_discovery = None

    print("=" * 60)
    print("MARINEGUARD CONTINUOUS SATELLITE PROCESSOR")
    print("=" * 60)

    while True:


        now = time.monotonic()

        if last_discovery is None or now - last_discovery >= 900:

            print("\n=== AUTOMATIC SATELLITE DISCOVERY ===")

            subprocess.run(
                [
                    sys.executable,
                    str(AI / "marineguard_global_watcher.py"),
                    "--once"
                ],
                cwd=ROOT,
                check=True
            )

            last_discovery = time.monotonic()

        subprocess.run(
            [
                sys.executable,
                str(AI / "marineguard_processing_queue.py"),
                "--sync"
            ],
            cwd=ROOT,
            check=True
        )

        queue = queue_status()


        print("\nQueue status:", queue, flush=True)

        pending = sum(
            queue.get(state, 0)
            for state in (
                "queued",
                "ready_for_sar",
                "sar_metadata_ready"
            )
        )

        if pending == 0:

            save_status({
                "status": "waiting_for_satellite",
                "processed_this_session": processed,
                "queue": queue
            })

            if args.max_scenes != 0:
                return 0

            time.sleep(args.interval)
            continue

        before = completed_scenes()

        save_status({
            "status": "processing",
            "processed_this_session": processed,
            "queue": queue
        })

        result = subprocess.run(
            [
                sys.executable,
                str(MASTER),
                "--next-scene",
                "--tiles", str(args.tiles),
                "--skip-ais"
            ],
            cwd=ROOT
        )

        if result.returncode != 0:

            save_status({
                "status": "processing_failed",
                "exit_code": result.returncode,
                "queue": queue_status()
            })

            print("Stopped safely after processing failure.")
            return 1

        new = completed_scenes() - before

        if len(new) != 1:

            print("Unexpected queue transition.")

            save_status({
                "status": "queue_review_required",
                "new_completed_scenes": sorted(new)
            })

            return 1

        scene = next(iter(new))

        markers = list(
            (
                MONITOR / "multi_tile_processing" / scene
            ).glob("*/tile_report.json")
        )

        if not markers:

            save_status({
                "status": "tile_results_missing",
                "scene_id": scene
            })

            return 1

        processed += 1

        save_status({
            "status": "cycle_complete",
            "latest_scene": scene,
            "recorded_tiles": len(markers),
            "processed_this_session": processed,
            "queue": queue_status()
        })

        print("\nSCENE PROCESSING COMPLETE:", scene)
        print("Recorded tiles:", len(markers))
        print("Completed cycles:", processed)

        if args.max_scenes and processed >= args.max_scenes:
            return 0

        time.sleep(args.interval)


if __name__ == "__main__":

    try:
        sys.exit(main())

    except KeyboardInterrupt:
        save_status({"status": "stopped_by_operator"})
        print("\nMonitoring stopped safely.")
