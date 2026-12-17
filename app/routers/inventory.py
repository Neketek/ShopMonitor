from __future__ import annotations

from fastapi import APIRouter, Path, Query

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    PaginatedResponse,
    PeriodInventoryReportResponse,
    SortDir,
    StocktakeCreateInput,
    StocktakeResponse,
)
from app.services import inventory as inventory_service

router = APIRouter(prefix="/api/inventory", tags=["inventory"])


@router.get("/stocktakes", response_model=list[StocktakeResponse])
def list_stocktakes(limit: int = Query(default=50, ge=1, le=200)) -> list[StocktakeResponse]:
    with db_session() as conn:
        return inventory_service.list_stocktakes(conn, limit=limit)


@router.get("/stocktakes/paged", response_model=PaginatedResponse[StocktakeResponse])
def list_stocktakes_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="counted_at"),
    sort_dir: SortDir = Query(default="desc"),
) -> PaginatedResponse[StocktakeResponse]:
    with db_session() as conn:
        return inventory_service.list_stocktakes_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )


@router.post("/stocktakes", response_model=StocktakeResponse, status_code=201)
def create_stocktake(payload: StocktakeCreateInput) -> StocktakeResponse:
    with db_session(write=True) as conn:
        return inventory_service.create_stocktake(conn, payload)


@router.post("/stocktakes/{stocktake_id}/reverse", response_model=StocktakeResponse)
def reverse_stocktake(stocktake_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> StocktakeResponse:
    with db_session(write=True) as conn:
        return inventory_service.reverse_stocktake(conn, stocktake_id)


@router.get("/report", response_model=PeriodInventoryReportResponse)
def get_period_report(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
) -> PeriodInventoryReportResponse:
    with db_session() as conn:
        return inventory_service.get_period_inventory_report(conn, date_from=date_from, date_to=date_to)
