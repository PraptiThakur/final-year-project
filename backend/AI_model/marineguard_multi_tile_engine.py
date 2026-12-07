import argparse
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import rasterio

from rasterio.windows import Window
from rasterio.transform import from_bounds
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import map_coordinates

from marineguard_sar_image_worker import (
    parse_calibration,
    parse_geolocation,
    sigma_lut,
    asset_url,
)

from marineguard_cdse_auth import authenticate

AI = Path(__file__).resolve().parent
ROOT = AI.parents[1]
MONITOR = AI / "outputs/global_monitoring"
DB = MONITOR / "marineguard_monitor.db"

CHECKPOINT = (
    AI / "outputs/sentinel1_model"
    / "marineguard_segformer_b0_strong.pt"
)

DEFAULT_SCENE = (
    "S1D_IW_GRDH_1SDV_20261125T013354_"
    "20261125T013417_005617_00AC59_01BF_COG"
)

SIZE = 1024
NODATA = -9999.0


def get_scene(scene_id):
    with sqlite3.connect(DB) as db:
        row = db.execute(
            """
            SELECT metadata_json
            FROM satellite_scenes
            WHERE scene_id = ?
            """,
            (scene_id,),
        ).fetchone()

    if not row:
        raise RuntimeError("Satellite scene not found")

    return json.loads(row[0])


def starts(length):
    if length < SIZE:
        raise RuntimeError("Raster smaller than tile")

    return sorted(set(
        list(range(0, length - SIZE + 1, SIZE))
        + [length - SIZE]
    ))


def geocode(raw, valid, row, col, points):

    coords = points[:, :2]
    geo = points[:, [2, 3]]

    lat_fn = LinearNDInterpolator(
        coords, points[:, 2]
    )

    lon_fn = LinearNDInterpolator(
        coords, points[:, 3]
    )

    row_fn = LinearNDInterpolator(
        geo, points[:, 0]
    )

    col_fn = LinearNDInterpolator(
        geo, points[:, 1]
    )

    # Sample the perimeter rather than only the corners.
    t = np.linspace(0, SIZE - 1, 129)

    er = np.concatenate([
        np.full(129, row),
        row + t,
        np.full(129, row + SIZE - 1),
        row + t,
    ])

    ec = np.concatenate([
        col + t,
        np.full(129, col + SIZE - 1),
        col + t,
        np.full(129, col),
    ])

    lat = lat_fn(er, ec)
    lon = lon_fn(er, ec)

    if not np.all(np.isfinite(lat) & np.isfinite(lon)):
        raise RuntimeError(
            "Tile outside reliable geolocation grid"
        )

    west, east = float(lon.min()), float(lon.max())
    south, north = float(lat.min()), float(lat.max())

    transform = from_bounds(
        west, south, east, north, SIZE, SIZE
    )

    rr, cc = np.indices((SIZE, SIZE))

    x = west + (cc + 0.5) * (east - west) / SIZE
    y = north - (rr + 0.5) * (north - south) / SIZE

    sr = row_fn(y, x) - row
    sc = col_fn(y, x) - col

    inside = (
        np.isfinite(sr)
        & np.isfinite(sc)
        & (sr >= 0)
        & (sr <= SIZE - 1)
        & (sc >= 0)
        & (sc <= SIZE - 1)
    )

    output = np.full(
        (SIZE, SIZE), NODATA, dtype=np.float32
    )

    coordinates = [sr[inside], sc[inside]]

    weights = map_coordinates(
        valid.astype(np.float32),
        coordinates,
        order=1,
        mode="constant",
        cval=0,
    )

    values = map_coordinates(
        np.where(valid, raw, 0).astype(np.float32),
        coordinates,
        order=1,
        mode="constant",
        cval=0,
    )

    result = np.full(
        values.shape, NODATA, dtype=np.float32
    )

    good = weights > 0.999
    result[good] = values[good] / weights[good]

    output[inside] = result

    return output, transform


