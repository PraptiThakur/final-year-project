import json
import urllib.request
from pathlib import Path

RECORD_URL = "https://zenodo.org/api/records/8346860"

destination = Path("ml/data/archives")
destination.mkdir(parents=True, exist_ok=True)

request = urllib.request.Request(
    RECORD_URL,
    headers={"User-Agent": "MarineGuard-Research/1.0"},
)

with urllib.request.urlopen(request, timeout=60) as response:
    record = json.load(response)

files = record.get("files", [])

print("Available dataset archives:")

for file in files:
    print(
        file["key"],
        "-",
        round(file["size"] / 1024**3, 3),
        "GB"
    )

mask = next(
    file for file in files
    if "mask" in file["key"].lower()
)

url = mask["links"].get("self")
if not url:
    raise RuntimeError("Mask download URL not found")

output = destination / mask["key"]

if output.exists() and output.stat().st_size == mask["size"]:
    print("Mask archive already downloaded:", output)
else:
    print("Downloading mask archive...")
    urllib.request.urlretrieve(url, output)
    print("Downloaded:", output)

print("File size:", round(output.stat().st_size / 1024**2, 2), "MB")
