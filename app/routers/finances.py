from __future__ import annotations

from fastapi import APIRouter, Path, Query, Response

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    DailyRevenueResponse,
    DailyRevenueUpdateInput,
    DailyRevenueUpsertInput,
    FinanceSummaryResponse,
    OperatingExpenseCreateInput,
    OperatingExpenseResponse,
    OperatingExpenseUpdateInput,
    PaginatedResponse,
    SortDir,
)
from app.services import finances as finance_service

router = APIRouter(prefix="/api/finances", tags=["finances"])


@router.get("/summary", response_model=FinanceSummaryResponse)
def get_summary(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
) -> FinanceSummaryResponse:
    with db_session() as conn:
        return finance_service.get_finance_summary(conn, date_from=date_from, date_to=date_to)


@router.get("/revenues", response_model=list[DailyRevenueResponse])
def list_revenues(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
) -> list[DailyRevenueResponse]:
    with db_session() as conn:
        return finance_service.list_daily_revenues(conn, date_from=date_from, date_to=date_to)


@router.get("/revenues/paged", response_model=PaginatedResponse[DailyRevenueResponse])
def list_revenues_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="revenue_date"),
    sort_dir: SortDir = Query(default="desc"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
) -> PaginatedResponse[DailyRevenueResponse]:
    with db_session() as conn:
        return finance_service.list_daily_revenues_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            date_from=date_from,
            date_to=date_to,
        )


@router.post("/revenues", response_model=DailyRevenueResponse, status_code=201)
def upsert_revenue(payload: DailyRevenueUpsertInput) -> DailyRevenueResponse:
    with db_session(write=True) as conn:
        return finance_service.upsert_daily_revenue(conn, payload)


@router.patch("/revenues/{rev_id}", response_model=DailyRevenueResponse)
def update_revenue(
    payload: DailyRevenueUpdateInput,
    rev_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> DailyRevenueResponse:
    with db_session(write=True) as conn:
        return finance_service.update_daily_revenue(conn, rev_id, payload)


@router.delete("/revenues/{rev_id}", status_code=204, response_class=Response)
def delete_revenue(rev_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        finance_service.delete_daily_revenue(conn, rev_id)
    return Response(status_code=204)


@router.get("/expenses", response_model=list[OperatingExpenseResponse])
def list_expenses(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    category: str | None = Query(default=None),
) -> list[OperatingExpenseResponse]:
    with db_session() as conn:
        return finance_service.list_expenses(conn, date_from=date_from, date_to=date_to, category=category)


@router.get("/expenses/paged", response_model=PaginatedResponse[OperatingExpenseResponse])
def list_expenses_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="expense_date"),
    sort_dir: SortDir = Query(default="desc"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    category: str | None = Query(default=None),
) -> PaginatedResponse[OperatingExpenseResponse]:
    with db_session() as conn:
        return finance_service.list_expenses_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            date_from=date_from,
            date_to=date_to,
            category=category,
        )


@router.post("/expenses", response_model=OperatingExpenseResponse, status_code=201)
def create_expense(payload: OperatingExpenseCreateInput) -> OperatingExpenseResponse:
    with db_session(write=True) as conn:
        return finance_service.create_expense(conn, payload)


@router.patch("/expenses/{exp_id}", response_model=OperatingExpenseResponse)
def update_expense(
    payload: OperatingExpenseUpdateInput,
    exp_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> OperatingExpenseResponse:
    with db_session(write=True) as conn:
        return finance_service.update_expense(conn, exp_id, payload)


@router.delete("/expenses/{exp_id}", status_code=204, response_class=Response)
def delete_expense(exp_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        finance_service.delete_expense(conn, exp_id)
    return Response(status_code=204)
