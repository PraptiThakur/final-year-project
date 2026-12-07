from contextlib import asynccontextmanager
from io import BytesIO

import numpy as np
from PIL import Image, UnidentifiedImageError

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware

from inference import MarineGuardPredictor

app = FastAPI(
    title="MarineGuard AI API",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^http://(localhost|127\.0\.0\.1):517[0-9]$",
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"]
)

predictor = MarineGuardPredictor()


@app.get("/api/ai/health")
def health():
    return {
        "status": "ok",
        "model": "SmallUNet-v1",
        "ready": True
    }


@app.post("/api/ai/detect")
async def detect(file: UploadFile = File(...)):
    if file.content_type not in (
        "image/png",
        "image/jpeg"
    ):
        raise HTTPException(
            status_code=415,
            detail="Only PNG and JPEG images are supported"
        )

    data = await file.read(20 * 1024 * 1024 + 1)

    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="File exceeds 20 MB"
        )

    try:
        mask, _ = predictor.predict(data)

    except (ValueError, UnidentifiedImageError) as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc)
        )

    output = BytesIO()
    Image.fromarray(mask).save(
        output,
        format="PNG"
    )

    return Response(
        content=output.getvalue(),
        media_type="image/png",
        headers={
            "X-Model": "SmallUNet-v1",
            "X-Output-Type": "binary-segmentation-mask"
        }
    )


# Sentinel-1 satellite catalogue integration
from satellite import router as satellite_router
from satellite import start_monitor, stop_monitor

app.include_router(satellite_router)


@asynccontextmanager
async def satellite_lifespan(app):
    start_monitor()
    try:
        yield
    finally:
        stop_monitor()

app.router.lifespan_context = satellite_lifespan