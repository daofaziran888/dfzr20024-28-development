"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import collation, cross_module, resource

# collation 的固定路径必须排在 resource 的动态 `/api/{module}` 之前。
ROUTERS = [cross_module, collation, resource]
