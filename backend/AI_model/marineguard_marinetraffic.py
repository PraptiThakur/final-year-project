import csv
import json
import re
import getpass

from pathlib import Path
from datetime import datetime, timezone

import requests

AI = Path(__file__).resolve().parent
MONITOR = AI / "outputs/global_monitoring"

SOURCE = MONITOR / "vessel_intelligence"
OUTPUT = AI / "data/ais"

OUTPUT.mkdir(parents=True, exist_ok=True)

BASE_URL = "https://services.marinetraffic.com/api"


def parse_time(value):

    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(timezone.utc)


def main():

    print("=" * 60)
    print("MARINEGUARD MARINETRAFFIC CONNECTOR")
    print("=" * 60)

    files = sorted(
        SOURCE.glob("*/ais_data_request.json")
    )

    if not files:
        raise SystemExit(
            "Run marineguard_vessel_engine.py first"
        )

    query = json.loads(
        files[0].read_text(encoding="utf-8")
    )

    bounds = query["bounding_box"]

    start = parse_time(query["start_time"])
    end = parse_time(query["end_time"])

    span = (
        bounds["north"] - bounds["south"]
        + bounds["east"] - bounds["west"]
    )

    if not 0 < span <= 2:
        raise SystemExit(
            "Area exceeds API limits. Subdivision required."
        )

    if not 0 < (end - start).total_seconds() <= 86400:
        raise SystemExit("Invalid historical time window")

    print("Scene:", query["scene_id"])
    print("Start:", start)
    print("End:", end)
    print("Bounding box:", bounds)

    print("\nThis request may consume paid API credits.")

    approval = input(
        "Authorize one API request? [yes/no]: "
    ).strip().lower()

    if approval != "yes":
        raise SystemExit("Request cancelled")

    api_key = getpass.getpass(
        "Enter MarineTraffic API key: "
    ).strip()

    if not re.fullmatch(
        r"[a-fA-F0-9]{40}", api_key
    ):
        raise SystemExit("Invalid API key format")

    params = {
        "v": 3,
        "fromdate": start.isoformat(),
        "todate": end.isoformat(),
        "MINLAT": bounds["south"],
        "MAXLAT": bounds["north"],
        "MINLON": bounds["west"],
        "MAXLON": bounds["east"],
        "msgtype": "simple",
        "protocol": "jsono"
    }

    print("\nRequesting historical vessel positions...")

    try:

        response = requests.get(
            f"{BASE_URL}/exportvesseltrack/{api_key}",
            params=params,
            timeout=90,
            allow_redirects=False
        )

    except requests.RequestException:
        raise SystemExit(
            "Network request failed. API key not logged."
        )

    print("HTTP status:", response.status_code)

    if response.status_code != 200:
        raise SystemExit(
            "Request unsuccessful. Check API permissions, "
            "credits and service requirements."
        )

    try:
        data = response.json()
    except ValueError:
        raise SystemExit("API did not return valid JSON")

    if not isinstance(data, list):
        raise SystemExit(
            "Unexpected response or provider error"
        )

    rows = []

    for record in data:

        try:

            mmsi = str(record["MMSI"])

            lat = float(record["LAT"])
            lon = float(record["LON"])

            timestamp = parse_time(
                record["TIMESTAMP"]
            )

            if not (
                re.fullmatch(r"\d{9}", mmsi)
                and bounds["south"] <= lat <= bounds["north"]
                and bounds["west"] <= lon <= bounds["east"]
                and start <= timestamp <= end
            ):
                continue

            rows.append({
                "mmsi": mmsi,
                "timestamp": timestamp.isoformat(),
                "latitude": lat,
                "longitude": lon,
                "vessel_name": record.get("SHIPNAME", ""),
                "source": "MarineTraffic",
                "imo": record.get("IMO", ""),
                "speed_knots": (
                    float(record["SPEED"]) / 10
                    if record.get("SPEED") not in ("", None)
                    else ""
                ),
                "course": record.get("COURSE", ""),
                "heading": record.get("HEADING", "")
            })

        except (KeyError, ValueError, TypeError):
            continue

    if not rows:
        raise SystemExit(
            "No usable historical positions returned"
        )

    path = OUTPUT / "marinetraffic_positions.csv"

    with path.open(
        "w", newline="", encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=list(rows[0].keys())
        )

        writer.writeheader()
        writer.writerows(rows)

    print("\n=== AIS DOWNLOAD COMPLETE ===")
    print("Historical positions:", len(rows))
    print("Unique vessels:", len({
        row["mmsi"] for row in rows
    }))
    print("Saved to:", path)


if __name__ == "__main__":
    main()
