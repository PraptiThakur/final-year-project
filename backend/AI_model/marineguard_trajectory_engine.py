import json
import math

from pathlib import Path
from datetime import datetime, timedelta

import requests
from shapely.geometry import shape
from pyproj import Geod

AI = Path(__file__).resolve().parent
MONITOR = AI / "outputs/global_monitoring"

SOURCE = MONITOR / "wind_intelligence"
OUTPUT = MONITOR / "trajectory_intelligence"

GEOD = Geod(ellps="WGS84")

MAX_CANDIDATES = 3
HOURS = 72
WINDAGE = [0.01, 0.03, 0.04]


def fetch(url, params):

    response = requests.get(
        url, params=params, timeout=45
    )

    response.raise_for_status()
    data = response.json()

    if data.get("utc_offset_seconds") != 0:
        raise ValueError("Expected UTC timestamps")

    return data


def get_environment(lat, lon, start):

    end = start + timedelta(hours=HOURS)

    common = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start.date().isoformat(),
        "end_date": end.date().isoformat(),
        "timezone": "GMT",
        "cell_selection": "sea"
    }

    ocean = fetch(
        "https://marine-api.open-meteo.com/v1/marine",
        {
            **common,
            "hourly": (
                "ocean_current_velocity,"
                "ocean_current_direction"
            )
        }
    )

    wind = fetch(
        "https://archive-api.open-meteo.com/v1/archive",
        {
            **common,
            "hourly": (
                "wind_speed_10m,"
                "wind_direction_10m"
            ),
            "models": "era5",
            "wind_speed_unit": "ms",
            "elevation": "nan"
        }
    )

    for name, data in [
        ("Ocean", ocean),
        ("Wind", wind)
    ]:

        _, _, distance = GEOD.inv(
            lon, lat,
            data["longitude"],
            data["latitude"]
        )

        if abs(distance) > 40000:
            raise ValueError(
                f"{name} grid too distant"
            )

    return ocean, wind


def speed_ms(value, unit):

    speed = float(value)

    factors = {
        "m/s": 1.0,
        "km/h": 1 / 3.6,
        "kn": 0.514444,
        "knots": 0.514444,
        "mph": 0.44704
    }

    if unit not in factors:
        raise ValueError(f"Unknown unit: {unit}")

    if not math.isfinite(speed) or speed < 0:
        raise ValueError("Invalid velocity")

    return speed * factors[unit]


def vector(speed, bearing):

    bearing = float(bearing)

    if not math.isfinite(bearing):
        raise ValueError("Invalid direction")

    angle = math.radians(bearing)

    return (
        speed * math.sin(angle),
        speed * math.cos(angle)
    )


def build_hourly_vectors(ocean, wind, start):

    oh = ocean["hourly"]
    wh = wind["hourly"]

    oi = {
        t: i for i, t in enumerate(oh["time"])
    }

    wi = {
        t: i for i, t in enumerate(wh["time"])
    }

    vectors = []

    for hour in range(HOURS):

        timestamp = (
            start + timedelta(hours=hour)
        ).strftime("%Y-%m-%dT%H:%M")

        a = oi[timestamp]
        b = wi[timestamp]

        current_speed = speed_ms(
            oh["ocean_current_velocity"][a],
            ocean["hourly_units"][
                "ocean_current_velocity"
            ]
        )

        wind_speed = speed_ms(
            wh["wind_speed_10m"][b],
            wind["hourly_units"]["wind_speed_10m"]
        )

        current = vector(
            current_speed,
            oh["ocean_current_direction"][a]
        )

        # Wind direction specifies where wind comes from.
        # Add 180 degrees to obtain movement direction.
        wind_vector = vector(
            wind_speed,
            float(wh["wind_direction_10m"][b]) + 180
        )

        vectors.append((current, wind_vector))

    return vectors


def simulate(lon, lat, vectors, windage):

    origin = (lon, lat)
    coordinates = [[lon, lat]]
    checkpoints = []

    for hour, (current, wind) in enumerate(
        vectors, start=1
    ):

        east = current[0] + windage * wind[0]
        north = current[1] + windage * wind[1]

        velocity = math.hypot(east, north)

        direction = math.degrees(
            math.atan2(east, north)
        ) % 360

        lon, lat, _ = GEOD.fwd(
            lon,
            lat,
            direction,
            velocity * 3600
        )

        coordinates.append([lon, lat])

        if hour in (24, 48, 72):

            _, _, distance = GEOD.inv(
                origin[0], origin[1], lon, lat
            )

            checkpoints.append({
                "hour": hour,
                "latitude": lat,
                "longitude": lon,
                "displacement_km": round(
                    abs(distance) / 1000, 3
                )
            })

    return coordinates, checkpoints


