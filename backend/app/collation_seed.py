"""校勘页级账本的示例数据。

这一份数据不登记为对外业务模块：它只作为 `collation_ledger` 内部账本写入，
避免改变 20 个业务模块的总数，同时让扫描批、版本比对页有可核对的页级事实。

示例场景（按全书口径）：实物缺页 3 页、未扫描 5 页、图像不可辨 6 页。
- BK-0003 甲册第 1~8 页：第 1~3 页实物缺失，第 4、8 页未扫描，第 5~7 页
  图像不可辨；申请提交时没有一页可校勘，工作台进入空态并保留原申请；
- BK-0003 乙册：第 1、2、4 页未扫描，第 5~7 页图像不可辨，第 3 页有可辨
  图像，用来验证“甲册页 3 缺失”不能折算成乙册已扫描；
- BK-0001 已有一条按覆盖回执完成的校勘记录，保留实际用过的页图与覆盖范围。
- 甲册第 4、5、6、7、8 页正好是 5 页待补扫页：补扫确认后成为 5 页新可辨页。
"""
from __future__ import annotations

from typing import Any

_STAMP = "2026-09-01 09:00:00"


def _page(book: str, volume: str, number: int, *, physical: str = "在册",
          scan: str = "未扫描", image: str = "无图", page_id: int,
          image_path: str = "") -> dict[str, Any]:
    reason = "可校勘"
    readable = False
    detail = ""
    if physical == "实物缺失":
        reason, detail = "实物缺页", "实物页在原册中缺失，无可校勘原件"
    elif scan != "已扫描" or image == "无图":
        reason, detail = "未扫描", "尚未取得扫描图像，无图可校"
    elif image != "可辨":
        reason, detail = "图像不可辨", "已有扫描图像但文字无法辨认"
    else:
        reason, readable, detail = "可校勘", True, "图像可辨，可进入校勘"
    if physical == "实物缺失":
        image, image_path = "无图", ""
    return {
        "id": page_id, "kind": "page", "古籍编号": book, "册次": volume,
        "页号": number, "实物状态": physical, "扫描状态": scan, "图像状态": image,
        "页图": image_path or (f"scan:{book}:{volume}:{number}" if readable else ""),
        "原因类别": reason, "可校勘": readable, "原因说明": detail,
        "初次登记": _STAMP, "更新时间": _STAMP, "来源批次": None,
    }


def _completed_demo_pages() -> list[dict[str, Any]]:
    return [
        _page("BK-0001", "全册", number, scan="已扫描", image="可辨", page_id=200 + number)
        for number in (1, 2, 3)
    ]


def _scenario_pages() -> list[dict[str, Any]]:
    pages = []
    for number in (1, 2, 3):
        pages.append(_page("BK-0003", "甲", number, physical="实物缺失",
                           page_id=300 + number))
    pages.append(_page("BK-0003", "甲", 4, scan="未扫描", image="无图", page_id=304))
    for number in (5, 6, 7):
        pages.append(_page("BK-0003", "甲", number, scan="已扫描", image="不可辨",
                           page_id=300 + number))
    pages.append(_page("BK-0003", "甲", 8, scan="未扫描", image="无图", page_id=308))
    # 另一册：合计未扫描 3 页、图像不可辨 3 页，且第 3 页确有可辨图像。
    # 物理上同页号有图也不能被甲册借用。
    for number in (1, 2, 4):
        pages.append(_page("BK-0003", "乙", number, scan="未扫描", image="无图",
                           page_id=310 + number))
    pages.append(_page("BK-0003", "乙", 3, scan="已扫描", image="可辨", page_id=313))
    for number in (5, 6, 7):
        pages.append(_page("BK-0003", "乙", number, scan="已扫描", image="不可辨",
                           page_id=310 + number))
    return pages


def _seed_application(application_id: int, book: str, volume: str, start: int,
                      end: int, status: str, applicant: str,
                      readable: list[int], unreadable: dict[str, list[int]]) -> dict[str, Any]:
    return {
        "id": application_id, "kind": "application", "古籍编号": book,
        "册次": volume, "起页": start, "止页": end, "页范围": f"{start}-{end}",
        "申请人": applicant, "申请时间": "2026-09-01 09:10:00",
        "备注": "", "status": status, "原申请": True,
        "申请时可校勘页": readable, "申请时无法校勘": unreadable,
    }


def _seed_coverage(receipt_id: int, application_id: int, book: str, volume: str,
                   page_range: str, pages: list[int]) -> dict[str, Any]:
    receipt = {
        "回执类型": "校勘覆盖回执", "回执编号": f"FG-{receipt_id:05d}",
        "application_id": application_id, "古籍编号": book, "册次": volume,
        "覆盖范围": f"{book}·{volume}册 {page_range}",
        "确认人": "何教授", "确认时间": "2026-09-02 10:00:00",
        "有效覆盖页": pages, "有效覆盖页数": len(pages),
        "本次新增有效页": pages, "未纳入页": [],
        "页图": {str(n): f"scan:{book}:{volume}:{n}" for n in pages},
        "页状态快照": {str(n): {"实物状态": "在册", "扫描状态": "已扫描",
                               "图像状态": "可辨", "页图": f"scan:{book}:{volume}:{n}"}
                     for n in pages},
    }
    return {
        "id": receipt_id, "kind": "coverage_receipt", "application_id": application_id,
        "确认键": "seed", "回执编号": receipt["回执编号"], "回执": receipt,
    }


LEDGER_SEED_ROWS: list[dict[str, Any]] = [
    *_completed_demo_pages(),
    *_scenario_pages(),
    _seed_application(301, "BK-0001", "全册", 1, 3, "已完成", "刘研究员",
                      [1, 2, 3], {"实物缺页": [], "未扫描": [], "图像不可辨": []}),
    _seed_coverage(302, 301, "BK-0001", "全册", "1-3", [1, 2, 3]),
    {
        "id": 303, "kind": "collation_result", "application_id": 301,
        "coverage_receipt_id": "FG-00302", "version_diff_id": 2,
        "古籍编号": "BK-0001", "册次": "全册", "覆盖范围": "BK-0001·全册 1-3",
        "实际校勘页": [1, 2, 3], "实际校勘页数": 3,
        "页图": {str(n): f"scan:BK-0001:全册:{n}" for n in (1, 2, 3)},
        "校勘结论": "高丽藏本卷首序文异文已逐页复核，保留原页图与 1-3 页覆盖范围。",
        "校勘人": "刘研究员", "完成时间": "2026-09-02 11:00:00", "status": "已完成",
    },
    _seed_application(401, "BK-0003", "甲", 1, 8, "待办理", "校勘人员",
                      [], {"实物缺页": [1, 2, 3], "未扫描": [4, 8],
                           "图像不可辨": [5, 6, 7]}),
]
