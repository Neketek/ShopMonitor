from __future__ import annotations

import io
import math
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from openpyxl import load_workbook

from app.schemas import MAX_SAFE_FLOAT, MAX_SAFE_QTY

MAX_EXCEL_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB zip-bomb guard
MAX_EXCEL_ROWS = 50_000
MAX_EXCEL_OUTPUT_LINES = 2_000
MAX_EXCEL_FISCAL_IDS = 20_000
MAX_POS_NAME_LEN = 200

EXCEL_EPOCH = datetime(1899, 12, 30)
_CURRENCY_STRIP_RE = re.compile(
    r"(?:^(?:[$₴€£¥]|usd|uah|eur|gbp|грн\.?)+|(?:[$₴€£¥]|usd|uah|eur|gbp|грн\.?)+$)",
    re.IGNORECASE,
)
_WORD_COUNT_RE = re.compile(r"(?<![a-zа-яіїєґ])count(?![a-zа-яіїєґ])")
_DISCOUNT_HEADER_RE = re.compile(r"discount|знижк|скидк|account", re.IGNORECASE)
_UNIT_COST_HEADER_RE = re.compile(r"unit\s*cost|cost\s*price|собіварт|себест", re.IGNORECASE)

SUMMARY_LABELS = {
    "разом",
    "всього",
    "підсумок",
    "итого",
    "всего",
    "итог",
    "total",
    "subtotal",
    "grand total",
    "sum",
}

_SUMMARY_PREFIXES = (
    "разом ",
    "всього ",
    "підсумок ",
    "итого ",
    "всего ",
    "total ",
    "grand total",
    "subtotal",
)


def _is_summary_label(name: str) -> bool:
    cleaned = name.strip().lower().rstrip(":. -—–")
    if not cleaned:
        return True
    if cleaned in SUMMARY_LABELS:
        return True
    return any(cleaned.startswith(p) for p in _SUMMARY_PREFIXES)


@dataclass
class RawAggregatedSale:
    pos_name: str
    quantity: float
    unit_price: float
    line_total: float


@dataclass
class ParsedExcelResult:
    format_detected: str  # "ua_prro" | "generic"
    total_rows_read: int
    skipped_rows: int
    date_min: str | None
    date_max: str | None
    available_dates: list[str]
    receipt_count: int
    fiscal_receipt_ids: list[str]
    rows: list[RawAggregatedSale]
    refund_rows_skipped: int = 0


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        return num if (math.isfinite(num) and abs(num) <= MAX_SAFE_FLOAT) else None
    text = str(val).strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", "").replace("'", "")
    if not text:
        return None
    # Preserve leading sign around prefix currency symbols (e.g. "-$5.00" or "$-5.00")
    sign = ""
    if text[0] in ("+", "-"):
        sign = text[0]
        text = text[1:]
    text = _CURRENCY_STRIP_RE.sub("", text).strip()
    if text and text[0] in ("+", "-") and not sign:
        sign = text[0]
        text = text[1:]
    text = _CURRENCY_STRIP_RE.sub("", text).strip()
    if not text:
        return None
    if "," in text and "." in text:
        # European (1.234,50) vs US/UK (1,234.50)
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    elif "," in text:
        text = text.replace(",", "") if text.count(",") > 1 else text.replace(",", ".")
    elif text.count(".") > 1:
        text = text.replace(".", "")
    try:
        num = float(sign + text)
    except ValueError:
        return None
    return num if (math.isfinite(num) and abs(num) <= MAX_SAFE_FLOAT) else None


def _to_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _to_fiscal_str(val: Any) -> str:
    if val is None or isinstance(val, bool):
        return ""
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if math.isfinite(val) and val.is_integer():
            return str(int(val))
        return ""
    text = str(val).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        return text[:-2]
    return text[:120]


