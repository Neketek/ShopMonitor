from __future__ import annotations

from fastapi import APIRouter, Path, Query, Response

from app.db import db_session
from app.schemas import MAX_SQLITE_INT, ItemCreate, ItemResponse, ItemType, ItemUpdate, PaginatedResponse, SortDir
from app.services import items as item_service

router = APIRouter(prefix="/api/items", tags=["items"])


@router.get("", response_model=list[ItemResponse])
def list_items(
    item_type: ItemType | None = Query(default=None),
    category_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    search: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
) -> list[ItemResponse]:
    with db_session() as conn:
        return item_service.list_items(
            conn,
            item_type=item_type,
            category_id=category_id,
            search=search,
            include_inactive=include_inactive,
        )


@router.get("/paged", response_model=PaginatedResponse[ItemResponse])
def list_items_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="name"),
    sort_dir: SortDir = Query(default="asc"),
    item_type: ItemType | None = Query(default=None),
    category_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    search: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
) -> PaginatedResponse[ItemResponse]:
    with db_session() as conn:
        return item_service.list_items_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            item_type=item_type,
            category_id=category_id,
            search=search,
            include_inactive=include_inactive,
        )


@router.get("/{item_id}", response_model=ItemResponse)
def get_item(item_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> ItemResponse:
    with db_session() as conn:
        return item_service.get_item(conn, item_id)


@router.post("", response_model=ItemResponse, status_code=201)
def create_item(payload: ItemCreate) -> ItemResponse:
    with db_session(write=True) as conn:
        return item_service.create_item(conn, payload)


@router.patch("/{item_id}", response_model=ItemResponse)
def update_item(
    payload: ItemUpdate,
    item_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> ItemResponse:
    with db_session(write=True) as conn:
        return item_service.update_item(conn, item_id, payload)


@router.delete("/{item_id}", status_code=204, response_class=Response)
def delete_item(item_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        item_service.delete_item(conn, item_id)
    return Response(status_code=204)
