from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Path, Query

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    PaginatedResponse,
    SortDir,
    StockMovementResponse,
    StockReceiptBatchInput,
    WriteoffBatchInput,
)
from app.services import stock as stock_service

MovementTypeFilter = Literal["receipt", "sale", "writeoff", "inventory_adjust", "reversal"]

router = APIRouter(prefix="/api/stock", tags=["stock"])


@router.get("/movements", response_model=list[StockMovementResponse])
def list_movements(
    item_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    movement_type: MovementTypeFilter | None = Query(default=None),
    supplier_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    include_reversals: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[StockMovementResponse]:
    with db_session() as conn:
        return stock_service.list_movements(
            conn,
            item_id=item_id,
            movement_type=movement_type,
            supplier_id=supplier_id,
            include_reversals=include_reversals,
            limit=limit,
        )


@router.get("/movements/paged", response_model=PaginatedResponse[StockMovementResponse])
def list_movements_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="occurred_at"),
    sort_dir: SortDir = Query(default="desc"),
    item_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    movement_type: MovementTypeFilter | None = Query(default=None),
    supplier_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    include_reversals: bool = Query(default=False),
) -> PaginatedResponse[StockMovementResponse]:
    with db_session() as conn:
        return stock_service.list_movements_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            item_id=item_id,
            movement_type=movement_type,
            supplier_id=supplier_id,
            include_reversals=include_reversals,
        )


@router.post("/receipts", response_model=list[StockMovementResponse], status_code=201)
def create_receipts(payload: StockReceiptBatchInput) -> list[StockMovementResponse]:
    with db_session(write=True) as conn:
        return stock_service.create_receipt_batch(conn, payload)


@router.post("/writeoffs", response_model=list[StockMovementResponse], status_code=201)
def create_writeoffs(payload: WriteoffBatchInput) -> list[StockMovementResponse]:
    with db_session(write=True) as conn:
        return stock_service.create_writeoff_batch(conn, payload)


@router.post("/movements/{movement_id}/reverse", response_model=StockMovementResponse)
def reverse_receipt(movement_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> StockMovementResponse:
    with db_session(write=True) as conn:
        return stock_service.reverse_receipt(conn, movement_id)
