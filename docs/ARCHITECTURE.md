# 系统架构

> 架构统计由[代码生成的元数据](./_meta.json)提供。
> 索引：[README](./README.md) · [DATA-MODEL](./DATA-MODEL.md) · [API](./API.md) · [AGENT-LLM](./AGENT-LLM.md) · [FRONTEND](./FRONTEND.md) · [OPERATIONS](./OPERATIONS.md)

## 1. 定位与硬约束

本地优先科研工作台，LLM 可插拔（不配时 CRUD/检索照常）。

| 约束 | 落地 |
|---|---|
| 本地优先 | SQLite WAL + `data/` 整体拷贝/备份包迁移 |
| 零重依赖 | `urllib` 手写 LLM 客户端（禁 `openai` SDK），前端 shadcn 源码内置 |
| 不登录多人可用 | `X-Space-Key` 软隔离，无账号/密码/session |

## 2. 进程与分层

```
浏览器 React SPA --fetch /api + X-Space-Key--> Vite :5173 --proxy--> FastAPI :8000 --import--> scripts/database.py（兼容门面）
                                                                                  `-> scripts/db/{core,migrations,repos}
                                                              |-> subprocess: scripts/*.py
                                                              |-> 守护线程: agents/runner / development/runner / cron_scheduler
                                                              `-> SQLite WAL + 文件系统 / LLM / arXiv / Crossref / SwanLab
```

- `backend/server/main.py`：装配 CORS、异常处理、已注册的 API Router与生产态 `frontend/dist`；`backend/server/core/lifecycle.py` 负责数据库初始化、恢复检查及各后台调度器的启动/停止。
- `backend/server/core/admin_access.py`：部署级管理边界；本机 loopback 免令牌，远程 settings/backup/SwanLab/Skills 请求必须通过 `X-Admin-Token`，与 space-key 软隔离职责分离。
- `frontend/src/App.tsx`：各路由页面通过 `React.lazy` 分割；业务请求统一经过 `services/api.ts`。
- `scripts/`：同时是**被 import 的库**（`database/chat_agent_stream/fetch_arxiv`）和**被 subprocess 调的 CLI**（`swanlab/citation/formula/obsidian`），后者经 `SPACE_ID` 环境变量透传空间。
- `scripts/db/`：`core.py` 管理连接与事务，`migrations/` 用显式版本账本单向升级，`repos/` 按业务域承载 SQL；多 Worker 启动由迁移锁串行化。

**多 Worker**：`uvicorn --workers N` 无 `--reload`，不同 Worker 各自持有进程内缓存和线程，运行记录、审批、事件及取消状态通过 SQLite 共享。

## 3. 请求生命周期

**CRUD**：业务 service → `services/api.ts` 注入请求头并执行 `fetch /api/papers` → `Depends(get_space_id)`（<4 → 400）→ `get_db()` 独立 `aiosqlite` 连接（`busy_timeout=5000 → WAL → NORMAL → foreign_keys=ON`，有限重试）→ `WHERE space_id=?` → `*_to_dict` 转 `camelCase`。

**Chat SSE**：`POST /api/chat/completions/stream` → 载入历史+记忆+RAG 预检索 → `context.compact_messages` 超限摘要 → `llm.stream_llm(tools)` ReAct 循环（`tool_start/tool_result/context/rag_sources`）→ `services.chat_guard` 限制重复/过量/连续失败并跨分块剥离文本式工具协议 → `[DONE]`。前端 `chatGenerationManager` 单例保证切 Hub 不中断（前端级后台），`ChatPanel` 与 ChatHub 共享同一会话，并在渲染和落库前再次清理工具协议痕迹。

**Agent 后台**：`POST /api/agent/runs` → `submit_run` 落库+`threading.Event`+守护线程（`new_event_loop`）→ 按 DAG 拓扑/`maxConcurrency` 并发节点，`__approval_required/__replay` 内部事件，帧逐条落 `agent_run_events` → 前端 DB 轮询 SSE（`after_id` 游标，0.6s）→ 双层取消（内存 Event + DB `cancelled`）。

**研发 Runner**：`backend/server/development/runner.py` 固定 `analysis→implementation→testing→review` 循环，模型只返完整文件 JSON，`development/workspace.py` 负责 `safe_path` 校验和原子写入；验证命令限于 `pytest/unittest` 与 `npm run <script>`，产物与 `awaiting_apply` 需显式 `apply`（带 `baseRevision/diffDigest` 校验）。

**Cron**：每 Worker 60s 扫描，单条 `UPDATE ... WHERE next_run=?` 原子领取（旧值作乐观锁），三类 `command/agent_run/arxiv_fetch` 共用 `dispatch_job`。

**RAG 2.1**：local / paper / web 统一写入 `rag_index_jobs`；各 Worker 先竞争
`rag_worker_lease(index-writer)`，全局仅一个索引写者。local 重建写入新
`generation_id`，完成后单事务切换 `active_generation_id`，失败或取消时旧代仍可检索。
检索从完整活动语料的 FTS5 与常驻 FAISS CPU 取候选，经 RRF 融合后精排。
FAISS 使用 IndexIDMap2(IndexFlatL2)，按 space/source/generation/profile 分开，
先选择来源索引，再合并各索引的 top-k；平方 L2 开平方后换算展示分，质量门槛仍使用真实余弦。
SQLite rag_chunks 是向量真源；触发器在主表同一事务记录变更和 revision。
每个 worker 在查询前刷新自己的缓存，按 LRU 限制常驻内存；缺失/损坏快照从原始向量恢复，
索引异常明确降级为流式余弦（有界内存，但扫描耗时随语料增长）。
关键词兜底分页仅取 ID/正文，不读取向量 JSON 或溯源；模型兼容检查使用向量作用域部分索引。
只有全局 writer lease 持有者发布不可变快照：索引、ID 映射与校验 manifest 完成落盘后才提交
DB 指针，并安全截断日志。旧缓存落后于 log_floor 时读取最新快照；本地新代先完成快照再激活，
取消时新代不可见，paper/web 用增量日志同步。后台空闲时最多每 30 秒检查一次快照；
无变更不写文件，不再每个 embedding 批次写第二份向量投影。


RAG 的 local 索引任务持久化固定 `generation_id`、阶段与检查点；进程重启后跳过已原子落库的文件，
并从未完成的 embedding 批次继续。后续扫描按文件大小、纳秒 mtime、全文哈希与切片器签名复用
旧代文档；PDF 在独立解析进程内按文字/图形坐标分区，正文按栏位重建，图题/图内标签和旁注分别切片，页边排除记录与逐段来源映射写入 provenance；证据充分时才连接跨页正文。切片优先尊重 Markdown 标题和段落边界，并按估算 token 预算控制大小。同一不可变
embedding profile 下以 `chunk_hash` 复用向量缓存，无变化重扫不会重新解析或向量化。

## 4. 关键决策

| 决策 | 理由 |
|---|---|
| 标准库 LLM 客户端 | 使用 `urllib` 处理兼容端点的鉴权和流式响应；`LLM_BASE_URL` 含供应商要求的版本前缀，`LLM_HTTP_PATH=/chat/completions`，`{base}{path}` 拼接，`config.py` 自动去重 `/v1/v1` |
| 运行状态持久化 | SQLite 保存任务状态、审批和回放。并发领取通过带状态条件的更新或租约完成 |
| 线程+自建 loop 跑 Agent | `run_role` 是同步生成器（同步 urllib），入协程会卡死事件循环 |
| `send()` 暂停而非回调 | 审批语义清晰：`yield __approval_required → gen.send(bool)` |
| 摘要而非截断 | 截断会切断 `assistant(tool_calls)→tool` 配对；`context.py` 选最近 `user` 边界切分 |
| `@register_tool` 自动发现 | `tools/` 目录 `pkgutil` 发现，`safe/sensitive/dangerous × auto/manual/strict` 随注册声明 |
| FAISS 派生索引 | SQLite 中的 `rag_chunks` 保存源向量；各 Worker 加载已发布的 FAISS 快照，索引异常时使用流式余弦召回 |
| 轻量显式迁移而非 ORM | SQLite 是唯一数据库；`schema_migrations` + 校验和 + 事务迁移满足审计/恢复需求，不引入 SQLAlchemy/Alembic |

## 5. 外部依赖（可插拔）

| 服务 | 调用方 | 缺失时 |
|---|---|---|
| LLM | `llm.py` | 总结降级 `fallback`，Chat/Agent 报错帧 |
| arXiv | `fetch_arxiv` | 抓取失败不影响已有数据 |
| Crossref / SimpleTex | 引用、公式集成 | 引用检索或公式识别依赖相应服务 |
| SwanLab | 实验路由子进程 | 本地配置与缓存共用 `DATA_DIR`，远程操作按需加载 SwanLab SDK。[集成限制](./TECH-DEBT.md#swanlab-远程同步) |

## 6. 研发/团队

- 专家团队：`backend/resources/agents/teams/*.json` 内置，`agents/teams.py` 校验
  `schemaVersion=1` DAG（无环/可达/工具白名单），提交时快照
  `teamSnapshot/inputContext`，`agent_run_nodes` 跟踪节点状态。
- 研发团队：`LabHub` 合并原 `software/experiment`（`/software→/lab` 重定向），隔离工作区 `data/dev_workspaces/<space>/<run>/`。
