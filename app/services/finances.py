from __future__ import annotations

import math
import sqlite3
from datetime import date
from fastapi import HTTPException

from app.db import utc_now_iso
from app.schemas import (
    DailyRevenueResponse,
    DailyRevenueUpsertInput,
    FinanceSummaryResponse,
    OperatingExpenseCreateInput,
    OperatingExpenseResponse,
    OperatingExpenseUpdateInput,
    PaginatedResponse,
)

REVENUE_SORT_COLUMNS: dict[str, str] = {
    "revenue_date": "revenue_date",
    "cash_amount": "cash_amount",
    "card_amount": "card_amount",
    "total_amount": "total_amount",
    "receipts_count": "receipts_count",
    "avg_receipt": "CASE WHEN receipts_count > 0 THEN total_amount / receipts_count ELSE -1 END",
}

EXPENSE_SORT_COLUMNS: dict[str, str] = {
    "expense_date": "expense_date",
    "category": "category",
    "title": "LOWER(title)",
    "amount": "amount",
}


def _row_to_daily_revenue(row: sqlite3.Row) -> DailyRevenueResponse:
    total = round(float(row["total_amount"]), 2)
    receipts = int(row["receipts_count"])
    avg = round(total / receipts, 2) if receipts > 0 else None
    return DailyRevenueResponse(
        id=row["id"],
        revenue_date=row["revenue_date"],
        cash_amount=round(float(row["cash_amount"]), 2),
        card_amount=round(float(row["card_amount"]), 2),
        total_amount=total,
        receipts_count=receipts,
        avg_receipt=avg,
        note=row["note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_daily_revenues(
    conn: sqlite3.Connection,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[DailyRevenueResponse]:
    clauses: list[str] = []
    params: list[object] = []
    if date_from and date_from.strip():
        clauses.append("revenue_date >= ?")
        params.append(date_from.strip())
    if date_to and date_to.strip():
        clauses.append("revenue_date <= ?")
        params.append(date_to.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM daily_revenues {where_sql} ORDER BY revenue_date DESC",
        params,
    ).fetchall()
    return [_row_to_daily_revenue(r) for r in rows]


def list_daily_revenues_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "revenue_date",
    sort_dir: str = "desc",
    date_from: str | None = None,
    date_to: str | None = None,
) -> PaginatedResponse[DailyRevenueResponse]:
    clauses: list[str] = []
    params: list[object] = []
    if date_from and date_from.strip():
        clauses.append("revenue_date >= ?")
        params.append(date_from.strip())
    if date_to and date_to.strip():
        clauses.append("revenue_date <= ?")
        params.append(date_to.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS cnt FROM daily_revenues {where_sql}", params
        ).fetchone()["cnt"]
    )
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = REVENUE_SORT_COLUMNS.get(sort_by, "revenue_date")
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    rows = conn.execute(
        f"""
        SELECT * FROM daily_revenues
        {where_sql}
        ORDER BY {sort_expr} {direction}, revenue_date DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[_row_to_daily_revenue(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def upsert_daily_revenue(
    conn: sqlite3.Connection, payload: DailyRevenueUpsertInput
) -> DailyRevenueResponse:
    now = utc_now_iso()
    cash = round(float(payload.cash_amount), 2)
    card = round(float(payload.card_amount), 2)
    total = round(cash + card, 2)

    conn.execute(
        """
        INSERT INTO daily_revenues (
            revenue_date, cash_amount, card_amount, total_amount,
            receipts_count, note, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(revenue_date) DO UPDATE SET
            cash_amount = excluded.cash_amount,
            card_amount = excluded.card_amount,
            total_amount = excluded.total_amount,
            receipts_count = excluded.receipts_count,
            note = excluded.note,
            updated_at = excluded.updated_at
        """,
        (
            payload.revenue_date,
            cash,
            card,
            total,
            int(payload.receipts_count),
            payload.note.strip(),
            now,
            now,
        ),
    )

    row = conn.execute(
        "SELECT * FROM daily_revenues WHERE revenue_date = ?",
        (payload.revenue_date,),
    ).fetchone()
    return _row_to_daily_revenue(row)


def delete_daily_revenue(conn: sqlite3.Connection, rev_id: int) -> None:
    existing = conn.execute(
        "SELECT id FROM daily_revenues WHERE id = ?", (rev_id,)
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Daily revenue entry not found")
    conn.execute("DELETE FROM daily_revenues WHERE id = ?", (rev_id,))


def _row_to_expense(row: sqlite3.Row) -> OperatingExpenseResponse:
    return OperatingExpenseResponse(
        id=row["id"],
        expense_date=row["expense_date"],
        category=row["category"],
        title=row["title"],
        amount=round(float(row["amount"]), 2),
        note=row["note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_expenses(
    conn: sqlite3.Connection,
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
) -> list[OperatingExpenseResponse]:
    clauses: list[str] = []
    params: list[object] = []
    if date_from and date_from.strip():
        clauses.append("expense_date >= ?")
        params.append(date_from.strip())
    if date_to and date_to.strip():
        clauses.append("expense_date <= ?")
        params.append(date_to.strip())
    if category and category.strip():
        clauses.append("category = ?")
        params.append(category.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM operating_expenses {where_sql} ORDER BY expense_date DESC, id DESC",
        params,
    ).fetchall()
    return [_row_to_expense(r) for r in rows]


def list_expenses_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "expense_date",
    sort_dir: str = "desc",
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
) -> PaginatedResponse[OperatingExpenseResponse]:
    clauses: list[str] = []
    params: list[object] = []
    if date_from and date_from.strip():
        clauses.append("expense_date >= ?")
        params.append(date_from.strip())
    if date_to and date_to.strip():
        clauses.append("expense_date <= ?")
        params.append(date_to.strip())
    if category and category.strip():
        clauses.append("category = ?")
        params.append(category.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS cnt FROM operating_expenses {where_sql}", params
        ).fetchone()["cnt"]
    )
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = EXPENSE_SORT_COLUMNS.get(sort_by, "expense_date")
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    rows = conn.execute(
        f"""
        SELECT * FROM operating_expenses
        {where_sql}
        ORDER BY {sort_expr} {direction}, id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[_row_to_expense(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def create_expense(
    conn: sqlite3.Connection, payload: OperatingExpenseCreateInput
) -> OperatingExpenseResponse:
    now = utc_now_iso()
    cursor = conn.execute(
        """
        INSERT INTO operating_expenses (
            expense_date, category, title, amount, note, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload.expense_date,
            payload.category,
            payload.title,
            round(float(payload.amount), 2),
            payload.note.strip(),
            now,
            now,
        ),
    )
    row = conn.execute(
        "SELECT * FROM operating_expenses WHERE id = ?", (int(cursor.lastrowid),)
    ).fetchone()
    return _row_to_expense(row)


def update_expense(
    conn: sqlite3.Connection, exp_id: int, payload: OperatingExpenseUpdateInput
) -> OperatingExpenseResponse:
    existing = conn.execute(
        "SELECT * FROM operating_expenses WHERE id = ?", (exp_id,)
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Expense not found")

    now = utc_now_iso()
    conn.execute(
        """
        UPDATE operating_expenses
        SET expense_date = ?, category = ?, title = ?, amount = ?, note = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            payload.expense_date or existing["expense_date"],
            payload.category or existing["category"],
            payload.title if payload.title is not None else existing["title"],
            round(float(payload.amount), 2)
            if payload.amount is not None
            else float(existing["amount"]),
            payload.note.strip() if payload.note is not None else existing["note"],
            now,
            exp_id,
        ),
    )
    row = conn.execute(
        "SELECT * FROM operating_expenses WHERE id = ?", (exp_id,)
    ).fetchone()
    return _row_to_expense(row)


def delete_expense(conn: sqlite3.Connection, exp_id: int) -> None:
    existing = conn.execute(
        "SELECT id FROM operating_expenses WHERE id = ?", (exp_id,)
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Expense not found")
    conn.execute("DELETE FROM operating_expenses WHERE id = ?", (exp_id,))


def get_finance_summary(
    conn: sqlite3.Connection,
    date_from: str | None = None,
    date_to: str | None = None,
) -> FinanceSummaryResponse:
    today = date.today()
    d_from = (date_from or "").strip() or today.replace(day=1).isoformat()
    d_to = (date_to or "").strip() or today.isoformat()
    try:
        parsed_from = date.fromisoformat(d_from)
        parsed_to = date.fromisoformat(d_to)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (expected YYYY-MM-DD)")
    if parsed_from > parsed_to:
        raise HTTPException(status_code=400, detail="date_from must not be after date_to")
    d_from = parsed_from.isoformat()
    d_to = parsed_to.isoformat()

    rev_row = conn.execute(
        """
        SELECT COALESCE(SUM(cash_amount), 0) AS cash,
               COALESCE(SUM(card_amount), 0) AS card,
               COALESCE(SUM(total_amount), 0) AS total,
               COALESCE(SUM(receipts_count), 0) AS receipts
        FROM daily_revenues
        WHERE revenue_date >= ? AND revenue_date <= ?
        """,
        (d_from, d_to),
    ).fetchone()

    pos_row = conn.execute(
        """
        SELECT COALESCE(SUM(total_revenue), 0) AS rev,
               COALESCE(SUM(total_cogs), 0) AS cogs
        FROM sales_batches
        WHERE is_reversed = 0
          AND substr(occurred_at, 1, 10) >= ?
          AND substr(occurred_at, 1, 10) <= ?
        """,
        (d_from, d_to),
    ).fetchone()

    exp_rows = conn.execute(
        """
        SELECT category, COALESCE(SUM(amount), 0) AS total
        FROM operating_expenses
        WHERE expense_date >= ? AND expense_date <= ?
        GROUP BY category
        """,
        (d_from, d_to),
    ).fetchall()
    exp_by_cat = {r["category"]: round(float(r["total"] or 0.0), 2) for r in exp_rows}

    cash = round(float(rev_row["cash"] or 0.0), 2)
    card = round(float(rev_row["card"] or 0.0), 2)
    total_daily = round(float(rev_row["total"] or 0.0), 2)
    receipts = int(rev_row["receipts"] or 0)
    avg_receipt = round(total_daily / receipts, 2) if receipts > 0 else None

    exp_rec = exp_by_cat.get("recurring", 0.0)
    exp_pur = exp_by_cat.get("purchases", 0.0)
    exp_one = exp_by_cat.get("one_off", 0.0)
    total_exp = round(exp_rec + exp_pur + exp_one, 2)

    return FinanceSummaryResponse(
        date_from=d_from,
        date_to=d_to,
        cash_revenue=cash,
        card_revenue=card,
        total_daily_revenue=total_daily,
        total_receipts=receipts,
        avg_receipt=avg_receipt,
        pos_sales_revenue=round(float(pos_row["rev"] or 0.0), 2),
        pos_sales_cogs=round(float(pos_row["cogs"] or 0.0), 2),
        expenses_recurring=exp_rec,
        expenses_purchases=exp_pur,
        expenses_one_off=exp_one,
        total_expenses=total_exp,
        net_cashflow=round(total_daily - total_exp, 2),
    )
