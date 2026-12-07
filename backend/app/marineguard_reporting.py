import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from app.marineguard_monitoring import require_officer

router = APIRouter(prefix="/api/marineguard/reporting", dependencies=[Depends(require_officer)])
ROOT = Path(__file__).resolve().parents[1] / "AI_model/outputs/global_monitoring"
DB = ROOT / "response_exercises.db"
AUTHORITIES = {"India":"Indian Coast Guard", "United States of America":"US Coast Guard", "United States":"US Coast Guard", "United Kingdom":"Maritime and Coastguard Agency", "Australia":"Australian Maritime Safety Authority", "Japan":"Japan Coast Guard", "Singapore":"Maritime and Port Authority", "France":"Regional maritime authority (France)"}
STAGES = [
    ("Registered", "MarineGuard", "Suspected pollution case registered for exercise review."),
    ("Dispatched", "MarineGuard", "Report placed in the simulated authority inbox. No external transmission."),
    ("Acknowledged", "Simulated regional duty officer", "Report received; preliminary evidence review requested."),
    ("Investigation initiated", "Simulated pollution response division", "Satellite evidence and historical vessel records requested."),
    ("Response team assigned", "Simulated response coordinator", "Exercise response team assigned for further assessment."),
    ("Response monitoring", "Simulated regional duty officer", "Exercise monitoring initiated; pollution remains unverified.")]

def now():
    return datetime.now(timezone.utc).isoformat()

@contextmanager
def connection():
    ROOT.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        db.execute("CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY, detection_id TEXT UNIQUE NOT NULL, evidence TEXT NOT NULL, stage INTEGER NOT NULL, events TEXT NOT NULL, created_at TEXT NOT NULL)")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def serialize(row):
    if row is None:
        raise HTTPException(404, "Report not found")
    return {"id":row["id"], "detection_id":row["detection_id"], "evidence":json.loads(row["evidence"]), "stage":row["stage"], "status":STAGES[row["stage"]][0], "events":json.loads(row["events"]), "created_at":row["created_at"], "mode":"exercise", "external_transmission":False}

def event(stage):
    status, actor, message = STAGES[stage]
    return dict(status=status, actor=actor, message=message, time=now())

class Register(BaseModel):
    scene_id: str = Field(min_length=1, max_length=200)
    detection_id: str = Field(min_length=1, max_length=500)

@router.post("/reports")
def register(body: Register):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", body.scene_id):
        raise HTTPException(400, "Invalid scene identifier")
    with connection() as db:
        existing = db.execute("SELECT * FROM reports WHERE detection_id=?", (body.detection_id,)).fetchone()
        if existing:
            return serialize(existing)
    path = ROOT / "pattern_intelligence" / body.scene_id / "pattern_candidates.geojson"
    if not path.is_file():
        raise HTTPException(404, "Scene not found")
    data = json.loads(path.read_text(encoding="utf-8"))
    feature = next((f for f in data.get("features", []) if f.get("properties", {}).get("detection_id") == body.detection_id), None)
    if feature is None:
        raise HTTPException(404, "Candidate not found")
    from app.marineguard_geographic_intelligence import investigate
    geo = investigate(body.scene_id, body.detection_id)
    p = feature["properties"]
    country = geo.get("nearest_country")
    authority = AUTHORITIES.get(country, f"Regional maritime authority ({country})" if country else "Regional coordination desk")
    evidence = {"scene_id":body.scene_id, **geo, "pattern":p.get("pattern_type"), "area_km2":p.get("estimated_area_km2"), "model_score":p.get("mean_model_score"), "wind_speed_ms":p.get("wind_speed_ms"), "wind_assessment":p.get("wind_assessment"), "authority":authority, "jurisdiction":"Suggested by nearest mapped country; maritime jurisdiction not verified", "verification":"Unverified candidate", "responsible_vessel":"Not established"}
    ident = "MG-EX-" + datetime.now(timezone.utc).strftime("%Y") + "-" + uuid.uuid4().hex[:10].upper()
    with connection() as db:
        db.execute("INSERT OR IGNORE INTO reports VALUES (?,?,?,?,?,?)", (ident,body.detection_id,json.dumps(evidence,allow_nan=False),0,json.dumps([event(0)]),now()))
        return serialize(db.execute("SELECT * FROM reports WHERE detection_id=?",(body.detection_id,)).fetchone())

@router.get("/reports")
def list_reports():
    with connection() as db:
        return [serialize(r) for r in db.execute("SELECT * FROM reports ORDER BY created_at DESC LIMIT 200")]

@router.post("/reports/{ident}/advance")
def advance(ident: str):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        report = serialize(db.execute("SELECT * FROM reports WHERE id=?",(ident,)).fetchone())
        if report["stage"] < len(STAGES)-1:
            stage = report["stage"]+1
            events = report["events"]+[event(stage)]
            db.execute("UPDATE reports SET stage=?,events=? WHERE id=?",(stage,json.dumps(events),ident))
        return serialize(db.execute("SELECT * FROM reports WHERE id=?",(ident,)).fetchone())

@router.get("/reports/{ident}/pdf")
def pdf(ident: str):
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.pagesizes import A4
    with connection() as db:
        report = serialize(db.execute("SELECT * FROM reports WHERE id=?",(ident,)).fetchone())
    styles = getSampleStyleSheet()
    def para(s, style="BodyText"):
        return Paragraph(escape(str(s)), styles[style])
    story = [para("MARINEGUARD | EXERCISE REPORT", "Title"), para("SIMULATION ONLY - NOT AN OFFICIAL NOTIFICATION", "Heading2"), para(ident), para("Status: "+report["status"]), Spacer(1,12), para("Satellite evidence", "Heading2")]
    e = report["evidence"]
    for label,key in [("Monitoring region","monitoring_region"),("Nearest mapped country","nearest_country"),("Latitude","latitude"),("Longitude","longitude"),("Acquisition UTC","acquisition_time"),("Scene","scene_id"),("Pattern","pattern"),("Area (km2)","area_km2"),("Model score (0-1)","model_score"),("Wind speed (m/s)","wind_speed_ms"),("Nearest recorded vessel","nearest_vessel"),("AIS status","ais_status"),("Responsible vessel","responsible_vessel"),("Suggested authority","authority"),("Jurisdiction","jurisdiction"),("Verification","verification")]:
        story.append(para(f"{label}: {e.get(key) if e.get(key) is not None else 'Unavailable'}"))
    story.append(para("Simulated communications", "Heading2"))
    for item in report["events"]:
        story.extend([para(item["time"]+" | "+item["actor"]),para(item["message"]),Spacer(1,6)])
    story.append(para("No external authority was contacted. No vessel responsibility or actual pollution has been established."))
    out=BytesIO(); SimpleDocTemplate(out,pagesize=A4).build(story); out.seek(0)
    return StreamingResponse(out,media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="{ident}.pdf"'})
