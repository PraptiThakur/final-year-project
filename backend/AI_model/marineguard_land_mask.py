from pathlib import Path
from functools import lru_cache

import numpy as np
import geopandas as gpd
import rasterio

from rasterio.features import rasterize
from shapely.geometry import box

AI = Path(__file__).resolve().parent

LAND = (
    AI / "data/environmental/world_land/ne_10m_land.zip"
)


@lru_cache(maxsize=4)
def load_land(crs):

    if not LAND.exists():
        raise FileNotFoundError(LAND)

    land = gpd.read_file(LAND)

    return land.to_crs(crs)


def create_land_mask(src):

    if src.crs is None:
        raise ValueError("Geocoded SAR raster required")

    land = load_land(src.crs.to_string())

    footprint = box(*src.bounds)

    indices = land.sindex.query(
        footprint,
        predicate="intersects"
    )

    selected = land.iloc[indices]

    if selected.empty:
        return np.zeros(
            (src.height, src.width),
            dtype=bool
        )

    geometries = [
        (geom, 1)
        for geom in selected.geometry
        if geom is not None and not geom.is_empty
    ]

    if not geometries:
        return np.zeros(
            (src.height, src.width),
            dtype=bool
        )

    mask = rasterize(
        geometries,
        out_shape=(src.height, src.width),
        transform=src.transform,
        fill=0,
        all_touched=True,
        dtype="uint8"
    )

    return mask.astype(bool)


def assess_raster(path):

    with rasterio.open(path) as src:

        raw = src.read(1, masked=True)

        valid = (
            ~np.ma.getmaskarray(raw)
            & np.isfinite(raw.data)
        )

        land = create_land_mask(src)

        ocean = valid & ~land

        valid_count = int(valid.sum())
        land_count = int((valid & land).sum())
        ocean_count = int(ocean.sum())

        return {
            "valid_pixels": valid_count,
            "land_pixels": land_count,
            "ocean_pixels": ocean_count,
            "ocean_percentage": round(
                100 * ocean_count / max(valid_count, 1),
                2
            ),
            "suitable_for_ocean_detection": ocean_count > 0
        }


if __name__ == "__main__":

    import json

    folder = AI / "outputs/global_monitoring/sar_preprocessed"

    rasters = sorted(
        folder.glob("*/vv_sigma0_geocoded_prototype.tif")
    )

    print("=== MARINEGUARD LAND MASK TEST ===")

    for path in rasters:

        print("\nScene:", path.parent.name)

        result = assess_raster(path)

        print(json.dumps(result, indent=2))

    print("\nLAND MASK TEST COMPLETE")
