from datetime import date

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.auth import current_user
from app.services.sentinel1 import search_sentinel1

router = APIRouter(
    prefix="/api/satellite",
    tags=["Sentinel-1 Satellite"],
)


@router.get("/search")
async def search_satellite_scenes(
    west: float = Query(71.0, ge=-180, le=180),
    south: float = Query(17.0, ge=-90, le=90),
    east: float = Query(74.0, ge=-180, le=180),
    north: float = Query(20.0, ge=-90, le=90),
    start_date: date = Query(date(2026, 11, 1)),
    end_date: date = Query(date(2026, 11, 16)),
    limit: int = Query(10, ge=1, le=50),
    user=Depends(current_user),
):
    if west >= east or south >= north:
        raise HTTPException(
            status_code=422,
            detail="Invalid bounding box",
        )

    if start_date > end_date:
        raise HTTPException(
            status_code=422,
            detail="Start date must not exceed end date",
        )

    if end_date > date.today():
        raise HTTPException(
            status_code=422,
            detail="End date cannot be in the future",
        )

    try:
        return await search_sentinel1(
            bbox=[west, south, east, north],
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            limit=limit,
        )
    except httpx.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="Copernicus catalogue is unavailable",
        )
