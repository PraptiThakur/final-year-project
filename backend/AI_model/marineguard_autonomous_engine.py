import ast
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AI = ROOT / "backend" / "AI_model"
MONITOR = AI / "outputs" / "global_monitoring"
DB = MONITOR / "marineguard_monitor.db"

CHECKPOINT = (
    AI / "outputs" / "sentinel1_model"
    / "marineguard_segformer_b0_strong.pt"
)

WINDOW_SIZE = 1024


def run(script, *args):
    path = AI / script

    if not path.exists():
        raise RuntimeError(f"Missing script: {path}")

    print(f"\n>>> RUNNING: {script}", flush=True)

    subprocess.run(
        [sys.executable, str(path), *map(str, args)],
        cwd=ROOT,
        check=True,
    )


def jobs(state):
    with sqlite3.connect(DB, timeout=30) as db:
        return [
            row[0]
            for row in db.execute(
                """
                SELECT scene_id
                FROM processing_jobs
                WHERE state = ?
                ORDER BY updated_at
                """,
                (state,),
            )
        ]


def require_one(state):
    rows = jobs(state)

    if len(rows) != 1:
        raise RuntimeError(
            f"Expected one {state} job, found {len(rows)}"
        )

    return rows[0]


def result_folder(scene):
    return MONITOR / "sar_preprocessed" / scene


def validate_results(scene):
    folder = result_folder(scene)
    detection = folder / "segformer_detection"

    report = json.loads(
        (folder / "processing_report.json").read_text(
            encoding="utf-8"
        )
    )

    analysis = json.loads(
        (detection / "candidate_analysis.json").read_text(
            encoding="utf-8"
        )
    )

    geojson = json.loads(
        (detection / "candidate_regions.geojson").read_text(
            encoding="utf-8"
        )
    )

    if report["scene_id"] != scene:
        raise RuntimeError("Incorrect processing scene")

    if analysis["scene_id"] != scene:
        raise RuntimeError("Incorrect analysis scene")

    if analysis["valid_pixels"] <= 0:
        raise RuntimeError("No valid inference pixels")

    if not (
        0 <= analysis["candidate_pixels"]
        <= analysis["valid_pixels"]
    ):
        raise RuntimeError("Invalid candidate pixel count")

    if geojson["type"] != "FeatureCollection":
        raise RuntimeError("Invalid GeoJSON")

    if len(geojson["features"]) != analysis["regions_displayed"]:
        raise RuntimeError("Candidate count mismatch")

    for name in (
        "mumbai_oil_probability.tif",
        "mumbai_oil_mask.tif",
        "mumbai_oil_overlay.png",
    ):
        if not (detection / name).is_file():
            raise RuntimeError(f"Missing result: {name}")

    return analysis


def mark_complete(scene):
    analysis = validate_results(scene)

    with sqlite3.connect(DB, timeout=30) as db:
        cursor = db.execute(
            """
            UPDATE processing_jobs
            SET state = ?,
                updated_at = ?
            WHERE scene_id = ?
              AND state = ?
            """,
            (
                "prototype_window_complete",
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                scene,
                "sar_metadata_ready",
            ),
        )

        if cursor.rowcount != 1:
            raise RuntimeError("Unexpected queue state")

        db.commit()

    print("\n=== PROTOTYPE PROCESSING COMPLETE ===")
    print("Scene:", scene)
    print("Valid pixels:", analysis["valid_pixels"])
    print("Candidate pixels:", analysis["candidate_pixels"])
    print("Candidate regions:", analysis["regions_displayed"])
    print("Verification: UNVERIFIED")


def run_with_setting(script, variable, value):
    source_path = AI / script

    tree = ast.parse(
        source_path.read_text(encoding="utf-8-sig")
    )

    matches = []

    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(
                isinstance(target, ast.Name)
                and target.id == variable
                for target in node.targets
            ):
                matches.append(node)

    if len(matches) != 1:
        raise RuntimeError(
            f"Cannot safely configure {variable} in {script}"
        )

    matches[0].value = ast.Constant(value=value)

    ast.fix_missing_locations(tree)
    source = ast.unparse(tree)

    compile(source, script, "exec")

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".py",
        prefix="_marineguard_worker_",
        dir=AI,
        encoding="utf-8",
        delete=False,
    ) as temporary:
        temporary.write(source)
        path = Path(temporary.name)

    try:
        run(path.name)
    finally:
        path.unlink(missing_ok=True)


def main():
    print("=" * 55)
    print("MARINEGUARD AUTONOMOUS ENGINE V1")
    print("Processing window:", WINDOW_SIZE)
    print("Mode: experimental candidate detection")
    print("=" * 55)

    if not DB.exists():
        raise RuntimeError("Monitoring database missing")

    if not CHECKPOINT.exists():
        raise RuntimeError("SegFormer checkpoint missing")

    # Register the previously completed prototype result.
    ready = jobs("sar_metadata_ready")

    if len(ready) > 1:
        raise RuntimeError(
            "Multiple metadata-ready jobs. "
            "Resolve queue selection before processing."
        )

    if ready:
        scene = ready[0]

        try:
            validate_results(scene)
        except (OSError, ValueError, KeyError, RuntimeError):
            print("Existing job requires processing")
        else:
            mark_complete(scene)

    # Prepare one new satellite job.
    if not jobs("sar_metadata_ready"):
        if not jobs("ready_for_sar"):
            run(
                "marineguard_processing_queue.py",
                "--sync",
            )

            run(
                "marineguard_processing_queue.py",
                "--once",
            )

        require_one("ready_for_sar")

        run("marineguard_sar_worker.py")

    scene = require_one("sar_metadata_ready")

    print("\nSelected scene:", scene)

    # Larger SAR window without modifying the original script.
    run_with_setting(
        "marineguard_sar_image_worker.py",
        "WINDOW_SIZE",
        WINDOW_SIZE,
    )

    run("marineguard_auto_geocode.py")

    folder = result_folder(scene)

    raster = folder / "vv_sigma0_geocoded_prototype.tif"
    detection = folder / "segformer_detection"

    if not raster.exists():
        raise RuntimeError("Geocoded raster missing")

    run(
        "predict_marineguard_segformer_fixed.py",
        "--input", raster,
        "--checkpoint", CHECKPOINT,
        "--output", detection,
        "--threshold", "0.5",
        "--stride", "128",
        "--batch-size", "1",
    )

    # Remove the hardcoded scene ID at runtime.
    run_with_setting(
        "marineguard_analyze_candidates.py",
        "SCENE",
        scene,
    )

    mark_complete(scene)

    run(
        "marineguard_processing_queue.py",
        "--status",
    )


if __name__ == "__main__":
    started = time.perf_counter()

    try:
        main()
    except Exception as exc:
        print("\nENGINE STOPPED:", type(exc).__name__)
        print(str(exc))
        raise SystemExit(1)

    print(
        "\nElapsed seconds:",
        round(time.perf_counter() - started, 2),
    )
