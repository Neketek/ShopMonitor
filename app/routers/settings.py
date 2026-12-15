from __future__ import annotations

import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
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
    with db_session() as conn:
        return settings_service.update_app_settings(conn, payload)


@router.get("/dashboard", response_model=DashboardSummaryResponse)
def get_dashboard() -> DashboardSummaryResponse:
    with db_session() as conn:
        return settings_service.get_dashboard_summary(conn)


@router.get("/settings/backup")
def download_backup() -> Response:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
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
        headers={
            "Content-Disposition": f'attachment; filename="shopmonitor-backup-{stamp}.db"'
        },
    )
