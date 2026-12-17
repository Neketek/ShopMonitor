from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Path, Query, Response, UploadFile

from app.db import db_session
from app.schemas import (
    MAX_SQLITE_INT,
    ExcelImportPreviewResponse,
    PaginatedResponse,
    PosNameMappingResponse,
    PosNameMappingUpsert,
    PosRematchEntry,
    PosRematchRequest,
    SaleBatchCreateInput,
    SaleBatchResponse,
    SortDir,
)
from app.services import sales as sales_service

router = APIRouter(prefix="/api/sales", tags=["sales"])

MAX_EXCEL_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB


@router.post("/import/preview", response_model=ExcelImportPreviewResponse)
def preview_excel(
    file: UploadFile = File(...),
    date_from: str | None = Form(default=None),
    date_to: str | None = Form(default=None),
) -> ExcelImportPreviewResponse:
    content = file.file.read(MAX_EXCEL_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(content) > MAX_EXCEL_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Excel file exceeds 15 MB limit")
    filename = file.filename or "sales.xlsx"
    with db_session() as conn:
        return sales_service.preview_excel_import(
            conn,
            file_bytes=content,
            filename=filename,
            date_from=(date_from or "").strip() or None,
            date_to=(date_to or "").strip() or None,
        )


@router.post("/import/rematch", response_model=list[PosRematchEntry])
def rematch_pos_names(payload: PosRematchRequest) -> list[PosRematchEntry]:
    with db_session() as conn:
        return sales_service.rematch_pos_names(conn, payload.pos_names)


@router.get("/mappings", response_model=list[PosNameMappingResponse])
def list_mappings() -> list[PosNameMappingResponse]:
    with db_session() as conn:
        return sales_service.list_mappings(conn)


@router.get("/mappings/paged", response_model=PaginatedResponse[PosNameMappingResponse])
def list_mappings_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="pos_name"),
    sort_dir: SortDir = Query(default="asc"),
    search: str | None = Query(default=None),
) -> PaginatedResponse[PosNameMappingResponse]:
    with db_session() as conn:
        return sales_service.list_mappings_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
            search=search,
        )


@router.post("/mappings", response_model=PosNameMappingResponse)
def upsert_mapping(payload: PosNameMappingUpsert) -> PosNameMappingResponse:
    with db_session(write=True) as conn:
        return sales_service.upsert_mapping(conn, payload)


@router.delete("/mappings/{mapping_id}", status_code=204, response_class=Response)
def delete_mapping(mapping_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        sales_service.delete_mapping(conn, mapping_id)
    return Response(status_code=204)


@router.get("", response_model=list[SaleBatchResponse])
def list_sales(limit: int = Query(default=50, ge=1, le=200)) -> list[SaleBatchResponse]:
    with db_session() as conn:
        return sales_service.list_sales_batches(conn, limit=limit)


@router.get("/paged", response_model=PaginatedResponse[SaleBatchResponse])
def list_sales_paged(
    page: int = Query(default=1, ge=1, le=MAX_SQLITE_INT),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="occurred_at"),
    sort_dir: SortDir = Query(default="desc"),
) -> PaginatedResponse[SaleBatchResponse]:
    with db_session() as conn:
        return sales_service.list_sales_batches_paged(
            conn,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )


@router.get("/{batch_id}", response_model=SaleBatchResponse)
def get_sale(batch_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> SaleBatchResponse:
    with db_session() as conn:
        return sales_service.get_sales_batch(conn, batch_id)


@router.post("", response_model=SaleBatchResponse, status_code=201)
def create_sale(payload: SaleBatchCreateInput) -> SaleBatchResponse:
    with db_session(write=True) as conn:
        return sales_service.create_sales_batch(conn, payload)


@router.post("/{batch_id}/reverse", response_model=SaleBatchResponse)
def reverse_sale(batch_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> SaleBatchResponse:
    with db_session(write=True) as conn:
        return sales_service.reverse_sales_batch(conn, batch_id)
