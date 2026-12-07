import httpx

STAC_URL = "https://stac.dataspace.copernicus.eu/v1/search"


async def search_sentinel1(bbox, start_date, end_date, limit=10):
    payload = {
        "collections": ["sentinel-1-grd"],
        "bbox": bbox,
        "datetime": (
            f"{start_date}T00:00:00Z/"
            f"{end_date}T23:59:59Z"
        ),
        "limit": limit,
    }

    async with httpx.AsyncClient(timeout=35.0) as client:
        response = await client.post(
            STAC_URL,
            json=payload,
            headers={"Accept": "application/geo+json"},
        )
        response.raise_for_status()

    data = response.json()
    scenes = []

    for item in data.get("features", []):
        properties = item.get("properties", {})

        scenes.append({
            "id": item.get("id"),
            "datetime": properties.get("datetime"),
            "platform": properties.get("platform"),
            "polarizations": properties.get(
                "sar:polarizations", []
            ),
            "geometry": item.get("geometry"),
            "bbox": item.get("bbox"),
            "assets": list(item.get("assets", {}).keys()),
            "source": "Copernicus Data Space",
            "status": "satellite_scene",
        })

    return {
        "type": "FeatureCollectionMetadata",
        "count": len(scenes),
        "scenes": scenes,
        "oil_spill_detection_performed": False,
    }
