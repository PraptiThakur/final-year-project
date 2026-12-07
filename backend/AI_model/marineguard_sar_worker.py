import getpass

import json

import os

import sqlite3

import uuid

import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone

from pathlib import Path

from urllib.error import HTTPError

from urllib.parse import urlencode

from urllib.request import (

    Request, urlopen, build_opener, HTTPRedirectHandler

)



ROOT = Path(__file__).resolve().parent

DB_PATH = ROOT / "outputs/global_monitoring/marineguard_monitor.db"

OUT = ROOT / "outputs/global_monitoring/sar_metadata"



TOKEN_URL = (

    "https://identity.dataspace.copernicus.eu/"

    "auth/realms/CDSE/protocol/openid-connect/token"

)



ASSETS = (

    "schema-calibration-vv",

    "schema-noise-vv",

    "schema-product-vv",

)



MAX_XML_BYTES = 20_000_000



def utcnow():

    return datetime.now(timezone.utc)



def stamp():

    return utcnow().isoformat()



class NoRedirect(HTTPRedirectHandler):

    def redirect_request(

        self, req, fp, code, msg, headers, newurl

    ):

        return None



opener = build_opener(NoRedirect)






def authenticate():
    from marineguard_cdse_session import authenticate as session_auth
    print("Using secure Copernicus OAuth session")
    return session_auth()




def connect():

    if not DB_PATH.exists():

        raise SystemExit("MarineGuard database not found")



    db = sqlite3.connect(

        DB_PATH,

        timeout=30,

        isolation_level=None,

    )

    db.row_factory = sqlite3.Row

    db.execute("PRAGMA busy_timeout=30000")

    db.execute("PRAGMA journal_mode=WAL")



    cols = {

        row["name"]

        for row in db.execute(

            "PRAGMA table_info(processing_jobs)"

        )

    }



    if "metadata_attempts" not in cols:

        db.execute("""

            ALTER TABLE processing_jobs

            ADD COLUMN metadata_attempts INTEGER

            NOT NULL DEFAULT 0

        """)



    return db



def claim(db):

    worker_id = f"metadata-{os.getpid()}-{uuid.uuid4().hex[:8]}"



    db.execute("BEGIN IMMEDIATE")



    try:

        row = db.execute("""

            SELECT

                j.scene_id,

                s.metadata_json

            FROM processing_jobs j

            JOIN satellite_scenes s

              ON s.scene_id = j.scene_id

            WHERE (

                j.state = 'ready_for_sar'

                OR (

                    j.state = 'sar_metadata_running'

                    AND j.lease_until < ?

                )

            )

            AND j.metadata_attempts < 3

            ORDER BY s.acquisition_time DESC

            LIMIT 1

        """, (stamp(),)).fetchone()



        if row is None:

            db.commit()

            return None



        expiry = (

            utcnow() + timedelta(minutes=15)

        ).isoformat()



        db.execute("""

            UPDATE processing_jobs

            SET state = 'sar_metadata_running',

                metadata_attempts = metadata_attempts + 1,

                worker_id = ?,

                lease_until = ?,

                updated_at = ?

            WHERE scene_id = ?

        """, (

            worker_id, expiry, stamp(), row["scene_id"]

        ))



        db.commit()

        return dict(row), worker_id



    except Exception:

        db.rollback()

        raise



def finish(db, scene_id, worker_id, state, error=None):

    db.execute("BEGIN IMMEDIATE")



    try:

        result = db.execute("""

            UPDATE processing_jobs

            SET state = ?,

                worker_id = NULL,

                lease_until = NULL,

                last_error = ?,

                updated_at = ?

            WHERE scene_id = ?

              AND worker_id = ?

              AND state = 'sar_metadata_running'

        """, (

            state, error, stamp(), scene_id, worker_id

        ))



        if result.rowcount != 1:

            raise RuntimeError(

                "Job ownership changed before completion"

            )



        db.commit()



    except Exception:

        db.rollback()

        raise



def get_asset_url(scene, name):

    asset = scene["assets"][name]



    alternative = asset.get("alternate", {}).get("https")



    if isinstance(alternative, dict):

        url = alternative.get("href")

    else:

        url = alternative



    if not url or not url.startswith(

        "https://download.dataspace.copernicus.eu/"

    ):

        raise ValueError(

            f"Unsupported or missing HTTPS URL: {name}"

        )



    return url