def _clamp_safe_iso_date(iso_str: str | None) -> str | None:
    if not iso_str:
        return None
    try:
        parsed = date.fromisoformat(iso_str)
    except ValueError:
        return None
    if parsed.year < 1971 or parsed.year > 2998:
        return None
    return parsed.isoformat()


def _parse_excel_serial(serial: float) -> str | None:
    if not math.isfinite(serial):
        return None
    # Handle 8-digit integer dates like 20260501 before treating as Excel serial days
    if float(serial).is_integer():
        int_val = int(serial)
        if 19000101 <= int_val <= 29991231:
            try:
                return datetime.strptime(str(int_val), "%Y%m%d").date().isoformat()
            except ValueError:
                pass
    # Valid Excel serial dates (1954-10 to 2173-10)
    if 20000 < serial < 100000:
        try:
            return (EXCEL_EPOCH + timedelta(days=serial)).date().isoformat()
        except (ValueError, OverflowError):
            return None
    return None


def _parse_excel_date(val: Any) -> str | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return _parse_excel_serial(float(val))
    text = str(val).strip()
    if not text:
        return None
    # Try float encoded as string (common in XML/PRRO exports)
    try:
        serial = float(text)
        parsed_serial = _parse_excel_serial(serial)
        if parsed_serial:
            return parsed_serial
    except ValueError:
        pass
    # Try standard ISO datetime / date (supports 'T' separator, fractional seconds, Z/offsets)
    iso_candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    if len(iso_candidate) >= 10 and iso_candidate[4] == "-" and iso_candidate[7] == "-":
        try:
            return datetime.fromisoformat(iso_candidate).date().isoformat()
        except ValueError:
            pass
    for fmt in (
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
        "%d/%m/%Y",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
    ):
        try:
            return datetime.strptime(text[:19], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _is_truthy_flag(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return math.isfinite(val) and val != 0
    text = str(val).strip().lower()
    if text in ("", "0", "0.0", "0,0", "false", "f", "no", "n", "ні", "нет", "-", "—", "none", "null", "nan", "н/д"):
        return False
    try:
        num = float(text.replace(",", "."))
        return math.isfinite(num) and num != 0.0
    except ValueError:
        return True


def _ensure_consistent_unit_price(qty: float, unit_price: float, line_total: float) -> float:
    """Keep unit_price consistent with sales.py's line_total <= qty * unit_price tolerance."""
    out_price = round(unit_price, 6)
    expected_total = round(qty * out_price, 2)
    tolerance = max(0.05, 0.02 * max(expected_total, 1.0))
    if line_total > expected_total + tolerance and qty > 0:
        out_price = round(line_total / qty, 6)
        recalc_expected = round(qty * out_price, 2)
        recalc_tol = max(0.05, 0.02 * max(recalc_expected, 1.0))
        if line_total > recalc_expected + recalc_tol:
            out_price = line_total / qty
    return out_price


def _parse_ua_prro(
    rows_iter: list[tuple[Any, ...]],
    header_map: dict[str, int],
    date_from: str | None,
    date_to: str | None,
) -> ParsedExcelResult:
    idx_doc_type = header_map.get("documenttype")
    idx_sub_type = header_map.get("documentsubtype")
    idx_revoked = header_map.get("revoked")
    idx_storned = header_map.get("storned")
    idx_date = header_map.get("orderdatetime")
    idx_fiscal = header_map.get("numfiscal")
    idx_name = header_map["warename"]
    idx_amount = header_map["amount"]
    idx_price = header_map["price"]
    idx_cost = header_map.get("cost")

    total_read = 0
    skipped = 0
    refund_skipped = 0
    available_dates_set: set[str] = set()
    fiscal_ids: set[str] = set()

    # Aggregate by (WareName, Price) to preserve distinct price tiers
    agg_qty: dict[tuple[str, float], float] = defaultdict(float)
    agg_total: dict[tuple[str, float], float] = defaultdict(float)
    canonical_name: dict[tuple[str, float], str] = {}

    for row in rows_iter:
        if not any(cell is not None and str(cell).strip() != "" for cell in row):
            continue
        total_read += 1

        doc_type = _to_str(row[idx_doc_type]) if idx_doc_type is not None and idx_doc_type < len(row) else "SaleGoods"
        sub_type = _to_str(row[idx_sub_type]) if idx_sub_type is not None and idx_sub_type < len(row) else "CheckGoods"
        revoked = row[idx_revoked] if idx_revoked is not None and idx_revoked < len(row) else 0
        storned = row[idx_storned] if idx_storned is not None and idx_storned < len(row) else 0

        if doc_type != "SaleGoods" or sub_type != "CheckGoods":
            skipped += 1
            if "return" in doc_type.lower() or "return" in sub_type.lower():
                refund_skipped += 1
            continue
        if _is_truthy_flag(revoked) or _is_truthy_flag(storned):
            skipped += 1
            continue

        ware_name = _to_str(row[idx_name])[:MAX_POS_NAME_LEN] if idx_name < len(row) else ""
        qty = _to_float(row[idx_amount]) if idx_amount < len(row) else None
        price = _to_float(row[idx_price]) if idx_price < len(row) else None
        cost = _to_float(row[idx_cost]) if idx_cost is not None and idx_cost < len(row) else None

        if (qty is not None and qty < 0) or (cost is not None and cost < 0):
            skipped += 1
            refund_skipped += 1
            continue
        if not ware_name or qty is None or qty <= 0 or price is None or price < 0:
            skipped += 1
            continue

        raw_date = _parse_excel_date(row[idx_date]) if idx_date is not None and idx_date < len(row) else None
        row_date = _clamp_safe_iso_date(raw_date)
        if row_date:
            available_dates_set.add(row_date)
            if date_from and row_date < date_from:
                skipped += 1
                continue
            if date_to and row_date > date_to:
                skipped += 1
                continue
        elif date_from or date_to:
            # Do not let rows with missing/unparseable dates bypass an active date range filter
            skipped += 1
            continue

        if idx_fiscal is not None and idx_fiscal < len(row):
            nf = _to_fiscal_str(row[idx_fiscal])
            if nf:
                fiscal_ids.add(nf)
                if len(fiscal_ids) > MAX_EXCEL_FISCAL_IDS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Excel file exceeds maximum unique fiscal receipts ({MAX_EXCEL_FISCAL_IDS})",
                    )

        line_cost = cost if cost is not None else round(qty * price, 4)
        if not math.isfinite(line_cost) or abs(line_cost) > MAX_SAFE_FLOAT:
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric values")
        # Group by effective unit price so discounted vs full-price tiers stay distinct and consistent
        eff_price = round(line_cost / qty, 6) if qty > 0 else round(price, 6)
        if not math.isfinite(eff_price) or eff_price < 0 or eff_price > MAX_SAFE_FLOAT:
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric values")
        key = (ware_name.lower(), eff_price)
        canonical_name.setdefault(key, ware_name)
        agg_qty[key] += qty
        agg_total[key] += line_cost
        if (
            not math.isfinite(agg_qty[key])
            or abs(agg_qty[key]) > MAX_SAFE_QTY
            or not math.isfinite(agg_total[key])
            or abs(agg_total[key]) > MAX_SAFE_FLOAT
        ):
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric totals")

    available_dates = sorted(available_dates_set)
    rows_out: list[RawAggregatedSale] = []
    for key in sorted(agg_qty.keys(), key=lambda k: (-agg_qty[k], k[0], k[1])):
        rounded_qty = round(agg_qty[key], 4)
        if rounded_qty <= 0:
            continue
        out_total = round(agg_total[key], 2)
        out_price = _ensure_consistent_unit_price(rounded_qty, key[1], out_total)
        if not math.isfinite(out_price) or out_price > MAX_SAFE_FLOAT or rounded_qty > MAX_SAFE_QTY:
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric values")
        rows_out.append(
            RawAggregatedSale(
                pos_name=canonical_name[key],
                quantity=rounded_qty,
                unit_price=out_price,
                line_total=out_total,
            )
        )
        if len(rows_out) > MAX_EXCEL_OUTPUT_LINES:
            raise HTTPException(
                status_code=400,
                detail=f"Excel file exceeds maximum aggregated line items ({MAX_EXCEL_OUTPUT_LINES})",
            )

    return ParsedExcelResult(
        format_detected="ua_prro",
        total_rows_read=total_read,
        skipped_rows=skipped,
        refund_rows_skipped=refund_skipped,
        date_min=available_dates[0] if available_dates else None,
        date_max=available_dates[-1] if available_dates else None,
        available_dates=available_dates,
        receipt_count=len(fiscal_ids),
        fiscal_receipt_ids=sorted(fiscal_ids),
        rows=rows_out,
    )


def _find_generic_columns(header_row: tuple[Any, ...]) -> dict[str, int] | None:
    normalized = [_to_str(c).lower() for c in header_row]
    name_idx = qty_idx = price_idx = total_idx = None

    for i, text in enumerate(normalized):
        if not text:
            continue
        if _DISCOUNT_HEADER_RE.search(text) or _UNIT_COST_HEADER_RE.search(text):
            continue
        # Check specific numeric columns before generic "item"/"product" substrings; bind "amount" to total (not qty)
        if price_idx is None and any(k in text for k in ("ціна", "цена", "price")):
            price_idx = i
        elif qty_idx is None and (
            any(k in text for k in ("кількість", "к-сть", "кол-во", "qty", "quantity"))
            or _WORD_COUNT_RE.search(text) is not None
        ):
            qty_idx = i
        elif total_idx is None and any(
            k in text
            for k in (
                "сума",
                "сумма",
                "разом",
                "всього",
                "итого",
                "всего",
                "total",
                "amount",
                "cost",
                "виторг",
                "revenue",
            )
        ):
            total_idx = i
        elif name_idx is None and any(
            k in text for k in ("найменування", "назва", "товар", "позиція", "name", "product", "item", "ware")
        ):
            name_idx = i

    if name_idx is not None and qty_idx is not None:
        return {
            "name": name_idx,
            "qty": qty_idx,
            "price": price_idx if price_idx is not None else -1,
            "total": total_idx if total_idx is not None else -1,
        }
    return None


def _parse_generic(all_rows: list[tuple[Any, ...]]) -> ParsedExcelResult:
    col_map: dict[str, int] | None = None
    data_start = 0

    for idx, row in enumerate(all_rows[:15]):
        found = _find_generic_columns(row)
        if found:
            col_map = found
            data_start = idx + 1
            break

    if col_map is None:
        # Positional fallback: col 0=Name, col 1=Qty, col 2=Price, col 3=Total
        col_map = {"name": 0, "qty": 1, "price": 2, "total": 3}
        data_start = 0

    total_read = 0
    skipped = 0
    refund_skipped = 0
    rows_out: list[RawAggregatedSale] = []

    for row in all_rows[data_start:]:
        if not any(cell is not None and str(cell).strip() != "" for cell in row):
            continue
        total_read += 1

        name = _to_str(row[col_map["name"]])[:MAX_POS_NAME_LEN] if col_map["name"] < len(row) else ""
        if not name or _is_summary_label(name):
            skipped += 1
            continue

        qty = _to_float(row[col_map["qty"]]) if col_map["qty"] < len(row) else None
        raw_price_cell = row[col_map["price"]] if 0 <= col_map["price"] < len(row) else None
        raw_total_cell = row[col_map["total"]] if 0 <= col_map["total"] < len(row) else None
        price = _to_float(raw_price_cell)
        total = _to_float(raw_total_cell)

        if qty is not None and qty < 0:
            skipped += 1
            refund_skipped += 1
            continue
        if qty is None or qty <= 0 or round(qty, 4) <= 0:
            skipped += 1
            continue
        if round(qty, 4) > MAX_SAFE_QTY:
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric values")
        # Skip negative price/total refund rows instead of clamping them into $0 sales
        if (price is not None and price < 0) or (total is not None and total < 0):
            skipped += 1
            refund_skipped += 1
            continue
        # Do not silently turn unparseable non-empty price/total text into $0 revenue
        has_raw_price = raw_price_cell is not None and str(raw_price_cell).strip() != ""
        has_raw_total = raw_total_cell is not None and str(raw_total_cell).strip() != ""
        if price is None and total is None and (has_raw_price or has_raw_total):
            skipped += 1
            continue

        rounded_qty = round(qty, 4)
        if price is None and total is not None:
            price = round(total / rounded_qty, 6)
        elif price is None:
            price = 0.0

        if total is None:
            total = round(rounded_qty * price, 2)

        if (
            not math.isfinite(price)
            or price > MAX_SAFE_FLOAT
            or not math.isfinite(total)
            or abs(total) > MAX_SAFE_FLOAT
        ):
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric values")

        out_total = round(total, 2)
        out_price = _ensure_consistent_unit_price(rounded_qty, price, out_total)
        if not math.isfinite(out_price) or out_price > MAX_SAFE_FLOAT:
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric values")
        rows_out.append(
            RawAggregatedSale(
                pos_name=name,
                quantity=rounded_qty,
                unit_price=out_price,
                line_total=out_total,
            )
        )
        if len(rows_out) > MAX_EXCEL_OUTPUT_LINES:
            raise HTTPException(
                status_code=400,
                detail=f"Excel file exceeds maximum allowed line items ({MAX_EXCEL_OUTPUT_LINES})",
            )

    return ParsedExcelResult(
        format_detected="generic",
        total_rows_read=total_read,
        skipped_rows=skipped,
        refund_rows_skipped=refund_skipped,
        date_min=None,
        date_max=None,
        available_dates=[],
        receipt_count=0,
        fiscal_receipt_ids=[],
        rows=rows_out,
    )


def parse_sales_excel(
    file_bytes: bytes,
    date_from: str | None = None,
    date_to: str | None = None,
) -> ParsedExcelResult:
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_EXCEL_UNCOMPRESSED_BYTES:
                    raise HTTPException(
                        status_code=400,
                        detail="Excel file exceeds maximum allowed uncompressed size",
                    )
    except HTTPException:
        raise
    except zipfile.BadZipFile as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not read Excel file (.xlsx expected): {exc}",
        ) from exc

    try:
        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        try:
            ws = wb["Transactions"] if "Transactions" in wb.sheetnames else wb.active
            if ws is None:
                raise HTTPException(status_code=400, detail="Excel file contains no worksheets")
            all_rows: list[tuple[Any, ...]] = []
            for row_num, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if row_num > MAX_EXCEL_ROWS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Excel file exceeds maximum allowed row count ({MAX_EXCEL_ROWS})",
                    )
                all_rows.append(row)
        finally:
            wb.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not read Excel file (.xlsx expected): {exc}",
        ) from exc

    if not all_rows:
        raise HTTPException(status_code=400, detail="Excel file is empty")

    # Detect UA Tax Office PRRO format by checking first 5 rows for WareName + Amount + Price
    for idx, row in enumerate(all_rows[:5]):
        header_map = {
            _to_str(cell).lower(): col_i for col_i, cell in enumerate(row) if cell is not None and _to_str(cell)
        }
        if {"warename", "amount", "price"}.issubset(header_map.keys()):
            return _parse_ua_prro(all_rows[idx + 1 :], header_map, date_from, date_to)

    return _parse_generic(all_rows)
