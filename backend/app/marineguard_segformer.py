from pathlib import Path
from threading import Lock
from tempfile import TemporaryDirectory
from io import BytesIO

import base64
import subprocess
import sys
import time
import numpy as np
import rasterio

from PIL import Image
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException

from app.marineguard_monitoring import require_officer


router = APIRouter(
    prefix="/api/marineguard/segformer",
    tags=["SegFormer AI"],
    dependencies=[Depends(require_officer)]
)

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
AI = BACKEND / "AI_model"

CHECKPOINT = (
    AI / "outputs" / "sentinel1_model"
    / "marineguard_segformer_b0_strong.pt"
)

PREDICTOR = AI / "predict_marineguard_segformer_fixed.py"

LOCK = Lock()

MAX_UPLOAD = 25 * 1024 * 1024
MAX_DIMENSION = 2048


def encode_image(array):
    buffer = BytesIO()
    Image.fromarray(array).save(buffer, format="PNG")

    return (
        "data:image/png;base64,"
        + base64.b64encode(buffer.getvalue()).decode()
    )


def validate_input(path):

    try:
        with rasterio.open(path) as src:

            if src.driver != "GTiff":
                raise ValueError("GeoTIFF required")

            if src.count != 1:
                raise ValueError("Single-band SAR image required")

            if src.width > MAX_DIMENSION or src.height > MAX_DIMENSION:
                raise ValueError("Maximum image size is 2048 x 2048")

            if min(src.width, src.height) < 256:
                raise ValueError("Minimum image size is 256 x 256")

            if src.crs is None:
                raise ValueError("Georeferenced SAR image required")

            data = src.read(1, masked=True).astype("float32")

            valid = (
                ~np.ma.getmaskarray(data)
                & np.isfinite(data.data)
            )

            values = data.data[valid]

            if values.size == 0:
                raise ValueError("No valid SAR pixels")

            median = float(np.median(values))

            if not -60 <= median <= 5:
                raise ValueError(
                    "Expected calibrated sigma0 SAR values in dB"
                )

            return data.data, valid

    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )


def infer(path):

    if not CHECKPOINT.exists() or not PREDICTOR.exists():
        raise HTTPException(
            status_code=503,
            detail="SegFormer model files unavailable"
        )

    data, valid = validate_input(path)

    if not LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="AI engine is processing another image"
        )

    started = time.perf_counter()

    try:

        with TemporaryDirectory() as temp:

            output = Path(temp) / "prediction"
            output.mkdir()

            command = [
                sys.executable,
                str(PREDICTOR),
                "--input", str(path),
                "--checkpoint", str(CHECKPOINT),
                "--output", str(output),
                "--threshold", "0.5",
                "--stride", "128",
                "--batch-size", "1"
            ]

            result = subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=300
            )

            if result.returncode != 0:

                print(result.stderr[-4000:])

                raise HTTPException(
                    status_code=500,
                    detail="SegFormer inference failed. Check backend logs."
                )

            probability_path = (
                output / "mumbai_oil_probability.tif"
            )

            if not probability_path.exists():
                raise HTTPException(
                    status_code=500,
                    detail="Prediction raster was not generated"
                )

            with rasterio.open(probability_path) as src:

                probability = src.read(1, masked=True)

                if probability.shape != data.shape:
                    raise HTTPException(
                        status_code=500,
                        detail="Prediction dimensions do not match input"
                    )

            valid = (
                valid
                & ~np.ma.getmaskarray(probability)
                & np.isfinite(probability.data)
                & (probability.data >= 0)
                & (probability.data <= 1)
            )

            if not valid.any():
                raise HTTPException(
                    status_code=500,
                    detail="No valid prediction pixels"
                )

            detected = (
                (probability.data >= 0.5) & valid
            )

            grayscale = np.zeros(data.shape, dtype=np.uint8)

            grayscale[valid] = (
                np.clip(
                    (data[valid] + 40) / 40,
                    0, 1
                ) * 255
            ).astype(np.uint8)

            mask = detected.astype(np.uint8) * 255

            overlay = np.stack(
                [grayscale] * 3,
                axis=-1
            )

            overlay[detected] = [255, 55, 45]

            valid_count = int(valid.sum())
            detected_count = int(detected.sum())

            return {
                "model": "SegFormer-B0",
                "checkpoint": CHECKPOINT.name,
                "threshold": 0.5,
                "processing_seconds": round(
                    time.perf_counter() - started, 2
                ),
                "valid_pixels": valid_count,
                "candidate_pixels": detected_count,
                "candidate_percentage": round(
                    detected_count / valid_count * 100, 4
                ),
                "original": encode_image(grayscale),
                "mask": encode_image(mask),
                "overlay": encode_image(overlay),
                "source_file": path.name,
                "verification": "unverified_candidate"
            }

    except subprocess.TimeoutExpired:

        raise HTTPException(
            status_code=504,
            detail="Inference exceeded the time limit"
        )

    finally:
        LOCK.release()


@router.get("/health")
def health():

    return {
        "ready": CHECKPOINT.exists() and PREDICTOR.exists(),
        "model": "SegFormer-B0",
        "checkpoint_available": CHECKPOINT.exists(),
        "predictor_available": PREDICTOR.exists(),
        "busy": LOCK.locked(),
        "inference_mode": "on_demand",
        "test_iou": 74.43,
        "test_dice": 85.34,
        "test_precision": 82.33,
        "test_recall": 88.59
    }


@router.post("/predict")
def predict(file: UploadFile = File(...)):

    if not file.filename or not file.filename.lower().endswith(
        (".tif", ".tiff")
    ):
        raise HTTPException(
            status_code=400,
            detail="Upload a calibrated SAR GeoTIFF"
        )

    content = file.file.read(MAX_UPLOAD + 1)

    if len(content) > MAX_UPLOAD:
        raise HTTPException(
            status_code=413,
            detail="Maximum upload size is 25 MB"
        )

    with TemporaryDirectory() as temp:

        path = Path(temp) / "uploaded_sar.tif"
        path.write_bytes(content)

        return infer(path)


@router.post("/predict-sample")
def predict_sample():

    base = (
        AI / "outputs" / "global_monitoring"
        / "multi_tile_processing"
    )

    samples = sorted(
        base.glob("*/*/sar_geocoded.tif")
    )

    if not samples:
        raise HTTPException(
            status_code=404,
            detail="No previously processed satellite tiles found"
        )

    raise HTTPException(410, "Select a satellite scene and tile instead")


@router.get("/satellite-scenes")
def satellite_scenes():
    from app.marineguard_satellite_catalog import catalog
    return catalog()


@router.get("/satellite-scenes/{scene_id}/{tile_id}")
def satellite_result(scene_id: str, tile_id: str):
    from app.marineguard_satellite_catalog import result
    return result(scene_id, tile_id, encode_image)

