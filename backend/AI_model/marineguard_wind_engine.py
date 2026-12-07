import json
import re
import math
import time

from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests

from shapely.geometry import shape
from pyproj import Geod

AI = Path(__file__).resolve().parent

MONITOR = AI / "outputs/global_monitoring"
SOURCE = MONITOR / "environmental_intelligence"
OUTPUT = MONITOR / "wind_intelligence"
CACHE = OUTPUT / "weather_cache"

CACHE.mkdir(parents=True, exist_ok=True)

API = "https://archive-api.open-meteo.com/v1/archive"

GEOD = Geod(ellps="WGS84")
SESSION = requests.Session()

MAX_REQUESTS = 50
requests_used = 0
rate_limited = False
memory_cache = {}


def write_json(path, data):

    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(data, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    temporary.replace(path)


def acquisition_time(scene_id):

    match = re.search(
        r"(\d{8}T\d{6})_(\d{8}T\d{6})",
        scene_id
    )

    if not match:
        raise ValueError("Satellite acquisition time missing")

    start = datetime.strptime(
        match.group(1), "%Y%m%dT%H%M%S"
    ).replace(tzinfo=timezone.utc)

    end = datetime.strptime(
        match.group(2), "%Y%m%dT%H%M%S"
    ).replace(tzinfo=timezone.utc)

    if end < start:
        raise ValueError("Invalid acquisition interval")

    return start + (end - start) / 2


def get_weather(lat, lon, acquired):

    global requests_used, rate_limited

    # Share weather queries across nearby candidates.
    grid_lat = round(lat * 4) / 4
    grid_lon = round(lon * 4) / 4

    hour = (
        acquired + timedelta(minutes=30)
    ).replace(minute=0, second=0, microsecond=0)

    key = (
        f"{grid_lat:.2f}_{grid_lon:.2f}_"
        f"{hour.strftime('%Y%m%dT%H')}"
    )

    path = CACHE / f"{key}.json"

    if key in memory_cache:
        return memory_cache[key]

    if path.exists():
        result = json.loads(
            path.read_text(encoding="utf-8")
        )
        memory_cache[key] = result
        return result

    if rate_limited or requests_used >= MAX_REQUESTS:
        return None

    date = hour.date().isoformat()

    params = {
        "latitude": grid_lat,
        "longitude": grid_lon,
        "start_date": date,
        "end_date": date,
        "hourly": "wind_speed_10m,wind_direction_10m",
        "models": "era5",
        "wind_speed_unit": "ms",
        "timezone": "GMT",
        "cell_selection": "sea",
        "elevation": "nan"
    }

    try:

        requests_used += 1

        response = SESSION.get(
            API,
            params=params,
            timeout=30
        )

        if response.status_code == 429:
            rate_limited = True

        response.raise_for_status()

        data = response.json()

        if data.get("utc_offset_seconds") != 0:
            raise ValueError("Unexpected timezone")

        if data["hourly_units"]["wind_speed_10m"] != "m/s":
            raise ValueError("Unexpected wind units")

        hourly = data["hourly"]

        timestamp = hour.strftime("%Y-%m-%dT%H:%M")

        index = hourly["time"].index(timestamp)

        speed = float(hourly["wind_speed_10m"][index])
        direction = float(
            hourly["wind_direction_10m"][index]
        )

        if not (
            math.isfinite(speed)
            and math.isfinite(direction)
            and speed >= 0
            and 0 <= direction <= 360
        ):
            raise ValueError("Invalid wind measurements")

        result = {
            "wind_speed_ms": speed,
            "wind_direction_from_deg": direction,
            "weather_time_utc": hour.isoformat(),
            "weather_grid_latitude": float(data["latitude"]),
            "weather_grid_longitude": float(data["longitude"]),
            "weather_source": "ERA5 via Open-Meteo"
        }

        write_json(path, result)
        memory_cache[key] = result

        print("Weather grid:", key, "| Wind:", speed, "m/s")

        time.sleep(0.3)

        return result

    except Exception as error:

        print("Weather unavailable:", key, str(error))

        memory_cache[key] = None

        return None


def assess(speed):

    if speed < 3:
        return "low_wind_lookalike_risk"

    if speed > 10:
        return "high_wind_visibility_risk"

    return "favorable_wind_conditions"


def process_scene(scene):

    acquired = acquisition_time(scene.name)

    source = scene / "environmental_candidates.geojson"

    data = json.loads(
        source.read_text(encoding="utf-8")
    )

    results = []
    counts = Counter()

    print("\nScene:", scene.name)
    print("Acquisition UTC:", acquired.isoformat())

    for feature in data["features"]:

        properties = dict(feature["properties"])

        classification = properties.get(
            "environmental_classification"
        )

        properties["wind_analysis_completed"] = False

        if classification in (
            "mapped_land_overlap",
            "invalid_geometry"
        ):

            status = "not_applicable"

        else:

            geometry = shape(feature["geometry"])

            if geometry.is_empty:

                status = "weather_unavailable"

            else:

                point = geometry.representative_point()

                weather = get_weather(
                    point.y, point.x, acquired
                )

                if weather is None:

                    status = "weather_unavailable"

                else:

                    _, _, distance = GEOD.inv(
                        point.x,
                        point.y,
                        weather["weather_grid_longitude"],
                        weather["weather_grid_latitude"]
                    )

                    distance_km = abs(distance) / 1000

                    if distance_km > 40:

                        status = "weather_grid_too_distant"

                    else:

                        properties.update(weather)

                        properties["weather_grid_distance_km"] = (
                            round(distance_km, 3)
                        )

                        properties["wind_analysis_completed"] = True

                        status = assess(
                            weather["wind_speed_ms"]
                        )

        properties["wind_assessment"] = status
        properties["verification"] = "unverified_candidate"

        counts[status] += 1

        results.append({
            "type": "Feature",
            "geometry": feature["geometry"],
            "properties": properties
        })

    output = OUTPUT / scene.name
    output.mkdir(parents=True, exist_ok=True)

    write_json(
        output / "wind_assessed_candidates.geojson",
        {
            "type": "FeatureCollection",
            "features": results
        }
    )

    report = {
        "scene_id": scene.name,
        "acquisition_time_utc": acquired.isoformat(),
        "total_candidates": len(results),
        "wind_assessment_counts": dict(counts),
        "weather_source": "ERA5 via Open-Meteo",
        "confirmed_oil_spills": 0,
        "warnings": [
            "Wind estimates use a coarse regional grid",
            "Wind conditions do not establish oil presence",
            "No candidates removed by wind assessment",
            "Ocean-current analysis not yet implemented"
        ]
    }

    write_json(
        output / "wind_report.json",
        report
    )

    print("\n=== WIND INTELLIGENCE RESULTS ===")

    print("Total candidates:", len(results))

    for status, count in counts.items():
        print(status, ":", count)

    print("Results:", output)


def main():

    print("=" * 60)
    print("MARINEGUARD V5 WIND INTELLIGENCE")
    print("=" * 60)

    if not SOURCE.exists():
        raise SystemExit("Run environmental engine first")

    scenes = sorted(
        path for path in SOURCE.iterdir()
        if path.is_dir()
        and (path / "environmental_candidates.geojson").exists()
    )

    if not scenes:
        raise SystemExit("Environmental results missing")

    for scene in scenes:
        process_scene(scene)

    print("\nWeather API requests:", requests_used)
    print("Rate limited:", rate_limited)
    print("=== WIND INTELLIGENCE COMPLETE ===")


if __name__ == "__main__":
    main()
