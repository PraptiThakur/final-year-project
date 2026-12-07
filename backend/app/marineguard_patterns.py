import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from app.marineguard_monitoring import require_officer

router = APIRouter(
    prefix="/api/marineguard/patterns",
    tags=["MarineGuard Pattern Intelligence"],
    dependencies=[Depends(require_officer)]
)

ROOT = (
    Path(__file__).resolve().parents[1]
    / "AI_model/outputs/global_monitoring"
)

PATTERNS = ROOT / "pattern_intelligence"


def read_json(path, default=None):

    if not path.exists():
        return default

    return json.loads(
        path.read_text(encoding="utf-8")
    )


@router.get("/summary")
def summary():

    data = read_json(
        PATTERNS / "global_pattern_summary.json"
    )

    if data is None:
        return {
            "status": "awaiting_analysis",
            "analyzed_candidates": 0,
            "pattern_counts": {},
            "scenes": []
        }

    scenes = []

    for path in PATTERNS.glob("*/pattern_report.json"):

        report = read_json(path)

        if report:
            from app.marineguard_satellite_catalog import scene_metadata
            scenes.append({**report, **scene_metadata(report.get("scene_id") or path.parent.name)})

    scenes.sort(
        key=lambda x: x.get("scene_id", ""),
        reverse=True
    )

    return {
        **data,
        "status": "ready",
        "scene_reports": scenes,
        "verification": "unverified_candidates"
    }


@router.get("/scenes/{scene_id}")
def scene_candidates(
    scene_id: str,
    pattern: str = "all",
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0)
):

    if not re.fullmatch(
        r"[A-Za-z0-9_-]+", scene_id
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid scene identifier"
        )

    allowed = {
        "all", "linear", "compact",
        "fragmented", "irregular"
    }

    if pattern not in allowed:
        raise HTTPException(
            status_code=400,
            detail="Invalid pattern type"
        )

    data = read_json(
        PATTERNS / scene_id / "pattern_candidates.geojson"
    )

    if data is None:
        raise HTTPException(
            status_code=404,
            detail="Pattern analysis unavailable"
        )

    features = data.get("features", [])

    if pattern != "all":

        features = [
            f for f in features
            if f.get("properties", {}).get(
                "pattern_type"
            ) == pattern
        ]

    features.sort(
        key=lambda f: float(
            f.get("properties", {}).get(
                "mean_model_score"
            ) or 0
        ),
        reverse=True
    )

    return {
        "type": "FeatureCollection",
        "total": len(features),
        "offset": offset,
        "features": features[offset:offset + limit],
        "verification": "unverified_candidates"
    }


@router.get("/scenes/{scene_id}/investigation")
def candidate_investigation(
    scene_id: str,
    detection_id: str = Query(..., max_length=500)
):
    from app.marineguard_geographic_intelligence import investigate

    if not re.fullmatch(r"[A-Za-z0-9_-]+", scene_id):
        raise HTTPException(400, "Invalid scene identifier")

    return investigate(scene_id, detection_id)
