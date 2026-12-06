"""校勘覆盖与缺页范围核验的关键业务测试。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["WORKBENCH_DB"] = os.path.join(os.path.dirname(__file__), "..", "runtime", "test-collation.sqlite3")
if os.path.exists(os.environ["WORKBENCH_DB"]):
    os.remove(os.environ["WORKBENCH_DB"])

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _post(path, values):
    resp = client.post(path, json={"values": values})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _clean_ledger_marks():
    """每个用例前把页级账本还原到种子事实，避免用例之间的运行期记录串扰。"""
    import json

    from app.collation_seed import LEDGER_SEED_ROWS
    from app.store import store

    with store.edit("collation_ledger"):
        rows = store.rows("collation_ledger")
        rows[:] = json.loads(json.dumps(LEDGER_SEED_ROWS, ensure_ascii=False))


def setup_function():
    _clean_ledger_marks()


def test_module_counts_unchanged_by_internal_ledger():
    resp = client.get("/api/health")
    assert resp.json()["modules"] == 20
    overview = client.get("/api/overview").json()
    assert len(overview["modules"]) == 20


def test_missing_range_keeps_three_reasons_separate():
    resp = _post("/api/scan_batch/3/missing-range/check", {"页范围": "1-8", "核对人": "何教授"})
    assert resp["ok"] is True
    receipt = resp["entry"]
    assert receipt["范围页数"] == 8
    assert receipt["实物缺页"] == [1, 2, 3]
    assert receipt["未扫描"] == [4, 8]
    assert receipt["图像不可辨"] == [5, 6, 7]
    assert receipt["可校勘页"] == []
    page3 = next(item for item in receipt["逐页核对"] if item["页号"] == 3)
    assert "实物缺页" in page3["原因明细"]


def test_empty_workbench_points_to_reasons_and_keeps_application():
    resp = client.get("/api/collation/workbench", params={"application_id": 401})
    data = resp.json()
    assert data["原申请"]["id"] == 401
    assert data["可校勘页"] == []
    assert data["空态"]["类型"] == "无可校勘页"
    assert data["原因分类"]["实物缺页"] == [1, 2, 3]
    assert data["原因分类"]["未扫描"] == [4, 8]
    assert data["原因分类"]["图像不可辨"] == [5, 6, 7]


def test_other_volume_same_page_not_counted():
    ledger = client.get("/api/collation/ledger", params={"book": "BK-0003", "volume": "甲"}).json()
    page3 = next(item for item in ledger["items"] if item["页号"] == 3)
    assert page3["册次"] == "甲"
    assert page3["可校勘"] is False
    receipt = _post("/api/scan_batch/3/missing-range/check", {"页范围": "1-8"})["entry"]
    assert 3 not in receipt["可校勘页"]
    # 乙册页 3 确有可辨图像，但甲册的覆盖回执依旧不能借用这一页。
    other = client.get("/api/collation/ledger", params={"book": "BK-0003", "volume": "乙"}).json()
    other_page3 = next(item for item in other["items"] if item["页号"] == 3)
    assert other_page3["可校勘"] is True
    resp = _post("/api/collation/applications/401/coverage", {"选中页": [3]})
    assert resp["entry"]["有效覆盖页"] == []
    assert resp["entry"]["未纳入页"][0]["原因"] == "实物缺页"


def test_example_counts_match_three_reason_buckets():
    ledger = client.get("/api/collation/ledger", params={"book": "BK-0003"}).json()["items"]
    physical = [p for p in ledger if p["实物状态"] == "实物缺失"]
    unscanned = [p for p in ledger if p["实物状态"] != "实物缺失"
                 and (p["扫描状态"] != "已扫描" or p["图像状态"] == "无图")]
    illegible = [p for p in ledger if p["实物状态"] != "实物缺失"
                 and p["扫描状态"] == "已扫描" and p["图像状态"] != "可辨"]
    assert len(physical) == 3
    assert len(unscanned) == 5
    assert len(illegible) == 6


def test_coverage_receipt_only_real_readable_pages():
    check = _post("/api/scan_batch/3/missing-range/check", {"页范围": "1-8"})
    assert check["entry"]["可校勘页"] == []
    resp = _post("/api/collation/applications/401/coverage", {"选中页": [1, 4, 5]})
    assert resp["ok"] is False
    assert resp["entry"]["有效覆盖页"] == []
    assert {item["页号"] for item in resp["entry"]["未纳入页"]} == {1, 4, 5}


def test_rescan_adds_readable_pages_and_single_receipt():
    submit = _post("/api/scan_batch/3/rescans", {"页号列表": [4, 8], "提交人": "王磊"})
    assert submit["ok"] is True
    rescan_id = submit["entry"]["id"]
    confirm = _post(f"/api/scan_batch/3/rescans/{rescan_id}/confirm", {"确认人": "王磊"})
    assert confirm["ok"] is True
    assert confirm["entry"]["实际补入页"] == [4, 8]
    assert confirm["entry"]["实际补入页数"] == 2
    again = _post(f"/api/scan_batch/3/rescans/{rescan_id}/confirm", {"确认人": "王磊"})
    assert again["entry"]["回执编号"] == confirm["entry"]["回执编号"]
    assert again["entry"]["实际补入页数"] == 2


def test_physical_missing_page_cannot_be_rescanned():
    submit = _post("/api/scan_batch/3/rescans", {"页号列表": [3]})
    rescan_id = submit["entry"]["id"]
    confirm = _post(f"/api/scan_batch/3/rescans/{rescan_id}/confirm", {"确认人": "王磊"})
    assert confirm["entry"]["实际补入页"] == []
    assert confirm["entry"]["无法补扫页"][0]["页号"] == 3
    ledger = client.get("/api/collation/ledger", params={"book": "BK-0003", "volume": "甲"}).json()
    page3 = next(item for item in ledger["items"] if item["页号"] == 3)
    assert page3["扫描状态"] == "未扫描"


def test_coverage_after_rescan_and_no_duplicate_valid_pages():
    submit = _post("/api/scan_batch/3/rescans", {"页号列表": [4, 8]})
    assert submit["ok"] is True
    _post(f"/api/scan_batch/3/rescans/{submit['entry']['id']}/confirm", {"确认人": "王磊"})
    first = _post("/api/collation/applications/401/coverage", {"选中页": [4, 8]})
    assert first["ok"] is True
    assert first["entry"]["有效覆盖页"] == [4, 8]
    # 同一次覆盖确认重复提交，仍只保留一张回执，页不重复纳入。
    second = _post("/api/collation/applications/401/coverage", {"选中页": [4, 8]})
    assert second["ok"] is True
    assert second["entry"]["回执编号"] == first["entry"]["回执编号"]
    assert second["entry"]["有效覆盖页"] == [4, 8]
    assert second["entry"]["本次新增有效页"] == [4, 8]
    workbench = client.get("/api/collation/workbench", params={"application_id": 401}).json()
    assert workbench["累计有效覆盖页"] == [4, 8]


def test_completed_collation_keeps_images_and_scope_after_rescan():
    before = client.get("/api/collation/ledger", params={"book": "BK-0001"}).json()
    assert before["total"] >= 3
    result = client.get("/api/collation/applications/301").json()
    assert result["status"] == "已完成"
    workbench = client.get("/api/collation/workbench", params={"application_id": 301}).json()
    completed = workbench["完成结果"][0]
    assert completed["实际校勘页"] == [1, 2, 3]
    assert completed["coverage_receipt_id"] == "FG-00302"
    assert completed["页图"]["1"] == "scan:BK-0001:全册:1"


def test_version_diff_confirm_requires_coverage_receipt():
    # 版本比对 1 与 BK-0003 甲册属于同一部书，但没有覆盖回执。
    resp = _post("/api/version_diff/1/collation-confirm",
                 {"application_id": 401, "实际校勘页": [4]})
    assert resp["ok"] is False
    assert "覆盖回执" in resp["message"]
    assert client.get("/api/version_diff/1").json()["status"] == "已确认"


def test_rescan_conflict_keeps_completed_pages_and_creates_follow_up():
    # 甲册先完成一页，再补扫新增页，验证完成事实与后续责任并存。
    _post("/api/collation/ledger/pages", {
        "pages": [{"古籍编号": "BK-0003", "册次": "甲", "页号": 4,
                   "实物状态": "在册", "扫描状态": "已扫描", "图像状态": "可辨"}]
    })
    coverage = _post("/api/collation/applications/401/coverage", {"选中页": [4]})
    assert coverage["ok"] is True
    done = _post("/api/version_diff/1/collation-confirm",
                 {"application_id": 401,
                  "coverage_receipt_id": coverage["entry"]["回执编号"],
                  "实际校勘页": [4], "校勘结论": "甲册第4页异文已复核"})
    assert done["ok"] is True, done
    assert done["entry"]["实际校勘页"] == [4]
    assert done["entry"]["页图"]["4"].startswith("scan:BK-0003:甲:4")

    submit = _post("/api/scan_batch/3/rescans", {"页号列表": [8]})
    confirm = _post(f"/api/scan_batch/3/rescans/{submit['entry']['id']}/confirm", {"确认人": "王磊"})
    assert confirm["ok"] is True
    workbench = client.get("/api/collation/workbench", params={"application_id": 401}).json()
    assert workbench["已实际校勘页"] == [4]
    assert 4 in workbench["完成结果"][0]["实际校勘页"]
    assert workbench["可继续办理页"] == [8]
    assert workbench["后续校勘责任"]
    assert workbench["原因分类"]["实物缺页"] == [1, 2, 3]
    # 补扫不得改写原完成事实。
    assert workbench["完成结果"][0]["实际校勘页"] == [4]


def test_claim_follow_up_task():
    task = client.get("/api/collation/tasks", params={"status": "待领取"}).json()
    if not task["items"]:
        return
    task_id = task["items"][0]["id"]
    resp = _post(f"/api/collation/tasks/{task_id}/claim", {"领取人": "刘研究员"})
    assert resp["ok"] is True
    assert resp["entry"]["status"] == "已领取"
