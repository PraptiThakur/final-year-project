import asyncio
import csv
import json
import math
from pathlib import Path
from datetime import datetime, timezone

import websockets

AI = Path(__file__).resolve().parent
OUTPUT = AI / "data/ais"
OUTPUT.mkdir(parents=True, exist_ok=True)

URL = "wss://ais.openwaters.io/v1/stream"

BBOX = [[23, 64, 26, 67]]

SUBSCRIPTION = {
    "type": "subscribe",
    "bbox": BBOX,
    "snapshot": True
}

POSITION_TYPES = {
    "PositionReport",
    "StandardClassBPositionReport",
    "ExtendedClassBPositionReport",
    "LongRangeAisBroadcastMessage"
}

FILE = OUTPUT / "live_positions.csv"

FIELDS = [
    "mmsi",
    "timestamp",
    "latitude",
    "longitude",
    "vessel_name",
    "source"
]

async def main():

    print("=" * 60)
    print("MARINEGUARD LIVE AIS INTELLIGENCE")
    print("=" * 60)

    print("Provider: Open Waters AIS")
    print("Monitoring region: Arabian Sea")
    print("Bounding box:", BBOX)
    print("API key required: No")

    vessels = set()
    records = 0

    new_file = not FILE.exists() or FILE.stat().st_size == 0

    with FILE.open(
        "a", newline="", encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file, fieldnames=FIELDS
        )

        if new_file:
            writer.writeheader()

        async with websockets.connect(
            URL,
            open_timeout=20,
            ping_interval=20,
            user_agent_header=(
                "MarineGuard/1.0 (academic research)"
            )
        ) as ws:

            await ws.send(
                json.dumps(SUBSCRIPTION)
            )

            print("\nConnected to Open Waters AIS")
            print("Listening for vessel positions...\n")

            deadline = asyncio.get_running_loop().time() + 60

            while True:

                remaining = (
                    deadline -
                    asyncio.get_running_loop().time()
                )

                if remaining <= 0:
                    break

                try:
                    frame = await asyncio.wait_for(
                        ws.recv(),
                        timeout=remaining
                    )
                except asyncio.TimeoutError:
                    break

                event = json.loads(frame)

                if event.get("type") != "event":

                    print(
                        "Server:", event.get("type"),
                        event.get("limits", ""),
                        event.get("error", "")
                    )

                    if event.get("type") == "error":
                        raise RuntimeError("Subscription rejected")

                    continue

                if event.get("msg_type") not in POSITION_TYPES:
                    continue

                try:

                    mmsi = str(event["mmsi"])
                    lat = float(event["lat"])
                    lon = float(event["lon"])

                    timestamp = datetime.fromisoformat(
                        event["time"].replace("Z", "+00:00")
                    )

                    if timestamp.tzinfo is None:
                        continue

                    if not (
                        len(mmsi) == 9
                        and mmsi.isdigit()
                        and math.isfinite(lat)
                        and math.isfinite(lon)
                        and 23 <= lat <= 26
                        and 64 <= lon <= 67
                    ):
                        continue

                except (KeyError, ValueError, TypeError):
                    continue

                writer.writerow({
                    "mmsi": mmsi,
                    "timestamp": timestamp.astimezone(
                        timezone.utc
                    ).isoformat(),
                    "latitude": lat,
                    "longitude": lon,
                    "vessel_name": "",
                    "source": (
                        "Open Waters AIS:"
                        + str(event.get("source", "unknown"))
                    )
                })

                file.flush()

                records += 1
                vessels.add(mmsi)

                print(
                    "VESSEL:", mmsi,
                    "| LAT:", round(lat, 5),
                    "| LON:", round(lon, 5),
                    "| SOURCE:", event.get("source")
                )

    print("\n=== LIVE AIS TEST COMPLETE ===")
    print("Position records:", records)
    print("Unique vessels:", len(vessels))
    print("Saved:", FILE)

    if records == 0:
        print("No vessel positions received in this test.")
        print("Regional coverage may be limited.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nAIS monitoring stopped.")
