"""校勘页级核验接口：缺页范围、覆盖回执、补扫重试与校勘工作台。

这些路径必须注册在通用资源路由 `/api/{module}` 之前，否则
`/api/collation/workbench` 会被动态模块路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult, EntryPayload
from app.services.collation import collation_service
from app.store import store

router = APIRouter(prefix="/api", tags=["校勘覆盖"])


def _result(payload: dict[str, Any] | None, message: str, ok: bool | None = None) -> ActionResult:
    return ActionResult(ok=payload is not None if ok is None else ok,
                        message=message, entry=payload)


@router.get("/collation/ledger")
def page_ledger(book: str | None = Query(default=None),
                volume: str | None = Query(default=None),
                page_range: str | None = Query(default=None)) -> dict[str, Any]:
    """页级账本：实物、扫描、图像三个维度分开返回。"""
    try:
        rows = collation_service.ledger(book, volume, page_range)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"items": rows, "total": len(rows)}


@router.post("/collation/ledger/pages")
def update_pages(payload: EntryPayload) -> ActionResult:
    pages = payload.values.get("pages") or payload.values.get("页列表") or []
    source = payload.values.get("来源批次") or payload.values.get("source")
    operator = str(payload.values.get("登记人") or payload.values.get("operator") or "")
    if not isinstance(pages, list) or not pages:
        return ActionResult(ok=False, message="请提供至少一页页级状态")
    updated, errors = collation_service.upsert_pages(pages, source=source, operator=operator)
    if errors and not updated:
        return ActionResult(ok=False, message="；".join(errors), entry=None)
    message = f"页级状态已登记 {len(updated)} 页"
    if errors:
        message += f"；{len(errors)} 条未登记：{'；'.join(errors)}"
    return ActionResult(ok=True, message=message,
                        entry={"pages": updated, "errors": errors})


@router.get("/collation/applications")
def list_applications() -> dict[str, Any]:
    items = collation_service.list_applications()
    return {"items": items, "total": len(items)}


@router.post("/collation/applications")
def create_application(payload: EntryPayload) -> ActionResult:
    entry, message = collation_service.create_application(payload.values)
    return _result(entry, message, ok=bool(entry and entry.get("id")))


@router.get("/collation/applications/{application_id}")
def get_application(application_id: int) -> dict[str, Any]:
    app = next((row for row in collation_service.list_applications()
                if int(row.get("id", -1)) == application_id), None)
    if app is None:
        raise HTTPException(status_code=404, detail=f"校勘申请 {application_id} 不存在")
    return app


@router.post("/collation/applications/{application_id}/coverage")
def confirm_coverage(application_id: int, payload: EntryPayload) -> ActionResult:
    receipt, message = collation_service.confirm_coverage(application_id, payload.values)
    return _result(receipt, message, ok=bool(receipt and receipt.get("有效覆盖页")))


@router.get("/collation/applications/{application_id}/coverage")
def get_coverage(application_id: int, receipt_id: str | None = Query(default=None)) -> dict[str, Any]:
    receipt = collation_service.latest_coverage(application_id, receipt_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail="没有校勘覆盖回执")
    return receipt


@router.get("/collation/workbench")
def collation_workbench(application_id: int | None = Query(default=None),
                        book: str | None = Query(default=None),
                        volume: str | None = Query(default=None)) -> dict[str, Any]:
    return collation_service.workbench(application_id, book, volume)


@router.get("/collation/tasks")
def list_tasks(status: str | None = Query(default=None)) -> dict[str, Any]:
    items = collation_service.list_tasks(status)
    return {"items": items, "total": len(items)}


@router.post("/collation/tasks/{task_id}/claim")
def claim_task(task_id: int, payload: EntryPayload) -> ActionResult:
    task, message = collation_service.claim_task(task_id, payload.values)
    return _result(task, message)


# ---------- 扫描批上的缺页核对与补扫 ----------

@router.get("/scan_batch/{batch_id}/page-ledger")
def batch_page_ledger(batch_id: int) -> dict[str, Any]:
    batch = next((row for row in store.rows("scan_batch")
                  if int(row.get("id", -1)) == batch_id), None)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"扫描批 {batch_id} 不存在")
    book = str(batch.get("古籍编号") or "")
    volume = str(batch.get("册次") or "全册")
    items = collation_service.ledger(book, volume)
    return {"扫描批": batch_id, "标称扫描页数": batch.get("扫描页数"),
            "实际页级记录": len(items), "items": items}


@router.post("/scan_batch/{batch_id}/missing-range/check")
def check_missing_range(batch_id: int, payload: EntryPayload) -> ActionResult:
    values = payload.values
    page_range = values.get("页范围") or values.get("page_range") or values.get("range")
    checker = str(values.get("核对人") or values.get("checker") or "")
    receipt, message = collation_service.check_missing_range(batch_id, page_range, checker)
    return _result(receipt, message)


@router.get("/scan_batch/{batch_id}/rescans")
def list_rescans(batch_id: int) -> dict[str, Any]:
    items = [row for row in collation_service.rescan_rows()
             if int(row.get("扫描批", -1)) == batch_id]
    return {"items": items, "total": len(items)}


@router.post("/scan_batch/{batch_id}/rescans")
def submit_rescan(batch_id: int, payload: EntryPayload) -> ActionResult:
    entry, message = collation_service.submit_rescan(batch_id, payload.values)
    return _result(entry, message)


@router.post("/scan_batch/{batch_id}/rescans/{rescan_id}/confirm")
def confirm_rescan(batch_id: int, rescan_id: int, payload: EntryPayload) -> ActionResult:
    receipt, message = collation_service.confirm_rescan(batch_id, rescan_id, payload.values)
    return _result(receipt, message, ok=bool(receipt))


# ---------- 版本比对页按覆盖回执确认校勘结论 ----------

@router.post("/version_diff/{entry_id}/collation-confirm")
def confirm_collation(entry_id: int, payload: EntryPayload) -> ActionResult:
    entry, message = collation_service.confirm_collation_result(entry_id, payload.values)
    return _result(entry, message, ok=bool(entry))
