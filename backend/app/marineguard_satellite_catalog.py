import json
import sqlite3
import re
from functools import lru_cache
from pathlib import Path
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import transform_bounds
import geopandas as gpd
from shapely.geometry import box
from fastapi import HTTPException

AI = Path(__file__).resolve().parents[1] / "AI_model"
ROOT = AI / "outputs/global_monitoring"
BASE = ROOT / "multi_tile_processing"
LAND = AI / "data/environmental/world_land/ne_10m_land.zip"

@lru_cache(maxsize=4)
def land(crs):
    if not LAND.exists():
        raise HTTPException(503, "Natural Earth land dataset unavailable")
    return gpd.read_file(LAND).to_crs(crs)

def scene_metadata(scene_id):
    with sqlite3.connect(ROOT / "marineguard_monitor.db") as db:
        row = db.execute("SELECT region, acquisition_time FROM satellite_scenes WHERE scene_id = ?", (scene_id,)).fetchone()
    return {"scene_id": scene_id, "region": row[0] if row else "Unknown", "acquisition_time": row[1] if row else None}

def tile_arrays(folder):
    image = folder / "sar_geocoded.tif"
    probability = folder / "segformer_detection/mumbai_oil_probability.tif"
    with rasterio.open(image) as src, rasterio.open(probability) as pred:
        if not src.crs or src.crs != pred.crs or src.transform != pred.transform or src.shape != pred.shape:
            raise ValueError("Raster alignment mismatch")
        a = src.read(1, masked=True).astype("float32")
        p = pred.read(1, masked=True)
        valid = ~np.ma.getmaskarray(a) & np.isfinite(a.data) & ~np.ma.getmaskarray(p) & np.isfinite(p.data) & (p.data >= 0) & (p.data <= 1)
        countries = land(src.crs.to_string())
        indices = countries.sindex.query(box(*src.bounds), predicate="intersects")
        geoms = [g for g in countries.geometry.iloc[indices] if g is not None and not g.is_empty]
        if geoms:
            valid &= geometry_mask(geoms, out_shape=src.shape, transform=src.transform, invert=False, all_touched=True)
        bounds = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        if not valid.any():
            raise ValueError("No valid mapped ocean pixels")
        rows, cols = np.nonzero(valid)
        # Use an actual valid water pixel near the mean water position.
        idx = np.argmin((rows-rows.mean())**2 + (cols-cols.mean())**2)
        x, y = src.xy(int(rows[idx]), int(cols[idx]))
        from rasterio.warp import transform
        lon, lat = transform(src.crs, "EPSG:4326", [x], [y])
        meta = {"tile_id": folder.name, "latitude": round(lat[0], 6), "longitude": round(lon[0], 6), "bounds": list(bounds), "valid_pixels": int(valid.sum()), "candidate_pixels": int(((p.data >= .5) & valid).sum())}
        return a.data, p.data, valid, meta

def catalog():
    scenes = []
    excluded = 0
    for folder in sorted(BASE.glob("*/*")):
        if not folder.is_dir() or not (folder / "tile_report.json").is_file():
            continue
        if not (folder / "sar_geocoded.tif").is_file() or not (folder / "segformer_detection/mumbai_oil_probability.tif").is_file():
            excluded += 1
            continue
        try:
            _, _, _, tile = tile_arrays(folder)
        except HTTPException:
            raise
        except (ValueError, OSError, rasterio.errors.RasterioError):
            excluded += 1
            continue
        scene_id = folder.parent.name
        entry = next((s for s in scenes if s["scene_id"] == scene_id), None)
        if entry is None:
            entry = {**scene_metadata(scene_id), "tiles": []}
            scenes.append(entry)
        entry["tiles"].append(tile)
    scenes.sort(key=lambda s: s["acquisition_time"] or "", reverse=True)
    return {"scenes": scenes, "excluded_tiles": excluded}

def result(scene_id, tile_id, encode_image):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", scene_id) or not re.fullmatch(r"[A-Za-z0-9_-]+", tile_id):
        raise HTTPException(400, "Invalid scene or tile identifier")
    folder = BASE / scene_id / tile_id
    if not (folder / "tile_report.json").is_file():
        raise HTTPException(404, "Completed tile unavailable")
    try:
        a, p, valid, meta = tile_arrays(folder)
    except (ValueError, OSError, rasterio.errors.RasterioError) as exc:
        raise HTTPException(422, str(exc)) from exc
    gray = np.zeros(a.shape, dtype=np.uint8)
    gray[valid] = (np.clip((a[valid]+40)/40, 0, 1)*255).astype(np.uint8)
    detected = (p >= .5) & valid
    overlay = np.stack([gray]*3, axis=-1)
    overlay[detected] = [255,55,45]
    try:
        from app.marineguard_geographic_intelligence import nearest_country
        geography = nearest_country(meta["latitude"], meta["longitude"])
    except (ImportError, OSError, ValueError, RuntimeError):
        geography = {"nearest_country": None, "country_distance_km": None}
    return {**scene_metadata(scene_id), **meta, **geography, "model": "SegFormer-B0", "threshold": .5, "candidate_percentage": round(100*meta["candidate_pixels"]/meta["valid_pixels"],4), "original": encode_image(gray), "mask": encode_image(detected.astype(np.uint8)*255), "overlay": encode_image(overlay), "source_file": "sar_geocoded.tif", "verification": "unverified_candidate", "result_mode": "cached_ocean_screened", "processing_seconds": None}
