# 古籍数字化修复管理平台

图书馆登记古籍、管理修复工序与扫描批次，追踪每册从入库到数字化的全流程。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 古籍登记 | `book` | 古籍 | 书名、著者、版本年代 |
| 修复工序 | `restore` | 修复单 | 古籍编号、损坏描述、修复方案 |
| 纸页检测 | `paper_test` | 检测记录 | 古籍编号、页号、纤维成分 |
| 扫描批次 | `scan_batch` | 扫描批 | 古籍编号、册次、扫描页数、分辨率 |
| 版本比对 | `version_diff` | 比对记录 | 古籍编号、对照版本、异文条数 |
| 库房管理 | `storage` | 库房位置 | 库房编号、架号、层号 |
| 调阅记录 | `lend` | 调阅单 | 古籍编号、调阅人、调阅目的 |
| 专家鉴定 | `expert` | 鉴定单 | 古籍编号、鉴定领域、指派专家 |
| 损坏报告 | `damage` | 损坏记录 | 古籍编号、损坏类型、发现日期 |
| 数字发布 | `publish` | 数字版本 | 古籍编号、文件大小、开放范围 |
| 编目扩展 | `catalog` | 编目条目 | 古籍编号、分类号、主题词 |
| 读者反馈 | `feedback` | 反馈记录 | 古籍编号、反馈内容、反馈人 |
| 经费项目 | `grant` | 项目档案 | 项目名称、经费来源、金额 |
| 展览策划 | `exhibit` | 展览活动 | 展览主题、展品数量、开展日期 |
| 保险登记 | `insurance` | 保险单 | 古籍编号、保险公司、保额 |
| 释读记录 | `transcript` | 释读稿 | 古籍编号、原文段落、释读结果 |
| 温湿度监控 | `temp_monitor` | 环境数据 | 库房编号、记录时间、温度 |
| 缩微拍摄 | `microfilm` | 缩微胶卷 | 古籍编号、胶卷编号、拍摄帧数 |
| 装帧修复 | `bind_repair` | 装帧记录 | 古籍编号、装帧类型、修复材料 |
| 应急方案 | `emergency` | 应急记录 | 方案名称、适用场景、演练日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 缺页范围与校勘覆盖

扫描批的“扫描页数”只是标称值，不能据此判断某一页能否校勘。页级事实保存在
内部账本 `collation_ledger`（不占对外 20 个业务模块），以
(`古籍编号`, `册次`, `页号`) 为唯一页标识，分别记录实物状态、扫描状态和图像状态：

- 原因互斥归类：实物缺页 > 未扫描 > 图像不可辨；实物缺失的页即使另一册同页号有图，
  也不会折算成该册已扫描。
- 缺页范围核对回执 `POST /api/scan_batch/{id}/missing-range/check` 分别列出三类页号与
  实际可校勘页。
- 校勘申请 `POST /api/collation/applications` 保留原申请；重复提交返回原申请。
- 校勘覆盖回执 `POST /api/collation/applications/{id}/coverage` 只纳入实际可辨页，
  同一页不重复计入；同一次确认重复提交只保留一张回执。
- 补扫 `POST /api/scan_batch/{id}/rescans` 与 `.../{rescan_id}/confirm` 每个补扫单只留
  一张确认回执，实物缺失页无法补扫成功。
- 校勘工作台 `GET /api/collation/workbench?application_id=` 在无可校勘页 / 无图 /
  辨认失败时给出空态与原因，并保留原申请；补扫成功后重新打开即可继续办理。
- 版本比对页 `POST /api/version_diff/{id}/collation-confirm`（或动作“按覆盖回执确认校勘”）
  按覆盖回执确认实际校勘结论，保留实际用过的页图与覆盖范围；完成事实不因后续补扫改变。
- 补扫新增的可校勘页转成 `GET /api/collation/tasks` 中可领取的后续校勘责任，
  原申请转为“待续办”，实物缺失页仍保持无法校勘。

前端在扫描批次与版本比对页提供“校勘覆盖”入口，打开同一个校勘工作台组件。
