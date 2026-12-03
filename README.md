# 案例归因台

本地文本分类模型根据标注案例判断问题归属类别，展示判断依据，并将低置信度预测交给人工复核。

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
| 案例登记 | `case` | 案例 | 案例描述、收集渠道、收件日期 |
| 分类树 | `category` | 类别 | 类别名称、父级类别、判定说明 |
| 标注样本 | `annotation` | 标注样本 | 案例编号、标注类别、标注人员 |
| 模型版本 | `model` | 模型版本 | 版本号、训练日期、训练样本数 |
| 预测结果 | `prediction` | 预测结果 | 案例编号、预测类别、置信度 |
| 置信度规则 | `confidence` | 置信度规则 | 规则名称、最低阈值、适用类别 |
| 人工复核 | `review` | 人工复核 | 预测编号、复核人员、复核意见 |
| 纠错反馈 | `feedback` | 纠错反馈 | 预测编号、错误说明、正确类别 |
| 性能指标 | `metric` | 性能指标 | 指标名称、当前值、基线值 |
| 实体提取 | `entity` | 实体提取 | 案例编号、实体名称、实体类型 |
| 关键词映射 | `keyword` | 关键词映射 | 关键词、映射类别、权重系数 |
| 批量处理 | `batch` | 批量处理 | 任务名称、案例数量、开始时间 |
| 数据来源 | `source` | 数据来源 | 来源名称、来源类型、接入方式 |
| 导出报告 | `export` | 导出报告 | 报告名称、时间范围、包含类别 |
| 审计追踪 | `audit` | 审计追踪 | 操作时间、操作类型、操作人员 |
| 阈值配置 | `threshold` | 阈值配置 | 配置名称、阈值参数、生效范围 |
| 重训触发 | `retrain` | 重训触发 | 触发原因、触发时间、新增样本数 |
| 对比视图 | `comparison` | 对比视图 | 对比名称、版本A、版本B |
| 标签建议 | `tag` | 标签建议 | 案例编号、建议标签、关联案例 |
| 超时提醒 | `overdue` | 超时提醒 | 案例编号、超时时长、提醒次数 |

## 复核续办联（S11 专项工作台）

人工复核在预测证据更新后缺少“接着办理”的入口。前端新增独立页面
`/continuation`（左侧导航「复核续办联」，人工复核/纠错反馈页与运营概览均有入口），
后端由 `app/services/continuation.py` + `app/routers/continuation.py` 提供，
数据与主库共用同一个 sqlite 文件中的 `continuation_doc` JSON 文档表，
所有写操作在 `BEGIN IMMEDIATE` 事务内完成，服务重启后决定与回执仍可查。

业务口径：

- 专员按原单提交**改类意见**（如归为「物流」）时，把当前实际勾选引用的归因证据
  深拷贝为**提交时证据快照**；预测端之后更正/替换原解释只产生新版本，不改写快照。
- 每张续办联的续办状态只显示三种：**有效 / 待重新核对 / 已办结**；
  列表另有「从未领取 / 已领取」视图与办理资格（可领取、待重新核对、已领取等）。
- 一次复核（同一改类决定）同时只允许存在**一份有效纠错凭据**；
  凭据绑定案件与决定，跨案代办/确认一律拒绝、写入访问留痕并在待办中给出原因。
- 异地反馈工作台从案件队列**领取**改类后可离线处理，按续办联保存
  改类结果与恢复状态；回交链路断线时结果留在离线队列，重新联网后才能**回交**。
- 重连后在纠错详情页执行**核对**：已领取动作补齐**签收**与签收回执；
  未领取且凭据随证据替换失效的，退回**待重新核对**；专员重新核对（保留原快照、
  附加核对快照）后可签发新凭据。
- 最后凭有效凭据**从原单唯一确认采用**：决定生效、类别回写案件/预测、凭据核销、
  生成采用确认回执；同一凭据/同一请求的第二次确认被拒绝（只有一次可以采用的确认）。
- 页面顶部可模拟三条链路（专员提交链路 / 预测库证据服务 / 异地工作台回交链路）
  的断线与恢复，「重置演示场景」可把数据恢复到需求叙述的初始断点
  （主案 `XTB-2026-0001` 已提交「物流」、已被异地工作台领取、回交链路暂断；
  `XTB-2026-0002` 从未领取且凭据失效；`XTB-2026-0003` 为另一案件；
  `CASE-NEW-04` 为可按原单新提交的案件）。

主要接口（均在 `/api/continuation` 下，动作接口统一返回 `{ ok, message, ... }`，
业务失败为 HTTP 200 + `ok:false` 与稳定 `error_code`）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /overview` | 统计、链路状态、类别选项、原单目录、续办联清单、待办 |
| `GET /slips?view=all\|unclaimed\|claimed\|recheck\|done&keyword=` | 续办联列表与办理资格 |
| `GET /slips/{ref}` | 续办联详情（决定/快照/现行证据/凭据/领取/回执/时间线/留痕） |
| `POST /decisions` | 按原单提交改类意见，固化引用证据快照与提交回执 |
| `POST /slips/{ref}/credentials` | 签发纠错凭据（同一决定已有有效凭据则拒绝） |
| `POST /credentials/verify` | 凭据代办资格校验（跨案拒绝并留痕） |
| `POST /slips/{ref}/claim` | 异地工作台从案件队列领取 |
| `POST /slips/{ref}/offline-process` | 离线处理已领取改类，保存结果与恢复状态 |
| `POST /links` | 模拟链路 `{key: specialist\|prediction\|workstation, online}` |
| `POST /predictions/{ref}/correct-evidence` | 预测端更正原解释、替换证据版本 |
| `POST /slips/{ref}/submit-result` | 重新联网后回交迟到的办理结果（断线时拒绝） |
| `POST /slips/{ref}/reconcile` | 核对原请求实际位置：已领取补签收 / 未领失效退回待核对 |
| `POST /slips/{ref}/recheck` | 专员重新核对现行证据（不覆盖原提交快照） |
| `POST /confirm`、`POST /slips/{ref}/confirm` | 凭凭据唯一确认采用（重复确认拒绝） |
| `GET /todos`、`GET /receipts`、`GET /access-attempts`、`POST /reset` | 待办原因、回执台账、拒绝留痕、场景重置 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
