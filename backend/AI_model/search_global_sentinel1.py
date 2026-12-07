import argparse
import json
import urllib.parse
import urllib.request

API = "https://stac.dataspace.copernicus.eu/v1/search"

parser = argparse.ArgumentParser()
parser.add_argument(
    "--bbox", nargs=4, type=float, required=True,
    metavar=("WEST", "SOUTH", "EAST", "NORTH")
)
parser.add_argument("--start", required=True)
parser.add_argument("--end", required=True)
parser.add_argument("--limit", type=int, default=10)
args = parser.parse_args()

west, south, east, north = args.bbox

if not (-180 <= west < east <= 180):
    parser.error("Invalid longitude bounds")
if not (-90 <= south < north <= 90):
    parser.error("Invalid latitude bounds")
if not 1 <= args.limit <= 100:
    parser.error("Limit must be between 1 and 100")

params = {
    "collections": "sentinel-1-grd",
    "bbox": ",".join(map(str, args.bbox)),
    "datetime": f"{args.start}T00:00:00Z/{args.end}T23:59:59Z",
    "limit": args.limit,
}

url = API + "?" + urllib.parse.urlencode(params)

request = urllib.request.Request(
    url,
    headers={"Accept": "application/geo+json"}
)

with urllib.request.urlopen(request, timeout=45) as response:
    data = json.load(response)

features = data.get("features", [])

print(f"\nFound {len(features)} Sentinel-1 scenes on this page\n")

for item in features:
    props = item.get("properties", {})
    print("ID:", item.get("id"))
    print("Date:", props.get("datetime"))
    print("Polarization:", props.get("sar:polarizations"))
    print("Mode:", props.get("sar:instrument_mode"))
    print("BBox:", item.get("bbox"))
    print("-" * 55)

output = "marineguard_global_search_results.geojson"

with open(output, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)

print("Saved:", output)
