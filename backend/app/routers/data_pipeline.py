"""Data ingestion endpoints (WF-07): upload -> staging -> admin approval. Tag: data."""
from __future__ import annotations

from fastapi.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.core.security import Principal, get_principal, require_admin, require_role
from app.services import ingestion

router = APIRouter()


class ApproveIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)
    min_quality_score: float | None = Field(default=None, ge=0, le=100)


class ReprocessIn(BaseModel):
    resume: bool = False
    reason: str | None = Field(default=None, max_length=500)


class RejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _err(exc: ingestion.IngestError) -> HTTPException:
    return HTTPException(exc.status, detail={"error": exc.message, **exc.extra})


@router.post("/data/upload", tags=["data"], status_code=201)
async def upload(file: UploadFile = File(...), source_name: str = Form("manual upload"), p: Principal = Depends(require_role("analyst"))):
    content = await file.read(ingestion.MAX_BYTES + 1)
    try:
        return await run_in_threadpool(ingestion.upload, content, file.filename or "upload", source_name, p.user_id)
    except ingestion.IngestError as exc:
        raise _err(exc) from exc


@router.get("/data/batches", tags=["data"])
def batches(status: str | None = Query(None, pattern="^(received|processing|awaiting_approval|approved|rejected|failed)$"),
            limit: int = Query(50, ge=1, le=200), _: Principal = Depends(get_principal)):
    return {"items": ingestion.list_batches(status, limit)}


@router.get("/data/batches/{batch_id}", tags=["data"])
def batch(batch_id: int, _: Principal = Depends(get_principal)):
    try:
        return ingestion.get_batch(batch_id)
    except ingestion.IngestError as exc:
        raise _err(exc) from exc


@router.post("/data/batches/{batch_id}/approve", tags=["data"])
def approve(batch_id: int, body: ApproveIn | None = None, p: Principal = Depends(require_admin)):
    body = body or ApproveIn()
    try:
        return ingestion.approve(batch_id, p.user_id, body.note, body.min_quality_score)
    except ingestion.IngestError as exc:
        raise _err(exc) from exc


@router.post("/data/batches/{batch_id}/reject", tags=["data"])
def reject(batch_id: int, body: RejectIn | None = None, p: Principal = Depends(require_admin)):
    try:
        return ingestion.reject(batch_id, p.user_id, (body or RejectIn()).reason)
    except ingestion.IngestError as exc:
        raise _err(exc) from exc


@router.post("/data/batches/{batch_id}/reprocess", tags=["data"])
def reprocess(batch_id: int, body: ReprocessIn | None = None, p: Principal = Depends(require_admin)):
    body = body or ReprocessIn()
    try:
        return ingestion.reprocess(batch_id, p.user_id, body.resume, body.reason)
    except ingestion.IngestError as exc:
        raise _err(exc) from exc


@router.get("/data/sources", tags=["data"])
def sources(_: Principal = Depends(get_principal)):
    return ingestion.sources()


@router.get("/data/quality", tags=["data"])
def quality(_: Principal = Depends(get_principal)):
    return ingestion.quality()
