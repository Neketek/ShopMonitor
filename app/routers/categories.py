from __future__ import annotations

from fastapi import APIRouter, Path, Query, Response

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    PaginatedResponse,
    SortDir,
)
from app.services import categories as category_service

router = APIRouter(prefix="/api/categories", tags=["categories"])


@router.get("", response_model=list[CategoryResponse])
def list_categories() -> list[CategoryResponse]:
    with db_session() as conn:
        return category_service.list_categories(conn)


@router.get("/paged", response_model=PaginatedResponse[CategoryResponse])
def list_categories_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="name"),
    sort_dir: SortDir = Query(default="asc"),
    search: str | None = Query(default=None),
) -> PaginatedResponse[CategoryResponse]:
    with db_session() as conn:
        return category_service.list_categories_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            search=search,
        )


@router.post("", response_model=CategoryResponse, status_code=201)
def create_category(payload: CategoryCreate) -> CategoryResponse:
    with db_session(write=True) as conn:
        return category_service.create_category(conn, payload)


@router.patch("/{category_id}", response_model=CategoryResponse)
def update_category(
    payload: CategoryUpdate,
    category_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> CategoryResponse:
    with db_session(write=True) as conn:
        return category_service.update_category(conn, category_id, payload)


@router.delete("/{category_id}", status_code=204, response_class=Response)
def delete_category(category_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        category_service.delete_category(conn, category_id)
    return Response(status_code=204)
