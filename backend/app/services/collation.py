"""校勘页级账本：缺页范围核对、校勘覆盖回执、补扫重试与校勘结论。

扫描批原有的“扫描页数”只是标称页数，无法区分一页为什么不具备校勘条件。
本服务把“实物状态 / 扫描状态 / 图像状态”拆成三个独立维度，以
(`古籍编号`, `册次`, `页号`) 为唯一页标识记录；同一页号出现在另一册时绝不
互相折算。这样实物缺页、未扫描、图像不可辨可以各自留痕，只有三个维度都满足
“在册 + 已扫描 + 可辨”的页才会进入校勘覆盖回执。

账本、申请、回执、完成结果和后续责任都放在内部模块
`collation_ledger`，不占用对外 20 个业务模块的位置。
"""
from __future__ import annotations

from datetime import datetime
import hashlib
from typing import Any, Iterable

from app.store import store

LEDGER = "collation_ledger"

REASON_PHYSICAL = "实物缺页"
REASON_UNSCANNED = "未扫描"
REASON_ILLEGIBLE = "图像不可辨"
REASON_READABLE = "可校勘"

_PHYSICAL_ALIASES = {
    "实物缺失": "实物缺失", "缺失": "实物缺失", "缺页": "实物缺失",
    "实物缺页": "实物缺失", "无实物": "实物缺失",
    "在册": "在册", "存在": "在册", "正常": "在册", "有实物": "在册",
}
_SCAN_ALIASES = {
    "未扫描": "未扫描", "未扫": "未扫描", "无图": "未扫描", "尚未扫描": "未扫描",
    "已扫描": "已扫描", "已扫": "已扫描", "有图": "已扫描",
}
_IMAGE_ALIASES = {
    "不可辨": "不可辨", "图像不可辨": "不可辨", "辨认失败": "不可辨",
    "不可识别": "不可辨", "无法辨认": "不可辨",
    "可辨": "可辨", "可识别": "可辨", "清晰": "可辨", "正常": "可辨",
    "无图": "无图", "": "无图",
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def page_number(value: Any) -> int:
    text = _norm(value).replace("第", "").replace("页", "")
    if not text.isdigit():
        raise ValueError(f"页号 '{value}' 不是有效页数")
    number = int(text)
    if number <= 0:
        raise ValueError(f"页号 {number} 必须为正整数")
    return number


def volume_of(value: Any) -> str:
    return _norm(value) or "全册"


def page_key(book: str, volume: str, number: Any) -> tuple[str, str, int]:
    """页的唯一标识必须带册次，绝不能用页码跨册互相折算。"""
    return (_norm(book), volume_of(volume), page_number(number))


def parse_page_range(spec: Any) -> tuple[int, int]:
    """解析“1-8 / 1,3,5-8 / 第3页”形式的页范围，返回闭区间。"""
    text = _norm(spec)
    if not text:
        raise ValueError("缺少页范围")
    text = (text.replace("第", "").replace("页", "")
            .replace("－", "-").replace("—", "-").replace("–", "-")
            .replace("～", "-").replace("~", "-")
            .replace("，", ",").replace("、", ",").strip())
    pieces = [piece.strip() for piece in text.split(",") if piece.strip()]
    if not pieces:
        raise ValueError("缺少页范围")
    lows: list[int] = []
    highs: list[int] = []
    for piece in pieces:
        if "-" in piece:
            start, end = piece.split("-", 1)
            low, high = page_number(start), page_number(end)
        else:
            low = high = page_number(piece)
        if low > high:
            raise ValueError(f"页范围 {piece} 起页大于止页")
        lows.append(low)
        highs.append(high)
    return min(lows), max(highs)


def _range_text(start: int, end: int) -> str:
    return f"{start}-{end}"


def _status(value: Any, aliases: dict[str, str], fallback: str) -> str:
    text = _norm(value)
    return aliases.get(text, fallback)


def _key_of(row: dict[str, Any]) -> tuple[str, str, int]:
    return (str(row.get("古籍编号", "")), volume_of(row.get("册次")),
            int(row.get("页号", 0)))


def _page_reason(row: dict[str, Any]) -> tuple[str, bool, str]:
    """返回 (原因类别, 是否可校勘, 说明)。实物缺失优先，其次未扫描，再次辨认。"""
    if row.get("实物状态") == "实物缺失":
        return REASON_PHYSICAL, False, "实物页在原册中缺失，无可校勘原件"
    if row.get("扫描状态") != "已扫描" or row.get("图像状态") == "无图":
        return REASON_UNSCANNED, False, "尚未取得扫描图像，无图可校"
    if row.get("图像状态") != "可辨":
        return REASON_ILLEGIBLE, False, "已有扫描图像但文字无法辨认"
    return REASON_READABLE, True, "图像可辨，可进入校勘"


def _reason_details(row: dict[str, Any]) -> list[str]:
    """逐页列出所有适用的缺证原因；主原因按实物 > 未扫描 > 不可辨互斥归类。

    实物缺失的页既没有原件也没有扫描图，因此同时标出“未扫描”；但它在
    缺页范围回执里只进“实物缺页”一个桶，不与“未扫描”重复计数。
    """
    details: list[str] = []
    if row.get("实物状态") == "实物缺失":
        details.append(REASON_PHYSICAL)
    if row.get("扫描状态") != "已扫描" or row.get("图像状态") == "无图":
        details.append(REASON_UNSCANNED)
    if row.get("扫描状态") == "已扫描" and row.get("图像状态") != "可辨":
        details.append(REASON_ILLEGIBLE)
    return details or [REASON_READABLE]


def _fingerprint(*parts: Any) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def _unique_pages(values: Iterable[Any]) -> list[int]:
    seen: set[int] = set()
    numbers: list[int] = []
    for value in values:
        number = page_number(value)
        if number not in seen:
            seen.add(number)
            numbers.append(number)
    return sorted(numbers)


class CollationService:
    """页级核对、覆盖与校勘完成。所有写操作都经过 store.edit 串行化。"""

    # ---------- 基础账本 ----------

    @staticmethod
    def _rows() -> list[dict[str, Any]]:
        return store.rows(LEDGER)

    def page_rows(self) -> list[dict[str, Any]]:
        """只返回页级记录，供其他服务统计实物缺失与可校勘页。"""
        return [row for row in self._rows() if row.get("kind") == "page"]

    @staticmethod
    def _next_id(rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def ledger(self, book: str | None = None, volume: str | None = None,
               page_range: str | None = None) -> list[dict[str, Any]]:
        rows = [row for row in self._rows() if row.get("kind") == "page"]
        if book:
            rows = [row for row in rows if str(row.get("古籍编号")) == _norm(book)]
        if volume:
            wanted = volume_of(volume)
            rows = [row for row in rows if volume_of(row.get("册次")) == wanted]
        if page_range:
            start, end = parse_page_range(page_range)
            rows = [row for row in rows if start <= int(row.get("页号", 0)) <= end]
        return sorted(rows, key=lambda row: (volume_of(row.get("册次")), int(row.get("页号", 0))))

    def page_state(self, book: str, volume: str, number: int) -> dict[str, Any]:
        key = (str(book), volume_of(volume), int(number))
        for row in self._rows():
            if row.get("kind") == "page" and _key_of(row) == key:
                return row
        # 没有页级账本的页一律按“未扫描”处理，不会凭空获得图像。
        return {
            "kind": "page", "古籍编号": str(book), "册次": volume_of(volume),
            "页号": int(number), "实物状态": "在册", "扫描状态": "未扫描",
            "图像状态": "无图", "来源批次": None, "页图": "", "更新时间": "",
        }

    def upsert_pages(self, pages: Iterable[dict[str, Any]], source: Any = None,
                     operator: str = "") -> tuple[list[dict[str, Any]], list[str]]:
        """逐页登记/更新三个独立状态。只传入部分字段时合并，不清空已有判断。"""
        errors: list[str] = []
        updated: list[dict[str, Any]] = []
        with store.edit(LEDGER):
            rows = self._rows()
            for raw in pages:
                if not isinstance(raw, dict):
                    errors.append("页记录必须是对象")
                    continue
                book = _norm(raw.get("古籍编号") or raw.get("book"))
                volume = volume_of(raw.get("册次") or raw.get("volume"))
                try:
                    number = page_number(raw.get("页号") or raw.get("page"))
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
                if not book:
                    errors.append("页记录缺少古籍编号")
                    continue

                reason_shorthand = _norm(raw.get("原因"))
                physical_value = raw.get("实物状态")
                scan_value = raw.get("扫描状态")
                image_value = raw.get("图像状态")
                if reason_shorthand == REASON_PHYSICAL:
                    physical_value = "实物缺失"
                elif reason_shorthand == REASON_UNSCANNED:
                    scan_value, image_value = "未扫描", "无图"
                elif reason_shorthand == REASON_ILLEGIBLE:
                    scan_value, image_value = "已扫描", "不可辨"
                elif reason_shorthand == REASON_READABLE:
                    physical_value, scan_value, image_value = "在册", "已扫描", "可辨"

                existing = next((row for row in rows
                                 if row.get("kind") == "page" and _key_of(row) == (book, volume, number)),
                                None)
                if existing is None:
                    existing = {
                        "id": self._next_id(rows), "kind": "page", "古籍编号": book,
                        "册次": volume, "页号": number, "实物状态": "在册",
                        "扫描状态": "未扫描", "图像状态": "无图", "页图": "",
                        "初次登记": _now(), "更新时间": _now(), "来源批次": source,
                    }
                    rows.append(existing)

                if physical_value is not None:
                    existing["实物状态"] = _status(physical_value, _PHYSICAL_ALIASES, "在册")
                if scan_value is not None:
                    existing["扫描状态"] = _status(scan_value, _SCAN_ALIASES, "未扫描")
                if image_value is not None:
                    existing["图像状态"] = _status(image_value, _IMAGE_ALIASES, "无图")
                if raw.get("页图") is not None:
                    existing["页图"] = _norm(raw.get("页图"))
                if raw.get("不可辨原因") is not None:
                    existing["不可辨原因"] = _norm(raw.get("不可辨原因"))
                if raw.get("备注") is not None:
                    existing["备注"] = _norm(raw.get("备注"))
                if source is not None:
                    existing["来源批次"] = source
                if operator:
                    existing["登记人"] = operator

                # 实物缺失是硬约束：没有原件就不可能通过补扫变成“已扫描有图”。
                if existing["实物状态"] == "实物缺失":
                    existing["扫描状态"] = "未扫描"
                    existing["图像状态"] = "无图"
                    existing["页图"] = ""
                elif existing["扫描状态"] != "已扫描":
                    existing["图像状态"] = "无图"
                elif existing["图像状态"] == "无图":
                    existing["图像状态"] = "不可辨"

                if not existing.get("页图") and existing["实物状态"] != "实物缺失" \
                        and existing["扫描状态"] == "已扫描" and existing["图像状态"] == "可辨":
                    existing["页图"] = f"scan:{book}:{volume}:{number}"

                existing["更新时间"] = _now()
                reason, readable, detail = _page_reason(existing)
                existing["原因类别"] = reason
                existing["可校勘"] = readable
                existing["原因说明"] = detail
                updated.append(existing)
        return updated, errors

    # ---------- 缺页范围核对 ----------

    def _range_snapshot(self, book: str, volume: str, start: int, end: int) -> dict[str, Any]:
        pages = [self.page_state(book, volume, number) for number in range(start, end + 1)]
        readable: list[int] = []
        physical: list[int] = []
        unscanned: list[int] = []
        illegible: list[int] = []
        details: list[dict[str, Any]] = []
        for page in pages:
            reason, can_collate, explanation = _page_reason(page)
            if can_collate:
                readable.append(page["页号"])
            elif reason == REASON_PHYSICAL:
                physical.append(page["页号"])
            elif reason == REASON_UNSCANNED:
                unscanned.append(page["页号"])
            else:
                illegible.append(page["页号"])
            details.append({
                "页号": page["页号"],
                "原因": reason,
                "原因明细": _reason_details(page),
                "可校勘": can_collate,
                "说明": explanation,
                "页图": page.get("页图") or "",
                "实物状态": page.get("实物状态"),
                "扫描状态": page.get("扫描状态"),
                "图像状态": page.get("图像状态"),
            })
        return {
            "古籍编号": _norm(book), "册次": volume_of(volume),
            "页范围": _range_text(start, end),
            "起页": start, "止页": end, "范围页数": len(pages),
            "可校勘页": readable, "可校勘页数": len(readable),
            "实物缺页": physical, "实物缺页数": len(physical),
            "未扫描": unscanned, "未扫描页数": len(unscanned),
            "图像不可辨": illegible, "图像不可辨页数": len(illegible),
            "逐页核对": details,
        }

    def check_missing_range(self, batch_id: int, page_range: Any,
                            checker: str = "") -> tuple[dict[str, Any] | None, str]:
        batch = next((row for row in store.rows("scan_batch")
                      if int(row.get("id", -1)) == int(batch_id)), None)
        if batch is None:
            return None, f"扫描批 {batch_id} 不存在"
        if batch.get("status") not in ("待确认", "已确认"):
            return None, "扫描批尚未提交确认，不能核对缺页范围"
        book = _norm(batch.get("古籍编号"))
        volume = volume_of(batch.get("册次"))
        try:
            start, end = parse_page_range(page_range)
        except ValueError as exc:
            return None, str(exc)
        snapshot = self._range_snapshot(book, volume, start, end)
        receipt = {
            "回执类型": "缺页范围核对回执",
            "回执编号": "",
            "扫描批": int(batch_id),
            "古籍编号": book,
            "册次": volume,
            "页范围": snapshot["页范围"],
            "核对人": _norm(checker) or "校勘人员",
            "核对时间": _now(),
            **snapshot,
        }
        with store.edit(LEDGER):
            rows = self._rows()
            receipt_id = self._next_id(rows)
            receipt["回执编号"] = f"QY-{receipt_id:05d}"
            rows.append({
                "id": receipt_id, "kind": "check_receipt",
                "回执编号": receipt["回执编号"],
                "扫描批": int(batch_id), "古籍编号": book, "册次": volume,
                "页范围": snapshot["页范围"], "核对人": receipt["核对人"],
                "核对时间": receipt["核对时间"], "回执": snapshot,
            })
        return receipt, "缺页范围核对完成"

    # ---------- 校勘申请 ----------

    def _applications(self) -> list[dict[str, Any]]:
        return [row for row in self._rows() if row.get("kind") == "application"]

    def _application(self, application_id: int) -> dict[str, Any] | None:
        return next((row for row in self._applications()
                     if int(row.get("id", -1)) == int(application_id)), None)

    def create_application(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        book = _norm(values.get("古籍编号") or values.get("book"))
        volume = volume_of(values.get("册次") or values.get("volume"))
        page_range = values.get("页范围") or values.get("range")
        if not book:
            return None, "校勘申请缺少古籍编号"
        try:
            start, end = parse_page_range(page_range)
        except ValueError as exc:
            return None, str(exc)
        applicant = _norm(values.get("申请人") or values.get("applicant")) or "校勘人员"
        snapshot = self._range_snapshot(book, volume, start, end)
        with store.edit(LEDGER):
            rows = self._rows()
            existing = next((row for row in rows
                             if row.get("kind") == "application"
                             and str(row.get("古籍编号")) == book
                             and volume_of(row.get("册次")) == volume
                             and int(row.get("起页", 0)) == start
                             and int(row.get("止页", 0)) == end
                             and row.get("status") not in ("已完成", "已撤回")), None)
            if existing is not None:
                # 原申请必须保留：重复提交不能产生第二份、也不能重置已办部分。
                return existing, "原校勘申请已保留，可继续在原申请上办理"
            application_id = self._next_id(rows)
            application = {
                "id": application_id, "kind": "application",
                "古籍编号": book, "册次": volume,
                "起页": start, "止页": end, "页范围": _range_text(start, end),
                "申请人": applicant, "申请时间": _now(),
                "备注": _norm(values.get("备注")),
                "status": "待办理", "原申请": True,
                "申请时可校勘页": snapshot["可校勘页"],
                "申请时无法校勘": {
                    REASON_PHYSICAL: snapshot["实物缺页"],
                    REASON_UNSCANNED: snapshot["未扫描"],
                    REASON_ILLEGIBLE: snapshot["图像不可辨"],
                },
            }
            rows.append(application)
        return application, "校勘申请已登记，原申请待办理"

    def list_applications(self) -> list[dict[str, Any]]:
        return sorted(self._applications(), key=lambda row: int(row.get("id", 0)))

    # ---------- 校勘覆盖回执 ----------

    def _coverage_receipts(self, application_id: int) -> list[dict[str, Any]]:
        return [row for row in self._rows()
                if row.get("kind") == "coverage_receipt"
                and int(row.get("application_id", -1)) == int(application_id)]

    def confirm_coverage(self, application_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        application = self._application(application_id)
        if application is None:
            return None, f"校勘申请 {application_id} 不存在"
        raw_pages = values.get("选中页") or values.get("页号列表") or values.get("pages")
        book, volume = str(application["古籍编号"]), volume_of(application["册次"])
        start, end = int(application["起页"]), int(application["止页"])
        if raw_pages:
            try:
                selected = _unique_pages(raw_pages)
            except ValueError as exc:
                return None, str(exc)
            outside = [number for number in selected if number < start or number > end]
            if outside:
                return None, f"页号 {outside} 超出原申请范围 {application['页范围']}"
        else:
            selected = list(range(start, end + 1))
        # 以页级账本作为唯一事实来源：同一页只出现一次，且只认实际可辨页。
        selected = sorted(set(selected))
        readable: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for number in selected:
            page = self.page_state(book, volume, number)
            reason, can_collate, explanation = _page_reason(page)
            if can_collate:
                readable.append(page)
            else:
                rejected.append({"页号": number, "原因": reason, "说明": explanation,
                                 "原因明细": _reason_details(page)})
        # 同一次覆盖确认用同一确认键，只保留一张回执；重复调用不再生成新回执。
        fingerprint = _fingerprint(application_id, ",".join(str(n) for n in selected))
        existing = next((row for row in self._coverage_receipts(application_id)
                         if row.get("确认键") == fingerprint), None)
        if existing is not None:
            return existing.get("回执"), "同一次校勘覆盖确认已有回执，本次不重复纳入页"

        prior_pages: set[int] = set()
        for receipt in self._coverage_receipts(application_id):
            prior_pages.update(int(n) for n in receipt.get("有效覆盖页", []))
        new_pages = [int(page["页号"]) for page in readable if int(page["页号"]) not in prior_pages]
        read_pages = sorted({int(page["页号"]) for page in readable})
        with store.edit(LEDGER):
            rows = self._rows()
            receipt_id = self._next_id(rows)
            receipt_no = f"FG-{receipt_id:05d}"
            receipt = {
                "回执类型": "校勘覆盖回执",
                "回执编号": receipt_no,
                "application_id": int(application_id),
                "古籍编号": book, "册次": volume,
                "覆盖范围": f"{book}·{volume}册 {application['页范围']}",
                "确认人": _norm(values.get("确认人")) or "校勘人员",
                "确认时间": _now(),
                "有效覆盖页": read_pages,
                "有效覆盖页数": len(read_pages),
                "本次新增有效页": new_pages,
                "未纳入页": rejected,
                "页图": {str(page["页号"]): page.get("页图") or "" for page in readable},
                "页状态快照": {
                    str(page["页号"]): {
                        "实物状态": page.get("实物状态"),
                        "扫描状态": page.get("扫描状态"),
                        "图像状态": page.get("图像状态"),
                        "页图": page.get("页图") or "",
                    } for page in readable
                },
            }
            rows.append({
                "id": receipt_id, "kind": "coverage_receipt",
                "application_id": int(application_id), "确认键": fingerprint,
                "回执编号": receipt_no, "回执": receipt,
                "有效覆盖页": read_pages, "本次新增有效页": new_pages,
            })
            application["status"] = "办理中" if read_pages else application.get("status", "待办理")
            application["最近覆盖确认时间"] = receipt["确认时间"]
        if not read_pages:
            return receipt, "覆盖确认完成，但没有实际可校勘页；缺证原因已保留在原申请中"
        return receipt, f"校勘覆盖回执已生成，有效覆盖 {len(read_pages)} 页"

    def latest_coverage(self, application_id: int,
                        receipt_id: Any = None) -> dict[str, Any] | None:
        receipts = self._coverage_receipts(application_id)
        if receipt_id:
            wanted = _norm(receipt_id)
            for row in receipts:
                if row.get("回执编号") == wanted:
                    return row.get("回执") or row
            if wanted.isdigit():
                for row in receipts:
                    if int(row.get("id", -1)) == int(wanted):
                        return row.get("回执") or row
            return None
        if not receipts:
            return None
        return max(receipts, key=lambda row: int(row.get("id", 0))).get("回执")

    # ---------- 补扫 ----------

    def _rescan_rows(self) -> list[dict[str, Any]]:
        return [row for row in self._rows() if row.get("kind") == "rescan"]

    def rescan_rows(self) -> list[dict[str, Any]]:
        return self._rescan_rows()

    def submit_rescan(self, batch_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        batch = next((row for row in store.rows("scan_batch")
                      if int(row.get("id", -1)) == int(batch_id)), None)
        if batch is None:
            return None, f"扫描批 {batch_id} 不存在"
        if batch.get("status") not in ("待确认", "已确认"):
            return None, "扫描批尚未提交确认，不能提交补扫"
        raw_pages = values.get("页号列表") or values.get("补扫页") or values.get("pages")
        try:
            pages = _unique_pages(raw_pages)
        except ValueError as exc:
            return None, str(exc)
        if not pages:
            return None, "请选择至少一页补扫"
        book = _norm(batch.get("古籍编号"))
        volume = volume_of(batch.get("册次"))
        submitter = _norm(values.get("提交人") or values.get("operator")) or "扫描员"
        fingerprint = _fingerprint(batch_id, ",".join(str(n) for n in pages))
        with store.edit(LEDGER):
            rows = self._rows()
            existing = next((row for row in rows
                             if row.get("kind") == "rescan"
                             and int(row.get("扫描批", -1)) == int(batch_id)
                             and row.get("页号列表") == pages), None)
            if existing is not None:
                # 同一批同一页组件的重试只保留一张补扫单/回执。
                if existing.get("status") == "已确认":
                    return existing.get("回执"), "同一次补扫已有确认回执，本次不重复补入"
                return existing, "同一次补扫已提交，等待扫描员确认"
            rescan_id = self._next_id(rows)
            rescan = {
                "id": rescan_id, "kind": "rescan", "扫描批": int(batch_id),
                "古籍编号": book, "册次": volume, "页号列表": pages,
                "提交人": submitter, "提交时间": _now(), "确认人": "",
                "确认时间": "", "status": "待确认", "确认键": fingerprint,
                "回执": None,
            }
            rows.append(rescan)
        return rescan, "补扫已提交，待确认"

    def confirm_rescan(self, batch_id: int, rescan_id: int,
                       values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(LEDGER):
            rows = self._rows()
            rescan = next((row for row in rows
                           if row.get("kind") == "rescan"
                           and int(row.get("id", -1)) == int(rescan_id)
                           and int(row.get("扫描批", -1)) == int(batch_id)), None)
            if rescan is None:
                return None, f"补扫单 {rescan_id} 不存在"
            if rescan.get("status") == "已确认":
                return rescan.get("回执"), "同一次补扫已有确认回执，本次不重复补入"

            book = str(rescan["古籍编号"])
            volume = volume_of(rescan["册次"])
            added: list[dict[str, Any]] = []
            failed: list[dict[str, Any]] = []
            pages = [int(n) for n in rescan.get("页号列表", [])]
            for number in pages:
                existing = next((row for row in rows
                                 if row.get("kind") == "page"
                                 and _key_of(row) == (book, volume, number)), None)
                if existing is None:
                    existing = {
                        "id": self._next_id(rows), "kind": "page", "古籍编号": book,
                        "册次": volume, "页号": number, "实物状态": "在册",
                        "扫描状态": "未扫描", "图像状态": "无图", "页图": "",
                        "初次登记": _now(), "更新时间": _now(),
                    }
                    rows.append(existing)
                if existing.get("实物状态") == "实物缺失":
                    # 实物缺失不能被“补扫”凭空变成有图，也不能计入已扫描。
                    failed.append({"页号": number, "原因": REASON_PHYSICAL,
                                   "说明": "实物页缺失，补扫无法产生该页图像"})
                    continue
                existing["扫描状态"] = "已扫描"
                existing["图像状态"] = "可辨"
                existing["页图"] = f"rescan:{batch_id}:{book}:{volume}:{number}"
                existing["来源批次"] = int(batch_id)
                existing["更新时间"] = _now()
                reason, can_collate, _ = _page_reason(existing)
                existing["原因类别"] = reason
                existing["可校勘"] = can_collate
                existing["原因说明"] = "补扫后图像可辨，可继续校勘"
                added.append({"页号": number, "页图": existing["页图"]})

            receipt = {
                "回执类型": "补扫确认回执",
                "回执编号": f"BS-{int(rescan_id):05d}",
                "补扫单": int(rescan_id),
                "扫描批": int(batch_id),
                "古籍编号": book, "册次": volume,
                "补扫页": pages,
                "实际补入页": [item["页号"] for item in added],
                "实际补入页数": len(added),
                "无法补扫页": failed,
                "确认人": _norm(values.get("确认人")) or "扫描员",
                "确认时间": _now(),
            }
            rescan["status"] = "已确认"
            rescan["确认人"] = receipt["确认人"]
            rescan["确认时间"] = receipt["确认时间"]
            rescan["回执"] = receipt
            rescan["实际补入页"] = receipt["实际补入页"]
            rescan["无法补扫页"] = failed

            # 补扫与已完成校勘发生冲突时：补扫只增加可校勘页，绝不改写完成记录；
            # 同时把新页转成可领取的后续责任，原申请继续保持待续办。
            follow_up: list[dict[str, Any]] = []
            for application in [row for row in rows
                                if row.get("kind") == "application"
                                and str(row.get("古籍编号")) == book
                                and volume_of(row.get("册次")) == volume
                                and row.get("status") != "已撤回"]:
                start, end = int(application.get("起页", 0)), int(application.get("止页", 0))
                touched = [item["页号"] for item in added if start <= item["页号"] <= end]
                if not touched:
                    continue
                completed_pages = self._completed_pages(application, rows)
                remaining = self._remaining_readable(application, rows, completed_pages)
                if completed_pages and remaining:
                    application["status"] = "待续办"
                    application["补扫新增可校勘页"] = sorted(set(
                        list(application.get("补扫新增可校勘页", [])) + touched))
                    follow_up.append(self._ensure_task(application, remaining, rows,
                                                       "补扫新增可校勘页"))
                elif not completed_pages:
                    application["status"] = "待办理"
            for task in follow_up:
                if task not in rows:
                    rows.append(task)
        message = f"补扫已确认，实际补入 {len(added)} 页"
        if failed:
            message += f"，{len(failed)} 页因实物缺失无法补扫"
        return rescan.get("回执"), message

    def _completed_pages(self, application: dict[str, Any],
                         rows: list[dict[str, Any]]) -> set[int]:
        pages: set[int] = set()
        for result in rows:
            if result.get("kind") == "collation_result" \
                    and int(result.get("application_id", -1)) == int(application.get("id", -2)):
                pages.update(int(n) for n in result.get("实际校勘页", []))
        return pages

    def _remaining_readable(self, application: dict[str, Any],
                            rows: list[dict[str, Any]],
                            completed_pages: set[int]) -> list[int]:
        book, volume = str(application["古籍编号"]), volume_of(application["册次"])
        start, end = int(application["起页"]), int(application["止页"])
        remaining: list[int] = []
        for number in range(start, end + 1):
            if number in completed_pages:
                continue
            page = next((row for row in rows if row.get("kind") == "page"
                         and _key_of(row) == (book, volume, number)), None)
            if page is None:
                continue
            reason, can_collate, _ = _page_reason(page)
            if can_collate:
                remaining.append(number)
        return remaining

    def _ensure_task(self, application: dict[str, Any], pages: list[int],
                     rows: list[dict[str, Any]], source: str) -> dict[str, Any]:
        existing = next((row for row in rows
                         if row.get("kind") == "task"
                         and int(row.get("application_id", -1)) == int(application.get("id", -2))
                         and row.get("status") in ("待领取", "已领取")), None)
        if existing is not None:
            merged = sorted(set(int(n) for n in existing.get("页号列表", [])) | set(pages))
            existing["页号列表"] = merged
            existing["页数"] = len(merged)
            existing["来源"] = source
            existing["更新时间"] = _now()
            return existing
        task = {
            "id": self._next_id(rows), "kind": "task",
            "application_id": int(application.get("id")),
            "古籍编号": application.get("古籍编号"),
            "册次": application.get("册次"),
            "页号列表": sorted(set(pages)), "页数": len(set(pages)),
            "来源": source, "status": "待领取", "领取人": "",
            "创建时间": _now(), "更新时间": _now(),
        }
        return task

    # ---------- 版本比对页：按覆盖回执确认实际校勘结论 ----------

    def confirm_collation_result(self, version_diff_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        version_row = next((row for row in store.rows("version_diff")
                            if int(row.get("id", -1)) == int(version_diff_id)), None)
        if version_row is None:
            return None, f"版本比对记录 {version_diff_id} 不存在"
        raw_application = values.get("application_id") or values.get("校勘申请")
        try:
            application_id = int(raw_application)
        except (TypeError, ValueError):
            return None, "缺少校勘申请编号"
        application = self._application(application_id)
        if application is None:
            return None, f"校勘申请 {application_id} 不存在"
        if str(version_row.get("古籍编号")) != str(application.get("古籍编号")):
            return None, "版本比对记录与校勘申请的古籍编号不一致"
        coverage = self.latest_coverage(application_id,
                                        values.get("coverage_receipt_id") or values.get("覆盖回执"))
        if coverage is None:
            return None, "没有实际确认的校勘覆盖回执，不能确认校勘结论"
        covered = [int(n) for n in coverage.get("有效覆盖页", [])]
        if not covered:
            return None, "覆盖回执没有实际可校勘页，不能确认校勘结论"
        raw_used = values.get("实际校勘页") or values.get("used_pages") or covered
        try:
            used_pages = _unique_pages(raw_used)
        except ValueError as exc:
            return None, str(exc)
        outside = [number for number in used_pages if number not in covered]
        if outside:
            return None, (f"页号 {outside} 不在校勘覆盖回执 {coverage['回执编号']} "
                          "的有效覆盖范围内")

        existing = next((row for row in self._rows()
                         if row.get("kind") == "collation_result"
                         and int(row.get("version_diff_id", -1)) == int(version_diff_id)), None)
        if existing is not None:
            # 已完成事实不可被补扫或第二次确认覆盖；保留首次快照。
            return existing, "校勘结论已完成，原完成事实与页图保留"

        # 只在覆盖回执快照上取页图，不读取补扫后的新状态。
        page_images = {str(n): (coverage.get("页图", {}) or {}).get(str(n), "")
                       for n in used_pages}
        conclusion = _norm(values.get("校勘结论")) or _norm(version_row.get("校勘结论"))
        with store.edit(LEDGER):
            rows = self._rows()
            result_id = self._next_id(rows)
            result = {
                "id": result_id, "kind": "collation_result",
                "version_diff_id": int(version_diff_id),
                "application_id": int(application_id),
                "coverage_receipt_id": coverage.get("回执编号"),
                "古籍编号": application.get("古籍编号"),
                "册次": application.get("册次"),
                "覆盖范围": coverage.get("覆盖范围"),
                "实际校勘页": used_pages, "实际校勘页数": len(used_pages),
                "页图": page_images,
                "校勘结论": conclusion,
                "校勘人": _norm(values.get("校勘人")) or _norm(version_row.get("校勘人")),
                "完成时间": _now(), "status": "已完成",
            }
            rows.append(result)
            application_row = next((row for row in rows
                                    if row.get("kind") == "application"
                                    and int(row.get("id", -1)) == int(application_id)), None)
            if application_row is not None:
                completed = self._completed_pages(application_row, rows)
                remaining = self._remaining_readable(application_row, rows, completed)
                if remaining:
                    application_row["status"] = "待续办"
                    task = self._ensure_task(application_row, remaining, rows,
                                             "校勘完成后的可继续办理页")
                    if task not in rows:
                        rows.append(task)
                else:
                    application_row["status"] = "已完成"
                application_row["最近完成时间"] = result["完成时间"]

        # 版本比对记录保留原对照信息，同时写入实际覆盖与页图快照。
        with store.edit("version_diff"):
            row = next((item for item in store.rows("version_diff")
                        if int(item.get("id", -1)) == int(version_diff_id)), None)
            if row is not None:
                row["status"] = "已确认"
                row["pending"] = False
                row["校勘结论"] = conclusion
                if values.get("校勘人"):
                    row["校勘人"] = _norm(values.get("校勘人"))
                row["校勘覆盖回执"] = coverage.get("回执编号")
                row["覆盖范围"] = coverage.get("覆盖范围")
                row["实际校勘页"] = used_pages
                row["实际校勘页数"] = len(used_pages)
                row["实际页图"] = page_images
                row["校勘状态"] = "已完成"
                row["校勘完成时间"] = result["完成时间"]
        return result, f"已按覆盖回执 {coverage.get('回执编号')} 确认 {len(used_pages)} 页校勘结论"

    # ---------- 校勘工作台 ----------

    def workbench(self, application_id: int | None = None,
                  book: str | None = None, volume: str | None = None) -> dict[str, Any]:
        application = self._application(application_id) if application_id else None
        if application is None and book:
            applications = [row for row in self._applications()
                            if str(row.get("古籍编号")) == _norm(book)
                            and (not volume or volume_of(row.get("册次")) == volume_of(volume))]
            application = applications[-1] if applications else None
        if application is None:
            return {
                "原申请": None, "可校勘页": [], "可继续办理页": [], "无法校勘页": [],
                "原因分类": {REASON_PHYSICAL: [], REASON_UNSCANNED: [], REASON_ILLEGIBLE: []},
                "空态": {"类型": "无校勘申请", "说明": "请先登记或选择校勘申请，原申请不会被替代。"},
                "覆盖回执": [], "累计有效覆盖页": [], "完成结果": [], "已实际校勘页": [],
                "待办": [], "后续校勘责任": [], "页级账本": [],
            }

        book, volume = str(application["古籍编号"]), volume_of(application["册次"])
        start, end = int(application["起页"]), int(application["止页"])
        snapshot = self._range_snapshot(book, volume, start, end)
        rows = self._rows()
        coverage = self._coverage_receipts(int(application["id"]))
        results = [row for row in rows if row.get("kind") == "collation_result"
                   and int(row.get("application_id", -1)) == int(application["id"])]
        tasks = [row for row in rows if row.get("kind") == "task"
                 and int(row.get("application_id", -1)) == int(application["id"])]
        completed_pages: set[int] = set()
        for result in results:
            completed_pages.update(int(n) for n in result.get("实际校勘页", []))
        remaining = [n for n in snapshot["可校勘页"] if n not in completed_pages]

        reasons = {
            REASON_PHYSICAL: snapshot["实物缺页"],
            REASON_UNSCANNED: snapshot["未扫描"],
            REASON_ILLEGIBLE: snapshot["图像不可辨"],
        }
        unreadable = [item for item in snapshot["逐页核对"] if not item["可校勘"]]
        empty = None
        if not snapshot["可校勘页"]:
            empty = {
                "类型": "无可校勘页",
                "原因分类": reasons,
                "说明": ("原申请已保留，下列页分别因实物缺失、未扫描或图像不可辨无法进入校勘；"
                         "图像补扫成功后可重新打开本工作台办理。"),
            }
        elif not remaining and not tasks:
            empty = {
                "类型": "暂无待办理页",
                "原因分类": reasons,
                "说明": "申请范围内实际可辨页均已办理，缺失/无图/不可辨页仍按原因保留。",
            }

        return {
            "原申请": application,
            "申请状态": application.get("status"),
            "可校勘页": snapshot["可校勘页"],
            "可校勘页数": len(snapshot["可校勘页"]),
            "可继续办理页": remaining,
            "可继续办理页数": len(remaining),
            "无法校勘页": unreadable,
            "无法校勘页数": len(unreadable),
            "原因分类": reasons,
            "空态": empty,
            "覆盖回执": coverage,
            "累计有效覆盖页": sorted({int(n) for receipt in coverage
                                   for n in receipt.get("有效覆盖页", [])}),
            "完成结果": results,
            "已实际校勘页": sorted(completed_pages),
            "待办": tasks,
            "后续校勘责任": [task for task in tasks if task.get("status") == "待领取"],
            "页级账本": snapshot["逐页核对"],
        }

    def list_tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        tasks = [row for row in self._rows() if row.get("kind") == "task"]
        if status:
            tasks = [row for row in tasks if row.get("status") == status]
        return sorted(tasks, key=lambda row: int(row.get("id", 0)))

    def claim_task(self, task_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        claimer = _norm(values.get("领取人")) or "校勘人员"
        with store.edit(LEDGER):
            task = next((row for row in self._rows() if row.get("kind") == "task"
                         and int(row.get("id", -1)) == int(task_id)), None)
            if task is None:
                return None, f"后续校勘责任 {task_id} 不存在"
            if task.get("status") == "已完成":
                return None, "该后续校勘责任已完成，不能重复领取"
            if task.get("status") == "待领取":
                task["status"] = "已领取"
                task["领取人"] = claimer
                task["领取时间"] = _now()
            return task, "后续校勘责任已领取，可继续办理原申请可校勘页"


collation_service = CollationService()
