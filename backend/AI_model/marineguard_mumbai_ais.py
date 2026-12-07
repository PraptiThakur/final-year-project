import json
import requests

from pathlib import Path
from datetime import datetime, timezone

AI = Path(__file__).resolve().parent
OUTPUT = AI / "outputs/global_monitoring/live_vessels"
OUTPUT.mkdir(parents=True, exist_ok=True)

contact = input("Project URL or contact email: ").strip()

response = requests.get(
    "https://ais.openwaters.io/v1/vessels",
    params={
        "bbox": "18,71,20,74",
        "max_age": "30m"
    },
    headers={
        "User-Agent": f"MarineGuard/1.0 ({contact})"
    },
    timeout=30
)

response.raise_for_status()

data = response.json()

if data.get("type") != "FeatureCollection":
    raise RuntimeError("Unexpected AIS response format")

data["metadata"] = {
    "provider": "Open Waters AIS",
    "region": "Mumbai Coast",
    "retrieved_at": datetime.now(timezone.utc).isoformat(),
    "requested_max_age": "30m",
    "coverage_complete": False,
    "pollution_attribution": "not_established"
}

target = OUTPUT / "mumbai_vessels.geojson"
temporary = target.with_suffix(".tmp")

temporary.write_text(
    json.dumps(data, indent=2, allow_nan=False),
    encoding="utf-8"
)

temporary.replace(target)

print("=== MUMBAI AIS SNAPSHOT COMPLETE ===")
print("Vessels:", len(data["features"]))
print("Saved:", target)
