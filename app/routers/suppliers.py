from __future__ import annotations

from fastapi import APIRouter, Path, Query, Response

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    PaginatedResponse,
    SortDir,
    SupplierCreate,
    SupplierResponse,
    SupplierUpdate,
)
from app.services import suppliers as supplier_service

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])


@router.get("", response_model=list[SupplierResponse])
def list_suppliers() -> list[SupplierResponse]:
    with db_session() as conn:
        return supplier_service.list_suppliers(conn)


@router.get("/paged", response_model=PaginatedResponse[SupplierResponse])
def list_suppliers_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="name"),
    sort_dir: SortDir = Query(default="asc"),
    search: str | None = Query(default=None),
) -> PaginatedResponse[SupplierResponse]:
    with db_session() as conn:
        return supplier_service.list_suppliers_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            search=search,
        )


@router.post("", response_model=SupplierResponse, status_code=201)
def create_supplier(payload: SupplierCreate) -> SupplierResponse:
    with db_session(write=True) as conn:
        return supplier_service.create_supplier(conn, payload)


@router.patch("/{supplier_id}", response_model=SupplierResponse)
def update_supplier(
    payload: SupplierUpdate,
    supplier_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> SupplierResponse:
    with db_session(write=True) as conn:
        return supplier_service.update_supplier(conn, supplier_id, payload)


@router.delete("/{supplier_id}", status_code=204, response_class=Response)
def delete_supplier(supplier_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        supplier_service.delete_supplier(conn, supplier_id)
    return Response(status_code=204)
