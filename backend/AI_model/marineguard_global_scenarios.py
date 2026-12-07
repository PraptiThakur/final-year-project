import argparse
import json
import math
import random
import time

from pathlib import Path
from datetime import datetime, timezone

import geopandas as gpd

from pyproj import Geod
from shapely.geometry import Point, Polygon, LineString
from shapely.prepared import prep

AI = Path(__file__).resolve().parent

OUTPUT = AI / "outputs/global_monitoring/global_scenarios"
LAND_DIR = AI / "data/environmental/world_land"

GEOD = Geod(ellps="WGS84")

REGIONS = [
    ("Arabian Sea", 16.5, 65.5),
    ("Gulf of Mexico", 25.0, -90.0),
    ("North Sea", 56.0, 3.0),
    ("Mediterranean Sea", 34.5, 19.0),
    ("Persian Gulf", 26.2, 52.2),
    ("South China Sea", 13.0, 114.0),
    ("Indian Ocean", -18.0, 78.0),
    ("Pacific Ocean", 20.0, -155.0),
    ("Atlantic Ocean", 20.0, -40.0),
    ("Gulf of Guinea", 2.0, 4.0),
    ("Strait of Malacca", 4.5, 99.0),
    ("Southern Ocean", -55.0, 90.0)
]


def load_land():

    files = sorted(LAND_DIR.rglob("*.shp"))

    if not files:
        files = sorted(LAND_DIR.rglob("*.zip"))

    if not files:
        raise RuntimeError(
            "Natural Earth land dataset not found"
        )

    land = gpd.read_file(files[0]).to_crs("EPSG:4326")

    return prep(land.geometry.unary_union)


def move(lon, lat, heading, distance_km):

    x, y, _ = GEOD.fwd(
        lon, lat, heading, distance_km * 1000
    )

    return [x, y]


def find_ocean_point(lat, lon, rng, land):

    for _ in range(300):

        x, y = move(
            lon, lat,
            rng.uniform(0, 360),
            rng.uniform(5, 60)
        )

        if not land.intersects(
            Point(x, y).buffer(0.04)
        ):
            return x, y

    raise RuntimeError("Unable to locate offshore point")


def create_spill(region, lon, lat, index, rng, land):

    for _ in range(100):

        radius = rng.uniform(0.12, 1.8)
        angle = rng.uniform(0, 360)

        coordinates = []

        for i in range(40):

            theta = 2 * math.pi * i / 40

            distortion = (
                1
                + 0.20 * math.sin(theta * 3)
                + 0.12 * math.cos(theta * 5)
            )

            east = radius * 2 * math.cos(theta) * distortion
            north = radius * math.sin(theta) * distortion

            distance = math.hypot(east, north)

            heading = (
                math.degrees(math.atan2(east, north))
                + angle
            )

            coordinates.append(
                move(lon, lat, heading, distance)
            )

        coordinates.append(coordinates[0])

        polygon = Polygon(coordinates)

        if not polygon.is_valid:
            continue

        if land.intersects(polygon):
            continue

        area, _ = GEOD.geometry_area_perimeter(polygon)
        area = abs(area) / 1_000_000

        severity = (
            "high" if area >= 8
            else "moderate" if area >= 1
            else "low"
        )

        return {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [coordinates]
            },
            "properties": {
                "detection_id": f"SIM-SPILL-{index:03d}",
                "region": region,
                "estimated_area_km2": round(area, 4),
                "severity": severity,
                "latitude": lat,
                "longitude": lon,
                "source": "simulation",
                "status": "demonstration_scenario",
                "verification": "not_observed",
                "model_score": None
            }
        }

    raise RuntimeError("Unable to generate offshore polygon")


