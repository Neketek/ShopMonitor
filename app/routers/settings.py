from __future__ import annotations

import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response

from app.db import db_session
from app.schemas import (
    AppSettingsResponse,
    AppSettingsUpdate,
    DashboardSummaryResponse,
)
from app.services import settings as settings_service

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/settings", response_model=AppSettingsResponse)
def get_settings() -> AppSettingsResponse:
    with db_session() as conn:
        return settings_service.get_app_settings(conn)


@router.patch("/settings", response_model=AppSettingsResponse)
def update_settings(payload: AppSettingsUpdate) -> AppSettingsResponse:
    with db_session(write=True) as conn:
        return settings_service.update_app_settings(conn, payload)


@router.get("/settings/logo")
def get_logo() -> Response:
    with db_session() as conn:
        raw, mime = settings_service.get_shop_logo(conn)
    return Response(
        content=raw,
        media_type=mime,
        headers={
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.post("/settings/logo", response_model=AppSettingsResponse)
def upload_logo(file: UploadFile = File(...)) -> AppSettingsResponse:
    content = file.file.read(settings_service.MAX_LOGO_BYTES + 1)
    with db_session(write=True) as conn:
        return settings_service.save_shop_logo(conn, content)


@router.delete("/settings/logo", response_model=AppSettingsResponse)
def delete_logo() -> AppSettingsResponse:
    with db_session(write=True) as conn:
        return settings_service.delete_shop_logo(conn)


@router.get("/dashboard", response_model=DashboardSummaryResponse)
def get_dashboard() -> DashboardSummaryResponse:
    with db_session() as conn:
        return settings_service.get_dashboard_summary(conn)


@router.get("/settings/backup")
def download_backup() -> Response:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        with db_session() as src_conn:
            dst_conn = sqlite3.connect(str(tmp_path))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        data = tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)

    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="shopmonitor-backup-{stamp}.db"'},
    )
