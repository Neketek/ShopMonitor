from __future__ import annotations

from fastapi import APIRouter, Path, Query, Response

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    ItemPackageCreate,
    ItemPackageResponse,
    ItemPackageUpdate,
    PaginatedResponse,
    SortDir,
)
from app.services import packages as packages_service

router = APIRouter(prefix="/api/packages", tags=["packages"])


@router.get("", response_model=list[ItemPackageResponse])
def list_packages(
    item_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    search: str | None = Query(default=None),
) -> list[ItemPackageResponse]:
    with db_session() as conn:
        return packages_service.list_packages(conn, item_id=item_id, search=search)


@router.get("/paged", response_model=PaginatedResponse[ItemPackageResponse])
def list_packages_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="item_name"),
    sort_dir: SortDir = Query(default="asc"),
    item_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    search: str | None = Query(default=None),
) -> PaginatedResponse[ItemPackageResponse]:
    with db_session() as conn:
        return packages_service.list_packages_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            item_id=item_id,
            search=search,
        )


@router.post("", response_model=ItemPackageResponse, status_code=201)
def create_package(payload: ItemPackageCreate) -> ItemPackageResponse:
    with db_session(write=True) as conn:
        return packages_service.create_package(conn, payload)


@router.put("/{package_id}", response_model=ItemPackageResponse)
def update_package(
    payload: ItemPackageUpdate,
    package_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> ItemPackageResponse:
    with db_session(write=True) as conn:
        return packages_service.update_package(conn, package_id, payload)


@router.delete("/{package_id}", status_code=204, response_class=Response)
def delete_package(package_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        packages_service.delete_package(conn, package_id)
    return Response(status_code=204)