def download_xml(token, url, target):

    # Reuse a previously validated local XML.

    if target.exists():

        try:

            ET.parse(target)

            print("Cached:", target.name)

            return target

        except ET.ParseError:

            target.unlink()



    req = Request(

        url,

        headers={

            "Authorization": "Bearer " + token,

            "User-Agent": "MarineGuard/1.0",

        },

        method="GET",

    )



    temporary = target.with_suffix(".xml.part")



    try:

        with opener.open(req, timeout=90) as response:

            if response.status != 200:

                raise RuntimeError(

                    f"Unexpected HTTP {response.status}"

                )



            with temporary.open("wb") as f:

                total = 0



                while True:

                    chunk = response.read(1024 * 1024)



                    if not chunk:

                        break



                    total += len(chunk)



                    if total > MAX_XML_BYTES:

                        raise RuntimeError(

                            "XML exceeded download limit"

                        )



                    f.write(chunk)



        ET.parse(temporary)

        temporary.replace(target)



    finally:

        if temporary.exists():

            temporary.unlink()



    print("Downloaded:", target.name, target.stat().st_size)

    return target



def count_elements(path, tag):

    root = ET.parse(path).getroot()

    return sum(

        1 for element in root.iter()

        if element.tag.rsplit("}", 1)[-1] == tag

    )



def process(job, token):

    scene = json.loads(job["metadata_json"])

    scene_id = job["scene_id"]



    directory = OUT / scene_id

    directory.mkdir(parents=True, exist_ok=True)



    print("\n=== PROCESSING SAR METADATA ===")

    print("Scene:", scene_id)



    files = {}



    for asset_name in ASSETS:

        url = get_asset_url(scene, asset_name)



        filename = asset_name + ".xml"

        destination = directory / filename



        files[asset_name] = download_xml(

            token, url, destination

        )



    calibration_vectors = count_elements(

        files["schema-calibration-vv"],

        "calibrationVector",

    )



    geolocation_points = count_elements(

        files["schema-product-vv"],

        "geolocationGridPoint",

    )



    if calibration_vectors < 2:

        raise RuntimeError(

            "Insufficient calibration vectors"

        )



    if geolocation_points < 4:

        raise RuntimeError(

            "Insufficient geographic control points"

        )



    report = {

        "scene_id": scene_id,

        "metadata_ready": True,

        "calibration_vectors": calibration_vectors,

        "geolocation_points": geolocation_points,

        "noise_xml_available": True,

        "noise_correction_applied": False,

        "radiometric_calibration_applied": False,

        "geocoding_applied": False,

        "segformer_inference_complete": False,

        "files": {

            name: str(path)

            for name, path in files.items()

        },

        "processed_at": stamp(),

    }



    report_path = directory / "metadata_report.json"

    temporary = directory / "metadata_report.json.tmp"



    temporary.write_text(

        json.dumps(report, indent=2),

        encoding="utf-8",

    )

    temporary.replace(report_path)



    print("\n=== SAR METADATA VALIDATED ===")

    print("Calibration vectors:", calibration_vectors)

    print("Geolocation points:", geolocation_points)

    print("Noise XML: available")

    print("Report:", report_path)



def main():

    OUT.mkdir(parents=True, exist_ok=True)



    # Authenticate before claiming the job.

    token = authenticate()

    db = connect()



    try:

        claimed = claim(db)



        if claimed is None:

            print("No eligible SAR metadata jobs")

            return



        job, worker_id = claimed



        try:

            process(job, token)



            finish(

                db, job["scene_id"], worker_id,

                "sar_metadata_ready",

            )



            print("\nJOB STATUS: sar_metadata_ready")



        except Exception as exc:

            attempts = db.execute("""

                SELECT metadata_attempts

                FROM processing_jobs

                WHERE scene_id = ?

            """, (job["scene_id"],)).fetchone()[0]



            next_state = (

                "sar_metadata_failed"

                if attempts >= 3

                else "ready_for_sar"

            )



            finish(

                db, job["scene_id"], worker_id,

                next_state, str(exc)[:1000],

            )



            print("\nJOB FAILED:", str(exc))

            print("Next state:", next_state)

            raise SystemExit(1)



    finally:

        db.close()



if __name__ == "__main__":
    main()
