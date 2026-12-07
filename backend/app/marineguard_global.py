import json

from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from app.marineguard_monitoring import require_officer

router = APIRouter(
    prefix="/api/marineguard/global",
    tags=["Global Marine Monitoring"],
    dependencies=[Depends(require_officer)]
)

ROOT = (
    Path(__file__).resolve().parents[1]
    / "AI_model"
    / "outputs"
    / "global_monitoring"
    / "global_scenarios"
)


def read_data(filename):

    path = ROOT / filename

    if not path.exists():
        raise HTTPException(
            404,
            "Run the global scenario engine first"
        )

    return json.loads(
        path.read_text(encoding="utf-8")
    )


@router.get("/summary")
def summary():
    return read_data("summary.json")


@router.get("/spills")
def spills():
    return read_data("global_spills.geojson")


@router.get("/vessels")
def vessels():
    return read_data("global_vessels.geojson")
