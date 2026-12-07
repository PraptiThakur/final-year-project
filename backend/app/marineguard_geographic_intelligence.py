import csv
import json
import sqlite3

from pathlib import Path
from datetime import datetime, timedelta
from functools import lru_cache

import geopandas as gpd

from shapely.geometry import shape, Point, box
from shapely.ops import transform

from pyproj import CRS, Transformer, Geod

from fastapi import HTTPException

AI = Path(__file__).resolve().parents[1] / "AI_model"

ROOT = AI / "outputs/global_monitoring"

COUNTRIES = (
    AI / "data/environmental/countries/"
    "ne_10m_admin_0_countries.zip"
)

AIS = AI / "data/ais/historical_positions.csv"

GEOD = Geod(ellps="WGS84")


@lru_cache(maxsize=1)
def load_countries():
    return gpd.read_file(COUNTRIES).to_crs("EPSG:4326")


def nearest_country(lat, lon):

    countries = load_countries()

    search = box(
        lon - 20, lat - 20,
        lon + 20, lat + 20
    )

    indices = countries.sindex.query(
        search, predicate="intersects"
    )

    if len(indices) == 0:
        return {
            "nearest_country": None,
            "country_distance_km": None
        }

    local = CRS.from_proj4(
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} "
        "+datum=WGS84 +units=m +no_defs"
    )

    project = Transformer.from_crs(
        "EPSG:4326", local,
        always_xy=True
    ).transform

    point = transform(project, Point(lon, lat))

    nearest = None
    minimum = float("inf")

    for _, country in countries.iloc[indices].iterrows():

        geom = transform(project, country.geometry)

        distance = geom.distance(point)

        if distance < minimum:
            minimum = distance
            nearest = country.get(
                "ADMIN", country.get("NAME")
            )

    return {
        "nearest_country": nearest,
        "country_distance_km": round(minimum / 1000, 2)
    }


def parse_time(value):

    result = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if result.tzinfo is None:
        raise ValueError("Timezone required")

    return result


def vessel_intelligence(lat, lon, acquired):

    result = {
        "nearest_vessel": None,
        "vessel_mmsi": None,
        "vessel_distance_km": None,
        "vessel_timestamp": None,
        "responsible_vessel": "Not established",
        "ais_status": "Historical AIS unavailable"
    }

    if not AIS.exists() or not acquired:
        return result

    acquisition = parse_time(acquired)

    start = acquisition - timedelta(hours=6)
    end = acquisition + timedelta(minutes=30)

    minimum = float("inf")

    with AIS.open(
        encoding="utf-8-sig",
        newline=""
    ) as file:

        for row in csv.DictReader(file):

            try:

                timestamp = parse_time(row["timestamp"])

                if not start <= timestamp <= end:
                    continue

                vlat = float(row["latitude"])
                vlon = float(row["longitude"])

                if not -90 <= vlat <= 90:
                    continue

                if not -180 <= vlon <= 180:
                    continue

                _, _, distance = GEOD.inv(
                    lon, lat, vlon, vlat
                )

                distance /= 1000

                if distance > 10 or distance >= minimum:
                    continue

                minimum = distance

                result.update({
                    "nearest_vessel":
                        row.get("vessel_name") or "Unnamed vessel",
                    "vessel_mmsi": row.get("mmsi"),
                    "vessel_distance_km": round(distance, 2),
                    "vessel_timestamp": timestamp.isoformat(),
                    "ais_status": "Time-window proximity match"
                })

            except (ValueError, KeyError, TypeError):
                continue

    if result["nearest_vessel"] is None:
        result["ais_status"] = (
            "No matching historical AIS record"
        )

    return result


def investigate(scene_id, detection_id):

    path = (
        ROOT / "pattern_intelligence"
        / scene_id / "pattern_candidates.geojson"
    )

    if not path.exists():
        raise HTTPException(404, "Scene unavailable")

    data = json.loads(
        path.read_text(encoding="utf-8")
    )

    feature = next(
        (
            f for f in data["features"]
            if f.get("properties", {}).get(
                "detection_id"
            ) == detection_id
        ),
        None
    )

    if feature is None:
        raise HTTPException(404, "Candidate unavailable")

    point = shape(
        feature["geometry"]
    ).representative_point()

    lat, lon = point.y, point.x

    with sqlite3.connect(
        ROOT / "marineguard_monitor.db"
    ) as db:

        row = db.execute(
            """
            SELECT region, acquisition_time
            FROM satellite_scenes
            WHERE scene_id = ?
            """,
            (scene_id,)
        ).fetchone()

    region = row[0] if row else "Unknown"
    acquired = row[1] if row else None

    return {
        "monitoring_region": region,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "acquisition_time": acquired,
        **nearest_country(lat, lon),
        **vessel_intelligence(lat, lon, acquired)
    }
