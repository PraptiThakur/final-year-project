import argparse
import json
import os
import socket
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "outputs/global_monitoring/marineguard_monitor.db"

STATES = (
    "queued",
    "preflight_running",
    "ready_for_sar",
    "failed",
)

def now():
    return datetime.now(timezone.utc)

def timestamp():
    return now().isoformat()

def connect():
    if not DB_PATH.exists():
        raise SystemExit(
            f"Monitoring database missing: {DB_PATH}"
        )

    db = sqlite3.connect(
        DB_PATH,
        timeout=30,
        isolation_level=None,
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("PRAGMA journal_mode=WAL")

    db.execute("""
        CREATE TABLE IF NOT EXISTS processing_jobs (
            scene_id TEXT PRIMARY KEY,
            state TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            worker_id TEXT,
            lease_until TEXT,
            last_error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(scene_id)
                REFERENCES satellite_scenes(scene_id)
        )
    """)

    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_processing_jobs_state
        ON processing_jobs(state, attempts)
    """)

    return db

def sync_jobs(db):
    current = timestamp()

    cursor = db.execute("""
        INSERT OR IGNORE INTO processing_jobs
            (scene_id, state, created_at, updated_at)
        SELECT
            scene_id, 'queued', ?, ?
        FROM satellite_scenes
        WHERE processing_status = 'discovered'
    """, (current, current))

    print("New queue entries:", cursor.rowcount)

def recover_expired(db):
    current = timestamp()

    db.execute("BEGIN IMMEDIATE")

    try:
        cursor = db.execute("""
            UPDATE processing_jobs
            SET state = CASE
                    WHEN attempts >= max_attempts
                    THEN 'failed'
                    ELSE 'queued'
                END,
                worker_id = NULL,
                lease_until = NULL,
                last_error = 'Previous worker lease expired',
                updated_at = ?
            WHERE state = 'preflight_running'
              AND lease_until < ?
        """, (current, current))

        db.commit()
        return cursor.rowcount

    except Exception:
        db.rollback()
        raise


def prepare_ocean_priority(db):
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            str(ROOT / "marineguard_ocean_screening.py")
        ],
        cwd=ROOT.parents[1],
        check=True
    )

    report_path = (
        ROOT / "outputs/global_monitoring/ocean_screening_report.json"
    )

    report = json.loads(
        report_path.read_text(encoding="utf-8")
    )

    db.execute(
        "CREATE TEMP TABLE IF NOT EXISTS ocean_priority "
        "(scene_id TEXT PRIMARY KEY, ocean_percentage REAL)"
    )

    db.execute("DELETE FROM ocean_priority")

    entries = [
        (item["scene_id"], item["ocean_percentage"])
        for item in report["priority_scenes"]
        if item["ocean_percentage"] >= 80
    ]

    db.executemany(
        "INSERT INTO ocean_priority VALUES (?, ?)",
        entries
    )

    print("Ocean-priority scenes:", len(entries))

    return len(entries)


def claim_job(db):
    if prepare_ocean_priority(db) == 0:
        print('No eligible ocean scenes available')
        return None

    worker = (
        socket.gethostname()
        + "-"
        + str(os.getpid())
        + "-"
        + uuid.uuid4().hex[:8]
    )

    current = timestamp()
    lease = (
        now() + timedelta(minutes=10)
    ).isoformat()

    db.execute("BEGIN IMMEDIATE")

    try:
        row = db.execute("""
            SELECT
                j.scene_id,
                s.region,
                s.acquisition_time,
                s.metadata_json
            FROM processing_jobs AS j
            JOIN satellite_scenes AS s
                ON j.scene_id = s.scene_id
            JOIN ocean_priority AS o
                ON o.scene_id = j.scene_id
            WHERE j.state = 'queued'
              AND j.attempts < j.max_attempts
            ORDER BY
                s.acquisition_time DESC,
                o.ocean_percentage DESC
            LIMIT 1
        """).fetchone()

        if row is None:
            db.commit()
            return None

        db.execute("""
            UPDATE processing_jobs
            SET state = 'preflight_running',
                attempts = attempts + 1,
                worker_id = ?,
                lease_until = ?,
                updated_at = ?
            WHERE scene_id = ?
              AND state = 'queued'
        """, (
            worker,
            lease,
            current,
            row["scene_id"],
        ))

        db.commit()
        return dict(row), worker

    except Exception:
        db.rollback()
        raise

def validate_scene(scene):
    metadata = json.loads(scene["metadata_json"])

    assets = metadata.get("assets", {})
    properties = metadata.get("properties", {})

    required = [
        "vv",
        "schema-calibration-vv",
        "schema-product-vv",
        "schema-noise-vv",
    ]

    missing = [
        name for name in required
        if name not in assets
    ]

    if missing:
        raise ValueError(
            "Missing SAR assets: " + ", ".join(missing)
        )

    polarizations = properties.get(
        "sar:polarizations", []
    ) or []

    if "VV" not in polarizations:
        raise ValueError("VV polarization unavailable")

    mode = properties.get("sar:instrument_mode")

    if mode != "IW":
        raise ValueError(
            f"Unsupported instrument mode: {mode}"
        )

    bbox = metadata.get("bbox")

    if not isinstance(bbox, list) or len(bbox) < 4:
        raise ValueError("Missing geographic footprint")

    return {
        "scene_id": scene["scene_id"],
        "region": scene["region"],
        "acquisition_time": scene["acquisition_time"],
        "instrument_mode": mode,
        "polarizations": polarizations,
        "bbox": bbox,
        "required_assets_present": True,
    }

def finish_job(db, scene_id, worker, state, error=None):
    if state not in ("ready_for_sar", "queued", "failed"):
        raise ValueError("Invalid completion state")

    cursor = db.execute("""
        UPDATE processing_jobs
        SET state = ?,
            worker_id = NULL,
            lease_until = NULL,
            last_error = ?,
            updated_at = ?
        WHERE scene_id = ?
          AND worker_id = ?
          AND state = 'preflight_running'
    """, (
        state, error, timestamp(),
        scene_id, worker,
    ))

    if cursor.rowcount != 1:
        raise RuntimeError(
            "Job lease is no longer owned by this worker"
        )

def run_once(db):
    claimed = claim_job(db)

    if claimed is None:
        print("No queued scenes available")
        return

    scene, worker = claimed
    scene_id = scene["scene_id"]

    print("\n=== CLAIMED SATELLITE JOB ===")
    print("Scene:", scene_id)
    print("Region:", scene["region"])
    print("Worker:", worker)

    try:
        result = validate_scene(scene)

        output = (
            ROOT / "outputs/global_monitoring/preflight"
        )
        output.mkdir(parents=True, exist_ok=True)

        report = output / (scene_id + ".json")
        temporary = report.with_suffix(".json.tmp")

        temporary.write_text(
            json.dumps(result, indent=2),
            encoding="utf-8",
        )
        temporary.replace(report)

        finish_job(
            db, scene_id, worker,
            "ready_for_sar",
        )

        print("\nPREFLIGHT: PASSED")
        print("Instrument mode:", result["instrument_mode"])
        print("Polarizations:", result["polarizations"])
        print("Next state: ready_for_sar")
        print("Report:", report)

    except Exception as exc:
        attempts = db.execute("""
            SELECT attempts, max_attempts
            FROM processing_jobs
            WHERE scene_id = ?
        """, (scene_id,)).fetchone()

        final_failure = (
            attempts["attempts"] >= attempts["max_attempts"]
        )

        next_state = (
            "failed" if final_failure else "queued"
        )

        finish_job(
            db, scene_id, worker,
            next_state, str(exc)[:1000],
        )

        print("\nPREFLIGHT: FAILED")
        print("Reason:", str(exc))
        print("Next state:", next_state)

def show_status(db):
    print("\n=== MARINEGUARD PROCESSING QUEUE ===")

    rows = db.execute("""
        SELECT state, COUNT(*) AS count
        FROM processing_jobs
        GROUP BY state
        ORDER BY state
    """).fetchall()

    for row in rows:
        print(f"{row['state']}: {row['count']}")

    total = db.execute("""
        SELECT COUNT(*) FROM processing_jobs
    """).fetchone()[0]

    print("Total queued/recorded jobs:", total)

    print("\nRecent ready scenes:")
    rows = db.execute("""
        SELECT scene_id
        FROM processing_jobs
        WHERE state = 'ready_for_sar'
        ORDER BY updated_at DESC
        LIMIT 5
    """).fetchall()

    for row in rows:
        print(row["scene_id"])

def main():
    parser = argparse.ArgumentParser()

    group = parser.add_mutually_exclusive_group(
        required=True
    )
    group.add_argument("--sync", action="store_true")
    group.add_argument("--once", action="store_true")
    group.add_argument("--status", action="store_true")

    args = parser.parse_args()
    db = connect()

    try:
        if args.sync:
            sync_jobs(db)
            show_status(db)

        elif args.once:
            count = recover_expired(db)
            print("Recovered expired jobs:", count)
            run_once(db)
            show_status(db)

        elif args.status:
            show_status(db)

    finally:
        db.close()

if __name__ == "__main__":
    main()
