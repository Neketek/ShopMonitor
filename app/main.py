from __future__ import annotations

import math
import sqlite3
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, settings
from app.db import init_db
from app.routers import (
    categories,
    finances,
    inventory,
    items,
    packages,
    recipes,
    sales,
    stock,
    suppliers,
)
from app.routers import settings as settings_router

FRONTEND_DIST = BASE_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def _sanitize_json_value(val: Any) -> Any:
    if isinstance(val, (bytes, bytearray)):
        return val.decode("utf-8", errors="replace")
    if isinstance(val, float) and not math.isfinite(val):
        return str(val)
    if isinstance(val, BaseException):
        return str(val)
    if isinstance(val, dict):
        return {k: _sanitize_json_value(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_sanitize_json_value(v) for v in val]
    return val


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.2.0",
        lifespan=lifespan,
    )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = _sanitize_json_value(exc.errors())
        first_msg = errors[0].get("msg", "Validation error") if errors else "Validation error"
        return JSONResponse(
            status_code=422,
            content={"detail": first_msg, "errors": errors},
        )

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_operational_error_handler(_request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        msg = str(exc).lower()
        if "locked" in msg or "busy" in msg:
            return JSONResponse(
                status_code=503,
                content={"detail": "Database is temporarily busy. Please try again in a moment."},
            )
        raise exc

    app.include_router(categories.router)
    app.include_router(suppliers.router)
    app.include_router(items.router)
    app.include_router(packages.router)
    app.include_router(recipes.router)
    app.include_router(stock.router)
    app.include_router(sales.router)
    app.include_router(inventory.router)
    app.include_router(finances.router)
    app.include_router(settings_router.router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": "1.2.0"}

    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="Not found")

        index_file = FRONTEND_DIST / "index.html"
        if not index_file.exists():
            raise HTTPException(
                status_code=503,
                detail="Frontend build not found. Run 'npm run build' inside frontend/.",
            )

        if full_path and "\x00" not in full_path:
            try:
                candidate = (FRONTEND_DIST / full_path).resolve()
                if candidate.is_file() and FRONTEND_DIST.resolve() in candidate.parents:
                    return FileResponse(candidate)
            except (OSError, ValueError):
                pass

        return FileResponse(index_file)

    return app


app = create_app()
