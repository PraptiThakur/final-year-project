
import json
import re
import sqlite3
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Depends
from app.api.auth import current_user
from app.models.auth import User

def require_officer(user: User = Depends(current_user)):
    if user.role not in ("officer", "admin"):
        raise HTTPException(status_code=403, detail="Officer access required")
    return user


router = APIRouter(
    prefix="/api/marineguard",
    tags=["MarineGuard Global Monitoring"],
    dependencies=[Depends(require_officer)],
)

AI_ROOT = Path(__file__).resolve().parents[1] / "AI_model"

MONITOR = AI_ROOT / "outputs" / "global_monitoring"
DATABASE = MONITOR / "marineguard_monitor.db"
RESULTS = MONITOR / "sar_preprocessed"

SAFE_SCENE = re.compile(r"^[A-Za-z0-9_-]{1,180}$")


def database():
    if not DATABASE.exists():
        raise HTTPException(
            status_code=503,
            detail="Monitoring database unavailable",
        )

    connection = sqlite3.connect(
        f"file:{DATABASE.as_posix()}?mode=ro",
        uri=True,
        timeout=10,
    )

    connection.row_factory = sqlite3.Row
    return connection


def analysis_for(scene_id):
    if not SAFE_SCENE.fullmatch(scene_id):
        raise HTTPException(400, "Invalid scene identifier")

    return (
        RESULTS
        / scene_id
        / "segformer_detection"
        / "candidate_analysis.json"
    )


@router.get("/summary")
def monitoring_summary():
    with database() as db:
        total = db.execute(
            "SELECT COUNT(*) FROM satellite_scenes"
        ).fetchone()[0]

        statuses = db.execute("""
            SELECT state, COUNT(*) AS total
            FROM processing_jobs
            GROUP BY state
        """).fetchall()

        regions = db.execute("""
            SELECT region, COUNT(*) AS total
            FROM scene_regions
            GROUP BY region
            ORDER BY region
        """).fetchall()

    return {
        "satellite_scenes": total,
        "processing_states": {
            row["state"]: row["total"]
            for row in statuses
        },
        "regions": {
            row["region"]: row["total"]
            for row in regions
        },
        "monitoring_mode": "catalog_polling",
        "inference_mode": "prototype",
        "detections_verified": False,
    }


@router.get("/scenes")
def list_scenes(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    with database() as db:
        rows = db.execute("""
            SELECT
                s.scene_id,
                s.region,
                s.acquisition_time,
                s.discovered_at,
                s.metadata_json,
                COALESCE(j.state, s.processing_status)
                    AS state
            FROM satellite_scenes AS s
            LEFT JOIN processing_jobs AS j
                ON j.scene_id = s.scene_id
            ORDER BY s.acquisition_time DESC
            LIMIT ? OFFSET ?
        """, (limit, offset)).fetchall()

    scenes = []
    for row in rows:
        scene = dict(row)
        raw_metadata = scene.pop("metadata_json", None)
        scene["bbox"] = None
        if raw_metadata:
            try:
                metadata = json.loads(raw_metadata)
                bbox = metadata.get("bbox")
                if (isinstance(bbox, list) and len(bbox) == 4
                        and all(isinstance(v, (int, float)) for v in bbox)):
                    scene["bbox"] = bbox
            except (ValueError, TypeError):
                pass
        scenes.append(scene)

    return {
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "scenes": scenes,
    }


@router.get("/scenes/{scene_id}/candidates")
def get_scene_candidates(scene_id: str):
    path = analysis_for(scene_id)

    with database() as db:
        scene = db.execute("""
            SELECT scene_id, acquisition_time, region
            FROM satellite_scenes
            WHERE scene_id = ?
        """, (scene_id,)).fetchone()

    if scene is None:
        raise HTTPException(404, "Satellite scene not found")

    if not path.exists():
        raise HTTPException(
            404,
            "Candidate analysis not available for this scene",
        )

    geojson_path = path.with_name(
        "candidate_regions.geojson"
    )

    if not geojson_path.exists():
        raise HTTPException(
            404, "Candidate GeoJSON not available"
        )

    # Guard against unexpectedly large local files.
    max_size = 20 * 1024 * 1024

    if (
        path.stat().st_size > max_size
        or geojson_path.stat().st_size > max_size
    ):
        raise HTTPException(
            413, "Candidate analysis exceeds response limit"
        )

    try:
        report = json.loads(
            path.read_text(encoding="utf-8")
        )
        geojson = json.loads(
            geojson_path.read_text(encoding="utf-8")
        )
    except (ValueError, OSError):
        raise HTTPException(
            500, "Candidate result file is invalid"
        )

    # Avoid exposing absolute local paths or arbitrary metadata.
    return {
        "scene": dict(scene),
        "summary": {
            "valid_pixels": report.get("valid_pixels"),
            "candidate_pixels": report.get("candidate_pixels"),
            "candidate_fraction": report.get("candidate_fraction"),
            "connected_regions": report.get(
                "total_connected_regions"
            ),
            "displayed_regions": report.get(
                "regions_displayed"
            ),
            "near_boundary_regions": report.get(
                "candidate_regions_near_invalid_boundary"
            ),
        },
        "geojson": geojson,
        "verification_status": "unverified_candidate",
        "warnings": report.get("warnings", []),
    }