def process_tile(ds, row, col, vectors, points, folder):

    folder.mkdir(parents=True, exist_ok=True)

    image = ds.read(
        1,
        window=Window(col, row, SIZE, SIZE),
        masked=True,
    )

    dn = np.asarray(image.data, dtype=np.float64)

    valid = (
        ~np.ma.getmaskarray(image)
        & np.isfinite(dn)
        & (dn > 0)
    )

    if not valid.any():
        return {
            "status": "no_valid_pixels",
            "row": row,
            "col": col,
        }

    lut = sigma_lut(vectors, row, col, SIZE)

    if np.any(~np.isfinite(lut)) or np.any(lut <= 0):
        raise RuntimeError("Invalid calibration coefficients")

    calibrated = np.full(
        dn.shape, NODATA, dtype=np.float32
    )

    calibrated[valid] = (
        20 * np.log10(dn[valid] / lut[valid])
    ).astype(np.float32)

    output, transform = geocode(
        calibrated, valid, row, col, points
    )

    valid_geo = output != NODATA

    if not valid_geo.any():
        raise RuntimeError("No valid geocoded pixels")

    raster = folder / "sar_geocoded.tif"
    detection = folder / "segformer_detection"

    with rasterio.open(
        raster,
        "w",
        driver="GTiff",
        width=SIZE,
        height=SIZE,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=NODATA,
        compress="deflate",
    ) as dst:
        dst.write(output, 1)
        dst.update_tags(
            terrain_corrected="false",
            thermal_noise_corrected="false",
            geocoding="prototype",
        )

    # Exclude mapped land before SegFormer inference.
    from marineguard_land_mask import create_land_mask

    with rasterio.open(raster, "r+") as src:

        raw = src.read(1, masked=True)

        original_valid = (
            ~np.ma.getmaskarray(raw)
            & np.isfinite(raw.data)
        )

        land_mask = create_land_mask(src)

        ocean_valid = original_valid & ~land_mask

        original_count = int(original_valid.sum())
        ocean_count = int(ocean_valid.sum())
        excluded_land = int(
            (original_valid & land_mask).sum()
        )

        src.write_mask(
            ocean_valid.astype(np.uint8) * 255
        )

        src.update_tags(
            land_mask_applied="true",
            land_mask_source="Natural Earth 1:10m",
            excluded_land_pixels=str(excluded_land)
        )

    print("Original valid pixels:", original_count)
    print("Excluded land pixels:", excluded_land)
    print("Valid ocean pixels:", ocean_count)

    if ocean_count == 0:
        print("Skipping tile: no valid ocean pixels")

        return {
            "status": "no_valid_pixels",
            "reason": "no_valid_ocean_pixels",
            "row": row,
            "col": col,
            "window_size": SIZE,
            "valid_pixels": 0,
            "candidate_pixels": 0,
            "land_mask_applied": True
        }

    subprocess.run(
        [
            sys.executable,
            str(AI / "predict_marineguard_segformer_fixed.py"),
            "--input", str(raster),
            "--checkpoint", str(CHECKPOINT),
            "--output", str(detection),
            "--threshold", "0.5",
            "--stride", "128",
            "--batch-size", "1",
        ],
        cwd=ROOT,
        check=True,
    )

    probability_path = (
        detection / "mumbai_oil_probability.tif"
    )

    with rasterio.open(probability_path) as prob:
        probability = prob.read(1)

        if probability.shape != output.shape:
            raise RuntimeError("Inference shape mismatch")

        if prob.crs.to_epsg() != 4326:
            raise RuntimeError("Inference CRS mismatch")

        if prob.transform != transform:
            raise RuntimeError("Inference transform mismatch")

        mask = (
            valid_geo
            & (prob.read_masks(1) > 0)
            & np.isfinite(probability)
            & (probability >= 0)
            & (probability <= 1)
        )

    valid_count = int(mask.sum())

    if not valid_count:
        raise RuntimeError("No valid inference pixels")

    candidates = int(
        ((probability >= 0.5) & mask).sum()
    )

    return {
        "status": "prototype_complete",
        "row": row,
        "col": col,
        "window_size": SIZE,
        "valid_pixels": valid_count,
        "candidate_pixels": candidates,
        "candidate_fraction": candidates / valid_count,
        "model": "SegFormer-B0",
        "checkpoint": CHECKPOINT.name,
        "threshold": 0.5,
        "verification": "unverified",
        "thermal_noise_corrected": False,
        "land_mask_applied": True,
        "excluded_land_pixels": excluded_land,
        "original_valid_pixels": original_count,
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--scene", default=DEFAULT_SCENE
    )

    parser.add_argument(
        "--limit", type=int, default=4
    )

    args = parser.parse_args()

    if args.limit < 1:
        raise SystemExit("Limit must be positive")

    scene = args.scene
    metadata = get_scene(scene)

    folder = MONITOR / "sar_metadata" / scene

    vectors = parse_calibration(
        folder / "schema-calibration-vv.xml"
    )

    points = parse_geolocation(
        folder / "schema-product-vv.xml"
    )

    if np.ptp(points[:, 3]) > 180:
        raise RuntimeError(
            "Antimeridian geocoding not supported yet"
        )

    output = (
        MONITOR / "multi_tile_processing"
        / scene
    )

    output.mkdir(parents=True, exist_ok=True)

    print("\n=== MARINEGUARD MULTI-TILE ENGINE ===")
    print("Scene:", scene)
    print("Tile dimensions:", SIZE, "x", SIZE)
    print("Maximum tiles this run:", args.limit)

    token = authenticate()

    url = asset_url(metadata)

    processed = 0

    with rasterio.Env(
        GDAL_HTTP_HEADERS="Authorization: Bearer " + token,
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_AUTHORIZATION_HEADER_ALLOWED_IF_REDIRECT="NO",
        GDAL_HTTP_MAX_RETRY="2",
    ):
        with rasterio.open("/vsicurl/" + url) as ds:

            if ds.count != 1 or ds.dtypes[0] != "uint16":
                raise RuntimeError("Unexpected SAR raster format")

            tiles = [
                (r, c)
                for r in starts(ds.height)
                for c in starts(ds.width)
            ]

            # Start near the centre, then expand outward.
            tiles.sort(
                key=lambda rc: (
                    (rc[0] + SIZE / 2 - ds.height / 2) ** 2
                    + (rc[1] + SIZE / 2 - ds.width / 2) ** 2
                )
            )

            print("Scene dimensions:", ds.width, ds.height)
            print("Total planned tiles:", len(tiles))

            for row, col in tiles:

                tile = output / f"r{row}_c{col}"
                marker = tile / "tile_report.json"

                if marker.exists():
                    continue

                if processed >= args.limit:
                    break

                print(
                    "\nProcessing tile:", row, col,
                    flush=True
                )

                result = process_tile(
                    ds, row, col,
                    vectors, points, tile
                )

                result["scene_id"] = scene

                temporary = marker.with_suffix(".tmp")

                temporary.write_text(
                    json.dumps(result, indent=2),
                    encoding="utf-8",
                )

                temporary.replace(marker)

                processed += 1

                print("Tile result:", result)

    reports = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in output.glob("*/tile_report.json")
    ]

    completed = sum(
        r["status"] == "prototype_complete"
        for r in reports
    )

    print("\n=== MULTI-TILE PROCESSING COMPLETE ===")
    print("Tiles processed this run:", processed)
    print("Successful inference tiles:", completed)
    print("Recorded tiles:", len(reports))
    print("Total planned tiles:", len(tiles))
    print("Results:", output)


if __name__ == "__main__":
    main()
