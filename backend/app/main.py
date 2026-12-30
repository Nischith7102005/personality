"""Persona engine entry point.

    python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8787
    # or
    python -m backend.app.main
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, jobs, pipeline  # noqa: F401  (pipeline registers job handlers)
from .api import router
from .brain import embedding
from .hardware import resources

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("persona")


def create_app() -> FastAPI:
    config.ensure_dirs()
    db.init_db()
    interrupted = jobs.resume_interrupted()
    app = FastAPI(
        title="Persona Engine",
        version="1.0.0",
        description=(
            "Local-first digital human engine: identity ingestion, personality "
            "reconstruction, retrieval-grounded conversation and voice measurement."
        ),
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)

    @app.get("/api/health")
    def health() -> dict:
        hw = resources.hardware()
        return {
            "status": "ok",
            "time": time.time(),
            "hardwareProfile": hw.profile,
            "gpu": [g.name for g in hw.gpus] or None,
            "ffmpeg": hw.ffmpeg,
            "embedder": embedding.embedder_id(),
            "interruptedJobs": interrupted,
            "dataDir": str(config.DATA_DIR),
        }

    dist = config.FRONTEND_DIST
    if dist.exists():
        assets = dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            candidate = dist / path
            if path and candidate.is_file():
                return FileResponse(candidate)
            index = dist / "index.html"
            if index.exists():
                return FileResponse(index)
            return JSONResponse({"detail": "Frontend build missing"}, status_code=404)
    else:
        @app.get("/")
        def root() -> dict:
            return {
                "service": "persona-engine",
                "message": "API is running. Start the Vite dev server for the interface.",
                "docs": "/api/docs",
            }

    @app.on_event("startup")
    def startup() -> None:
        hw = resources.hardware(refresh=True)
        log.info("Persona engine ready · profile=%s · gpu=%s · ram=%sMB · ffmpeg=%s",
                 hw.profile, [g.name for g in hw.gpus] or "none", hw.ram_total_mb, bool(hw.ffmpeg))
        if not config.ACCESS_TOKEN:
            log.info("No PERSONA_ACCESS_TOKEN set - API is open to anyone who can reach the port.")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.app.main:app",
        host="0.0.0.0",
        port=8787,
        reload=False,
        log_level="info",
    )
