import csv
import json
import math

from pathlib import Path
from datetime import datetime, timedelta

import numpy as np
from pyproj import Geod
from shapely.geometry import shape

AI = Path(__file__).resolve().parent
MONITOR = AI / "outputs/global_monitoring"

SOURCE = MONITOR / "wind_intelligence"
OUTPUT = MONITOR / "vessel_intelligence"

AIS_FOLDER = AI / "data/ais"
AIS_FOLDER.mkdir(parents=True, exist_ok=True)

AIS_FILE = AIS_FOLDER / "historical_positions.csv"

GEOD = Geod(ellps="WGS84")

MAX_DISTANCE_KM = 10
LOOKBACK_HOURS = 6
LOOKAHEAD_MINUTES = 30
MAX_VESSELS = 5


def write_json(path, data):

    temp = path.with_suffix(".tmp")

    temp.write_text(
        json.dumps(data, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    temp.replace(path)


def parse_time(value):

    timestamp = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if timestamp.tzinfo is None:
        raise ValueError("AIS timestamp requires timezone")

    return timestamp


def load_ais():

    if not AIS_FILE.exists():
        print("Historical AIS dataset not available")
        return []

    records = []
    invalid = 0

    with AIS_FILE.open(
        encoding="utf-8-sig", newline=""
    ) as file:

        reader = csv.DictReader(file)

        required = {
            "mmsi", "timestamp",
            "latitude", "longitude"
        }

        if not required.issubset(
            reader.fieldnames or []
        ):
            raise ValueError("Unexpected AIS CSV schema")

        for row in reader:

            try:

                lat = float(row["latitude"])
                lon = float(row["longitude"])
                mmsi = row["mmsi"].strip()

                if not (
                    -90 <= lat <= 90
                    and -180 <= lon <= 180
                    and mmsi.isdigit()
                    and len(mmsi) == 9
                ):
                    raise ValueError("Invalid AIS record")

                records.append({
                    "mmsi": mmsi,
                    "timestamp": parse_time(
                        row["timestamp"]
                    ),
                    "latitude": lat,
                    "longitude": lon,
                    "vessel_name": row.get(
                        "vessel_name", ""
                    ),
                    "source": row.get(
                        "source", "unspecified"
                    )
                })

            except (ValueError, TypeError, KeyError):
                invalid += 1

    print("Valid AIS records:", len(records))
    print("Invalid AIS records:", invalid)

    return records


def process_scene(scene, records):

    report = json.loads(
        (scene / "wind_report.json")
        .read_text(encoding="utf-8")
    )

    data = json.loads(
        (scene / "wind_assessed_candidates.geojson")
        .read_text(encoding="utf-8")
    )

    acquired = parse_time(
        report["acquisition_time_utc"]
    )

    start = acquired - timedelta(
        hours=LOOKBACK_HOURS
    )

    end = acquired + timedelta(
        minutes=LOOKAHEAD_MINUTES
    )

    candidates = [
        f for f in data["features"]
        if f["properties"].get(
            "environmental_classification"
        ) == "no_mapped_land_nearby"
    ]

    output = OUTPUT / scene.name
    output.mkdir(parents=True, exist_ok=True)

    geometries = [
        shape(f["geometry"])
        for f in candidates
    ]

    geometries = [
        g for g in geometries
        if not g.is_empty
    ]

    if not geometries:
        print("No eligible offshore candidates")
        return

    west = min(g.bounds[0] for g in geometries)
    south = min(g.bounds[1] for g in geometries)
    east = max(g.bounds[2] for g in geometries)
    north = max(g.bounds[3] for g in geometries)

    # Conservative search margin for this Arabian Sea scene.
    west -= 0.2
    east += 0.2
    south -= 0.2
    north += 0.2

    query = {
        "scene_id": scene.name,
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "bounding_box": {
            "west": west,
            "south": south,
            "east": east,
            "north": north
        }
    }

    write_json(output / "ais_data_request.json", query)

    relevant = [
        r for r in records
        if start <= r["timestamp"] <= end
        and west <= r["longitude"] <= east
        and south <= r["latitude"] <= north
    ]

    lats = np.array([
        r["latitude"] for r in relevant
    ], dtype=float)

    lons = np.array([
        r["longitude"] for r in relevant
    ], dtype=float)

    results = []
    matched_candidates = 0
    unique_vessels = set()

    for feature in candidates:

        properties = dict(feature["properties"])
        geometry = shape(feature["geometry"])

        matches = {}

        if geometry.is_empty:

            status = "invalid_geometry"

        elif not relevant:

            status = "ais_data_unavailable"

        else:

            point = geometry.representative_point()

            _, _, distances = GEOD.inv(
                np.full(len(lons), point.x),
                np.full(len(lats), point.y),
                lons,
                lats
            )

            nearby = np.where(
                np.abs(distances) <=
                MAX_DISTANCE_KM * 1000
            )[0]

            for index in nearby:

                record = relevant[index]

                distance = float(
                    abs(distances[index]) / 1000
                )

                mmsi = record["mmsi"]

                evidence = {
                    "mmsi": mmsi,
                    "vessel_name": record["vessel_name"],
                    "distance_km": round(distance, 3),
                    "latitude": record["latitude"],
                    "longitude": record["longitude"],
                    "timestamp": (
                        record["timestamp"].isoformat()
                    ),
                    "minutes_from_acquisition": round(
                        (
                            record["timestamp"] - acquired
                        ).total_seconds() / 60, 2
                    ),
                    "source": record["source"],
                    "association": "proximity_only"
                }

                if (
                    mmsi not in matches
                    or distance <
                    matches[mmsi]["distance_km"]
                ):
                    matches[mmsi] = evidence

            status = (
                "nearby_vessels_found"
                if matches
                else "no_matches_in_available_records"
            )

        vessels = sorted(
            matches.values(),
            key=lambda x: x["distance_km"]
        )[:MAX_VESSELS]

        if vessels:
            matched_candidates += 1
            unique_vessels.update(matches.keys())

        properties.update({
            "ais_assessment": status,
            "nearby_vessel_count": len(matches),
            "nearby_vessels": vessels,
            "pollution_attribution": "not_established"
        })

        results.append({
            "type": "Feature",
            "geometry": feature["geometry"],
            "properties": properties
        })

    write_json(
        output / "vessel_assessed_candidates.geojson",
        {
            "type": "FeatureCollection",
            "features": results
        }
    )

    summary = {
        "scene_id": scene.name,
        "assessed_candidates": len(results),
        "relevant_ais_records": len(relevant),
        "matched_candidates": matched_candidates,
        "unique_nearby_vessels": len(unique_vessels),
        "ais_data_available": bool(relevant),
        "search_radius_km": MAX_DISTANCE_KM,
        "lookback_hours": LOOKBACK_HOURS,
        "warnings": [
            "Vessel proximity does not establish pollution",
            "Distance measured from candidate representative point",
            "AIS coverage may be incomplete",
            "No matches does not establish absence of vessels"
        ]
    }

    write_json(
        output / "vessel_intelligence_report.json",
        summary
    )

    print("\n=== VESSEL INTELLIGENCE RESULTS ===")
    print(json.dumps(summary, indent=2))
    print("Results:", output)


def main():

    print("=" * 60)
    print("MARINEGUARD V7 AIS VESSEL INTELLIGENCE")
    print("=" * 60)

    records = load_ais()

    scenes = sorted(
        folder for folder in SOURCE.iterdir()
        if folder.is_dir()
        and (folder / "wind_report.json").exists()
        and (
            folder / "wind_assessed_candidates.geojson"
        ).exists()
    )

    if not scenes:
        raise SystemExit("Wind intelligence results missing")

    for scene in scenes:
        process_scene(scene, records)

    print("\n=== VESSEL INTELLIGENCE COMPLETE ===")


if __name__ == "__main__":
    main()
