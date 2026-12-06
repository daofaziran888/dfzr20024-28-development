"""扫描批次领域服务：标称页数与页级核对分开，关联古籍与缺页范围回执。"""
from __future__ import annotations
from typing import Any

from app.services.base import BaseModuleService
from app.services.collation import collation_service
from app.store import store


class ScanBatchService(BaseModuleService):
    MODULE = "scan_batch"
    ENTITY = "扫描批"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["古籍编号", "册次", "扫描页数", "分辨率", "文件格式", "扫描日期", "设备编号", "操作员"]
    REQUIRED_FIELDS = ["古籍编号", "扫描页数", "分辨率"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交扫描批": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def list_entries(self, **kwargs) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        # 扫描页数只是标称值；逐页实物/扫描/辨认情况从页级账本读取，
        # 避免把“页数”误当成“实际可校勘页数”。
        enriched = []
        for row in rows:
            item = dict(row)
            book = str(item.get("古籍编号") or "")
            volume = str(item.get("册次") or "全册")
            try:
                declared = int(str(item.get("扫描页数") or "0").strip() or 0)
            except ValueError:
                declared = 0
            ledger = [page for page in collation_service.page_rows()
                      if page.get("kind") == "page"
                      and str(page.get("古籍编号")) == book
                      and str(page.get("册次") or "全册") == volume]
            if declared:
                # 有页级账本时按账本核对标称范围，没有账本的页不算实际可校勘。
                ledger = [page for page in ledger if int(page.get("页号", 0)) <= declared]
            readable = sorted(int(page["页号"]) for page in ledger
                              if page.get("可校勘") and int(page.get("页号", 0)) <= declared)
            item["实际可校勘页"] = ", ".join(str(n) for n in readable) or "—"
            item["可校勘页数"] = len(readable)
            item["实物缺页数"] = sum(1 for page in ledger
                                  if page.get("实物状态") == "实物缺失")
            enriched.append(item)
        return enriched, total

    def batch_pages(self, batch_id: int) -> dict[str, Any] | None:
        batch = next((row for row in store.rows(self.MODULE)
                      if int(row.get("id", -1)) == int(batch_id)), None)
        if batch is None:
            return None
        book = str(batch.get("古籍编号") or "")
        volume = str(batch.get("册次") or "全册")
        pages = collation_service.ledger(book, volume)
        return {"batch": batch, "pages": pages}

    def check_missing_range(self, batch_id: int, page_range: Any,
                            checker: str = "") -> tuple[dict[str, Any] | None, str]:
        return collation_service.check_missing_range(batch_id, page_range, checker)
