"""版本比对领域服务：结论必须挂在真实可校勘的覆盖回执上，保留实际页图与覆盖范围。"""
from __future__ import annotations
from typing import Any

from app.services.base import BaseModuleService
from app.services.collation import collation_service
from app.store import store


class VersionDiffService(BaseModuleService):
    MODULE = "version_diff"
    ENTITY = "比对记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["古籍编号", "对照版本", "异文条数", "校勘结论", "比对日期", "校勘人", "备注"]
    REQUIRED_FIELDS = ["古籍编号", "对照版本", "校勘结论"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "提交确认": "待确认", "提交比对记录": "已确认", "撤回记录": "已撤回",
        "按覆盖回执确认校勘": "已确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(self, entry_id: int, action: str,
                   values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        # 这条动作要同时写页级账本和版本比对模块，不能包在外层事务里，
        # 因此放在 run_action 而不是 _run_action 中先分派。
        if action == "按覆盖回执确认校勘":
            return collation_service.confirm_collation_result(entry_id, values or {})
        return super().run_action(entry_id, action, values)

    def _run_action(self, entry_id: int, action: str,
                    values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "提交比对记录" and entry.get("校勘状态") != "已完成":
            # 版本比对页只能按真实覆盖回执确认实际校勘结论，不能空转过账。
            return None, "缺少实际校勘覆盖回执，请先在校勘工作台确认实际校勘页"
        return super()._run_action(entry_id, action)

    def confirm_collation(self, entry_id: int,
                          values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        return collation_service.confirm_collation_result(entry_id, values)