def create_vessel(region, lon, lat, index, rng, land):

    for _ in range(100):

        start = move(
            lon, lat,
            rng.uniform(0, 360),
            rng.uniform(2, 12)
        )

        heading = rng.uniform(0, 360)

        end = move(
            start[0], start[1],
            heading, rng.uniform(1, 4)
        )

        route = LineString([start, end])

        if land.intersects(route.buffer(0.01)):
            continue

        return {
            "id": f"SIM-VESSEL-{index:03d}",
            "name": f"MG Demo Vessel {index:03d}",
            "region": region,
            "start": start,
            "end": end,
            "speed_knots": round(rng.uniform(6, 18), 1),
            "phase": rng.random(),
            "vessel_type": rng.choice([
                "Cargo",
                "Tanker",
                "Fishing",
                "Container",
                "Support Vessel"
            ])
        }

    raise RuntimeError("Unable to generate offshore vessel route")


def generate():

    rng = random.Random(2026)
    land = load_land()

    spills = []
    vessels = []

    for region, lat, lon in REGIONS:

        print("Generating:", region, flush=True)

        centers = []

        for _ in range(2):

            x, y = find_ocean_point(lat, lon, rng, land)

            spill = create_spill(
                region, x, y,
                len(spills) + 1,
                rng, land
            )

            spills.append(spill)
            centers.append((x, y))

        for i in range(8):

            x, y = centers[i % 2]

            vessels.append(
                create_vessel(
                    region, x, y,
                    len(vessels) + 1,
                    rng, land
                )
            )

    return spills, vessels


def vessel_snapshot(vessels, elapsed):

    features = []

    for vessel in vessels:

        start = vessel["start"]
        end = vessel["end"]

        heading, reverse_heading, distance = GEOD.inv(
            start[0], start[1],
            end[0], end[1]
        )

        speed_ms = vessel["speed_knots"] * 0.514444

        phase = (
            vessel["phase"]
            + elapsed * speed_ms / (2 * distance)
        ) % 1

        forward = phase < 0.5

        fraction = (
            phase * 2
            if forward
            else (1 - phase) * 2
        )

        lon, lat, _ = GEOD.fwd(
            start[0], start[1],
            heading, distance * fraction
        )

        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [lon, lat]
            },
            "properties": {
                "vessel_id": vessel["id"],
                "vessel_name": vessel["name"],
                "region": vessel["region"],
                "vessel_type": vessel["vessel_type"],
                "speed_knots": vessel["speed_knots"],
                "heading": round(
                    (heading if forward else reverse_heading) % 360,
                    1
                ),
                "source": "simulation",
                "mmsi": None,
                "pollution_attribution": "not_established"
            }
        })

    return features


def save_json(name, data):

    OUTPUT.mkdir(parents=True, exist_ok=True)

    target = OUTPUT / name
    temporary = target.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(data, indent=2, allow_nan=False),
        encoding="utf-8"
    )

    temporary.replace(target)


def collection(features):

    return {
        "type": "FeatureCollection",
        "features": features,
        "metadata": {
            "source": "simulation",
            "updated_at": datetime.now(
                timezone.utc
            ).isoformat()
        }
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--watch", action="store_true"
    )

    parser.add_argument(
        "--interval", type=int, default=5
    )

    args = parser.parse_args()

    if args.interval < 2:
        parser.error("Minimum interval is 2 seconds")

    print("=" * 60)
    print("MARINEGUARD GLOBAL SCENARIO ENGINE")
    print("=" * 60)

    spills, vessels = generate()

    save_json(
        "global_spills.geojson",
        collection(spills)
    )

    started = time.monotonic()

    while True:

        features = vessel_snapshot(
            vessels,
            time.monotonic() - started
        )

        save_json(
            "global_vessels.geojson",
            collection(features)
        )

        save_json("summary.json", {
            "source": "simulation",
            "regions": len(REGIONS),
            "scenario_spills": len(spills),
            "simulated_vessels": len(features),
            "high_priority": sum(
                s["properties"]["severity"] == "high"
                for s in spills
            ),
            "updated_at": datetime.now(
                timezone.utc
            ).isoformat()
        })

        print(
            f"Regions: {len(REGIONS)} | "
            f"Spills: {len(spills)} | "
            f"Vessels: {len(features)}",
            flush=True
        )

        if not args.watch:
            break

        time.sleep(args.interval)


if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        print("\nGlobal scenario engine stopped.")
