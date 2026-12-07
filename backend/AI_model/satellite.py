import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException

logger = logging.getLogger("marineguard.satellite")

router = APIRouter(prefix="/api/satellite", tags=["Satellite"])

STAC_URL = "https://stac.opensearch.dataspace.copernicus.eu/v1/search"

# WGS84: [west longitude, south latitude, east longitude, north latitude]
MUMBAI_BBOX = [71.9, 18.0, 73.2, 19.5]

INTERVAL_SECONDS = 6 * 60 * 60
CACHE_FILE = Path(__file__).resolve().parent / "data" / "satellite_cache.json"

lock = threading.Lock()
stop_event = threading.Event()
worker = None

state = {
    "region": "Mumbai Coast",
    "bbox": MUMBAI_BBOX,
    "collection": "sentinel-1-grd",
    "source": "Copernicus Data Space Ecosystem",
    "last_checked": None,
    "last_success": None,
    "next_check": None,
    "status": "not_checked",
    "error": None,
    "count": 0,
    "acquisitions": [],
}


def utc_now():
    return datetime.now(timezone.utc)


def iso(value):
    return value.isoformat().replace("+00:00", "Z")


def search_catalogue():
    end = utc_now()
    start = end - timedelta(days=30)

    payload = {
        "collections": ["sentinel-1-grd"],
        "bbox": MUMBAI_BBOX,
        "datetime": f"{iso(start)}/{iso(end)}",
        "limit": 100,
        "sortby": [
            {"field": "properties.datetime", "direction": "desc"}
        ],
    }

    request = Request(
        STAC_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/geo+json",
            "User-Agent": "MarineGuard/1.0",
        },
        method="POST",
    )

    with urlopen(request, timeout=45) as response:
        data = json.load(response)

    if not isinstance(data.get("features"), list):
        raise ValueError("Unexpected STAC response: missing features")

    acquisitions = []

    for item in data["features"]:
        properties = item.get("properties") or {}
        links = item.get("links") or []

        item_url = next(
            (
                link.get("href")
                for link in links
                if link.get("rel") == "self"
                and str(link.get("href", "")).startswith("https://")
            ),
            None,
        )

        acquisitions.append({
            "id": item.get("id"),
            "datetime": properties.get("datetime")
                or properties.get("start_datetime"),
            "platform": properties.get("platform"),
            "instrument_mode": properties.get("sar:instrument_mode"),
            "polarizations": properties.get("sar:polarizations"),
            "orbit_state": properties.get("sat:orbit_state"),
            "bbox": item.get("bbox"),
            "geometry": item.get("geometry"),
            "catalogue_url": item_url,
        })

    acquisitions.sort(
        key=lambda item: item.get("datetime") or "",
        reverse=True,
    )

    return acquisitions[:20]


def refresh():
    checked = utc_now()

    try:
        acquisitions = search_catalogue()

        with lock:
            state.update({
                "last_checked": iso(checked),
                "last_success": iso(utc_now()),
                "next_check": iso(
                    utc_now() + timedelta(seconds=INTERVAL_SECONDS)
                ),
                "status": "ok",
                "error": None,
                "count": len(acquisitions),
                "acquisitions": acquisitions,
            })
            snapshot = dict(state)

        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = CACHE_FILE.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(snapshot, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, CACHE_FILE)

        logger.info(
            "Satellite catalogue updated: %s acquisitions",
            len(acquisitions),
        )

    except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
        logger.exception("Satellite catalogue refresh failed")

        with lock:
            state.update({
                "last_checked": iso(checked),
                "next_check": iso(
                    utc_now() + timedelta(seconds=INTERVAL_SECONDS)
                ),
                "status": "error",
                "error": str(exc),
            })

    with lock:
        return dict(state)


def monitor_loop():
    refresh()

    while not stop_event.wait(INTERVAL_SECONDS):
        refresh()


def start_monitor():
    global worker

    if CACHE_FILE.exists():
        try:
            cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            with lock:
                state.update(cached)
                state["status"] = "cached"
        except (ValueError, OSError):
            logger.warning("Could not read satellite cache")

    if worker is None or not worker.is_alive():
        stop_event.clear()
        worker = threading.Thread(
            target=monitor_loop,
            name="marineguard-satellite-monitor",
            daemon=True,
        )
        worker.start()


def stop_monitor():
    stop_event.set()


@router.get("/health")
def satellite_health():
    with lock:
        return {
            "status": state["status"],
            "region": state["region"],
            "last_checked": state["last_checked"],
            "last_success": state["last_success"],
            "next_check": state["next_check"],
            "refresh_hours": 6,
            "count": state["count"],
            "error": state["error"],
        }


@router.get("/latest")
def latest_acquisitions():
    with lock:
        return dict(state)


@router.post("/refresh")
def manual_refresh():
    result = refresh()

    if result["status"] == "error":
        raise HTTPException(
            status_code=502,
            detail=result["error"] or "Catalogue unavailable",
        )

    return result