def process_scene(scene):

    data = json.loads(
        (scene / "wind_assessed_candidates.geojson")
        .read_text(encoding="utf-8")
    )

    report = json.loads(
        (scene / "wind_report.json")
        .read_text(encoding="utf-8")
    )

    acquired = datetime.fromisoformat(
        report["acquisition_time_utc"]
    )

    start = (
        acquired + timedelta(minutes=30)
    ).replace(minute=0, second=0, microsecond=0)

    candidates = [
        f for f in data["features"]
        if f["properties"].get("wind_assessment")
        == "favorable_wind_conditions"
        and f["properties"].get(
            "environmental_classification"
        ) == "no_mapped_land_nearby"
    ]

    candidates.sort(
        key=lambda f: (
            f["properties"].get(
                "mean_model_score", 0
            ),
            f["properties"].get(
                "estimated_area_km2", 0
            ) or 0
        ),
        reverse=True
    )

    features = []
    failures = []
    used_cells = set()
    attempted = 0

    for candidate in candidates:

        if attempted >= MAX_CANDIDATES:
            break

        point = shape(
            candidate["geometry"]
        ).representative_point()

        cell = (
            round(point.y * 4),
            round(point.x * 4)
        )

        if cell in used_cells:
            continue

        used_cells.add(cell)
        attempted += 1

        candidate_id = candidate[
            "properties"
        ]["detection_id"]

        print("\nCandidate:", candidate_id)

        try:

            ocean, wind = get_environment(
                point.y, point.x, start
            )

            vectors = build_hourly_vectors(
                ocean, wind, start
            )

            for coefficient in WINDAGE:

                coords, checkpoints = simulate(
                    point.x,
                    point.y,
                    vectors,
                    coefficient
                )

                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": coords
                    },
                    "properties": {
                        "detection_id": candidate_id,
                        "windage": coefficient,
                        "simulation_start_utc": (
                            start.isoformat()
                        ),
                        "checkpoints": checkpoints,
                        "status": "hypothetical",
                        "method": (
                            "fixed_location_hourly_forcing"
                        )
                    }
                })

                if coefficient == 0.03:

                    print("Baseline scenario:")

                    for item in checkpoints:
                        print(
                            f"{item['hour']}h:",
                            item["displacement_km"],
                            "km from origin"
                        )

        except Exception as error:

            failures.append({
                "detection_id": candidate_id,
                "error": str(error)
            })

            print("Simulation unavailable:", error)

    output = OUTPUT / scene.name
    output.mkdir(parents=True, exist_ok=True)

    geojson = {
        "type": "FeatureCollection",
        "features": features
    }

    (output / "spill_trajectories.geojson").write_text(
        json.dumps(geojson, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    summary = {
        "scene_id": scene.name,
        "eligible_candidates": len(candidates),
        "attempted_candidates": attempted,
        "successful_candidates": len({
            f["properties"]["detection_id"]
            for f in features
        }),
        "trajectory_scenarios": len(features),
        "failures": failures,
        "warnings": [
            "Unverified oil spill candidates",
            "Environmental vectors sampled at origin only",
            "No shoreline interaction or oil weathering",
            "Windage scenarios are not confidence intervals",
            "Not an operational emergency forecast"
        ]
    }

    (output / "trajectory_report.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8"
    )

    print("\n=== TRAJECTORY RESULTS ===")
    print(json.dumps(summary, indent=2))
    print("Results:", output)


def main():

    print("=" * 60)
    print("MARINEGUARD V6 TRAJECTORY INTELLIGENCE")
    print("=" * 60)

    scenes = sorted(
        path for path in SOURCE.iterdir()
        if path.is_dir()
        and (path / "wind_report.json").exists()
        and (
            path / "wind_assessed_candidates.geojson"
        ).exists()
    )

    if not scenes:
        raise SystemExit("Wind results missing")

    for scene in scenes:
        process_scene(scene)

    print("\n=== TRAJECTORY ENGINE FINISHED ===")


if __name__ == "__main__":
    main()
