import json
import re

from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query

from app.marineguard_monitoring import require_officer

ROOT = (
    Path(__file__).resolve().parents[1]
    / "AI_model/outputs/global_monitoring"
)

router = APIRouter(
    prefix="/api/marineguard/intelligence",
    tags=["MarineGuard Intelligence"],
    dependencies=[Depends(require_officer)]
)


def read_json(path):

    if not path.exists():
        return None

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def validate_scene(scene_id):

    if not re.fullmatch(r"[A-Za-z0-9_-]+", scene_id):
        raise HTTPException(400, "Invalid scene ID")

    return scene_id


@router.get("/summary")
def summary():

    scenes = []
    total_candidates = 0
    low_wind = 0
    favorable_wind = 0
    trajectories = 0

    for path in sorted(
        (ROOT / "wind_intelligence").glob(
            "*/wind_report.json"
        )
    ):

        wind = read_json(path)
        scene = validate_scene(path.parent.name)

        trajectory = read_json(
            ROOT / "trajectory_intelligence"
            / scene / "trajectory_report.json"
        ) or {}

        vessel = read_json(
            ROOT / "vessel_intelligence"
            / scene / "vessel_intelligence_report.json"
        ) or {}

        counts = wind.get(
            "wind_assessment_counts", {}
        )

        total_candidates += wind.get(
            "total_candidates", 0
        )

        low_wind += counts.get(
            "low_wind_lookalike_risk", 0
        )

        favorable_wind += counts.get(
            "favorable_wind_conditions", 0
        )

        trajectories += trajectory.get(
            "trajectory_scenarios", 0
        )

        scenes.append({
            "scene_id": scene,
            "wind": wind,
            "trajectory": trajectory,
            "historical_ais": vessel
        })

    live = read_json(
        ROOT / "live_vessels"
        / "mumbai_vessels.geojson"
    )

    return {
        "system": "MarineGuard",
        "processed_intelligence_scenes": len(scenes),
        "raw_candidate_polygons": total_candidates,
        "low_wind_candidates": low_wind,
        "favorable_wind_candidates": favorable_wind,
        "trajectory_scenarios": trajectories,
        "mumbai_snapshot_vessels": (
            len(live["features"]) if live else None
        ),
        "ais_snapshot_metadata": (
            live.get("metadata") if live else None
        ),
        "confirmed_oil_spills": 0,
        "scenes": scenes
    }


@router.get("/scenes/{scene_id}/candidates")
def candidates(
    scene_id: str,
    wind: str = "all",
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0)
):

    scene = validate_scene(scene_id)

    data = read_json(
        ROOT / "wind_intelligence"
        / scene / "wind_assessed_candidates.geojson"
    )

    if data is None:
        raise HTTPException(404, "Candidate results unavailable")

    features = data["features"]

    if wind != "all":
        features = [
            f for f in features
            if f["properties"].get("wind_assessment") == wind
        ]

    features = sorted(
        features,
        key=lambda f: f["properties"].get(
            "mean_model_score", 0
        ),
        reverse=True
    )

    return {
        "type": "FeatureCollection",
        "total": len(features),
        "offset": offset,
        "features": features[offset:offset + limit]
    }


@router.get("/scenes/{scene_id}/trajectories")
def trajectories(scene_id: str):

    scene = validate_scene(scene_id)

    data = read_json(
        ROOT / "trajectory_intelligence"
        / scene / "spill_trajectories.geojson"
    )

    if data is None:
        raise HTTPException(404, "Trajectory results unavailable")

    return data


@router.get("/live-vessels")
def live_vessels():

    data = read_json(
        ROOT / "live_vessels"
        / "mumbai_vessels.geojson"
    )

    if data is None:
        raise HTTPException(404, "AIS snapshot unavailable")

    return data
