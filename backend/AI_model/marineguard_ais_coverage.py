import requests

URL = "https://ais.openwaters.io/v1/vessels"

regions = {
    "Arabian Sea": "23,64,26,67",
    "Mumbai Coast": "18,71,20,74",
    "Norway Oslofjord": "59,10,60,11"
}

contact = input("Enter your project URL or contact email: ").strip()

headers = {
    "User-Agent": f"MarineGuard/1.0 ({contact})"
}

print("\n=== AIS COVERAGE TEST ===")

for name, bbox in regions.items():

    try:

        response = requests.get(
            URL,
            params={
                "bbox": bbox,
                "max_age": "30m"
            },
            headers=headers,
            timeout=30
        )

        print("\nRegion:", name)
        print("HTTP status:", response.status_code)

        response.raise_for_status()

        data = response.json()

        if data.get("type") != "FeatureCollection":
            print("Unexpected response format")
            continue

        features = data["features"]

        print("Vessel records:", len(features))

        for vessel in features[:5]:
            p = vessel.get("properties", {})

            print(
                "MMSI:", p.get("mmsi"),
                "| Name:", p.get("name"),
                "| Last seen:", p.get("seen"),
                "| Source:", p.get("source")
            )

    except Exception as e:
        print("Error:", e)

print("\n=== COVERAGE TEST COMPLETE ===")
