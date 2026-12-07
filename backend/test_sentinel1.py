import asyncio

from app.services.sentinel1 import search_sentinel1


async def main():
    result = await search_sentinel1(
        bbox=[71.0, 17.0, 74.0, 20.0],
        start_date="2026-11-01",
        end_date="2026-11-16",
        limit=5,
    )

    print("Scenes found:", result["count"])
    print("AI detection performed:",
          result["oil_spill_detection_performed"])

    for scene in result["scenes"]:
        print()
        print("Scene ID:", scene["id"])
        print("Acquired:", scene["datetime"])
        print("Platform:", scene["platform"])
        print("Polarizations:", scene["polarizations"])


asyncio.run(main())
