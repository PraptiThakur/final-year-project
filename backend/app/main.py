from app.api.satellite import router as satellite_router
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router

app = FastAPI(
    title="MarineGuard API",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(auth_router)


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "service": "MarineGuard Backend",
        "version": "0.2.0",
    }

app.include_router(satellite_router)

# MarineGuard Global monitoring API
from app.marineguard_monitoring import router as marineguard_router
app.include_router(marineguard_router)

from app.marineguard_intelligence import router as intelligence_router

app.include_router(intelligence_router)

from app.marineguard_incidents import router as incidents_router
app.include_router(incidents_router)


from app.marineguard_global import router as global_router
app.include_router(global_router)


from app.marineguard_segformer import router as segformer_router
app.include_router(segformer_router)


from app.marineguard_patterns import router as patterns_router
app.include_router(patterns_router)

from app.marineguard_reporting import router as reporting_router
app.include_router(reporting_router)
