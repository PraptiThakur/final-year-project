import json
import sqlite3
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.marineguard_monitoring import require_officer

ROOT = (
    Path(__file__).resolve().parents[1]
    / "AI_model/outputs/global_monitoring"
)

DB = ROOT / "marineguard_incidents.db"

router = APIRouter(
    prefix="/api/marineguard/incidents",
    tags=["MarineGuard Incidents"],
    dependencies=[Depends(require_officer)]
)

def connect():
    ROOT.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(DB, timeout=15)
    conn.row_factory = sqlite3.Row

    conn.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            detection_id TEXT PRIMARY KEY,
            scene_id TEXT NOT NULL,
            model_score REAL,
            area_km2 REAL,
            wind_assessment TEXT,
            evidence_json TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            officer_notes TEXT DEFAULT '',
            updated_at TEXT
        )
    """)

    conn.commit()
    return conn


@router.post("/sync")
def sync_incidents():

    files = sorted(
        (ROOT / "wind_intelligence").glob(
            "*/wind_assessed_candidates.geojson"
        )
    )

    if not files:
        raise HTTPException(404, "Detection evidence unavailable")

    imported = 0

    with closing(connect()) as conn:
        with conn:

            for path in files:

                data = json.loads(
                    path.read_text(encoding="utf-8")
                )

                for feature in data["features"]:

                    p = feature["properties"]

                    conn.execute("""
                        INSERT INTO incidents (
                            detection_id, scene_id,
                            model_score, area_km2,
                            wind_assessment, evidence_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(detection_id) DO UPDATE SET
                            model_score = excluded.model_score,
                            area_km2 = excluded.area_km2,
                            wind_assessment = excluded.wind_assessment,
                            evidence_json = excluded.evidence_json
                    """, (
                        p["detection_id"],
                        path.parent.name,
                        p.get("mean_model_score"),
                        p.get("estimated_area_km2"),
                        p.get("wind_assessment"),
                        json.dumps(feature, allow_nan=False)
                    ))

                    imported += 1

        total = conn.execute(
            "SELECT COUNT(*) FROM incidents"
        ).fetchone()[0]

    return {
        "synced": imported,
        "total_incidents": total,
        "verification": "unverified_candidates"
    }


@router.get("/")
def list_incidents():

    with closing(connect()) as conn:

        rows = conn.execute("""
            SELECT detection_id, scene_id,
                   model_score, area_km2,
                   wind_assessment, status,
                   officer_notes, updated_at
            FROM incidents
            ORDER BY
                CASE WHEN status = 'pending' THEN 0 ELSE 1 END,
                CASE WHEN wind_assessment =
                    'favorable_wind_conditions' THEN 0 ELSE 1 END,
                model_score DESC
            LIMIT 100
        """).fetchall()

        counts = conn.execute("""
            SELECT status, COUNT(*) AS total
            FROM incidents GROUP BY status
        """).fetchall()

    return {
        "incidents": [dict(row) for row in rows],
        "counts": {
            row["status"]: row["total"]
            for row in counts
        }
    }


class Review(BaseModel):

    status: Literal[
        "pending",
        "under_investigation",
        "dismissed"
    ]

    notes: str = Field(default="", max_length=5000)


@router.patch("/{detection_id}")
def update_incident(detection_id: str, review: Review):

    with closing(connect()) as conn:
        with conn:

            result = conn.execute("""
                UPDATE incidents
                SET status = ?,
                    officer_notes = ?,
                    updated_at = ?
                WHERE detection_id = ?
            """, (
                review.status,
                review.notes,
                datetime.now(timezone.utc).isoformat(),
                detection_id
            ))

            if result.rowcount == 0:
                raise HTTPException(404, "Incident not found")

    return {"saved": True, "status": review.status}
