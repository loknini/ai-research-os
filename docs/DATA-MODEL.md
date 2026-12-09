# 数据模型与空间隔离

> 实现目录：`scripts/db/`；兼容门面：`scripts/database.py`；引导壳：`backend/server/db.py`。
> [元数据](./_meta.json)列出应用表及旧表补列清单的数量。

---

## 1. 存储概览

| 项 | 值 |
|---|---|
| 数据库 | SQLite 单文件，默认 `<项目根>/data/ai_research_os.db` |
| 覆盖方式 | `DB_PATH`（优先） > `DATA_DIR`/ai_research_os.db > 默认 |
| 驱动 | 业务仓储主要用 `aiosqlite`；备份的 SQLite Online Backup、同步配置读取和部分 RAG 只读查询使用 `sqlite3` |
| 表数量 | 见 `_meta.json` 的 `tableList`。迁移账本、FTS 虚表和 SQLite 内部表单独管理 |
| Schema 版本 | `schema_migrations` 为事实源，`PRAGMA user_version` 同步镜像，当前版本 `v13` |
| 空间迁移 | `SPACE_TABLES` 统一补列/建索引；`cron_run_history` DDL 原生含 `space_id` |
| 时间戳 | 毫秒级 Unix 时间戳 `int(time.time() * 1000)`；例外：`obsidian_vaults` 的 DDL 默认值是秒级 |
| 文件产物 | `DATA_DIR` 下的 `papers/<space_id>/pdfs/`、`memory/<space_id>.md` 以及首次写入时创建的全局 SwanLab 目录 `.swanlab/`（`config.json` 和 `cache.json`） |

v8 新增 `chat_attachments`：`id/space_id/conversation_id/file_name/file_size/page_count/char_count/created_at`，外键随会话删除。PDF 与抽取缓存位于 `data/chat-attachments/<空间与会话的哈希>/<附件 UUID>.pdf/.json`；缓存保存片段正文、页码和 provenance，不写入全局 `rag_documents/rag_chunks`。用户消息 `metadata.attachments` 保存附件描述与 ID，追问只沿当前分支继承；附件引用使用 `attachmentId/conversationId` 打开原文。

v9 新增 `chat_task_routes`。每条回执以空间、会话和用户消息 ID 为键，保存任务归属和派发运行 ID。创建任务、登记运行和写入回执使用同一事务。删除会话时回执随消息删除，任务和既有运行保留在各自的中心。

v10 为已派发的聊天回执建立索引。跨任务总览可以按空间和运行 ID 查找任务，并显示任务与项目的当前名称。

v11 增加空间内的个人技能和版本记录。同一技能的名称、描述、指令和启用状态按版本保存，编辑和恢复操作用客户端读到的当前版本号检查并发写入。恢复旧版会新增一条版本记录。整库备份包含这些记录。

v12 增加 `personal_skill_change_receipts`。每条已保存的聊天用户消息或团队运行节点可在本空间记录一次技能处理结果。回执使用原技能 ID 和不可变版本号，与变更一同提交。重新生成时即使技能此后改名，仍能打开当时的版本。

v13 增加 `agent_run_note_deliveries`。用户明确要求将成果记为笔记时，运行与待交付记录在同一事务中创建。后台扫描本空间内同时满足“运行已完成”和“交付待处理”的记录，服务重启后继续写入。运行失败或取消时清除待交付记录。

### 连接管理

```python
@asynccontextmanager
async def get_db():   # 每次调用新建独立连接，绝不跨协程复用
    ...
```

建连后立即执行的 PRAGMA：

| PRAGMA | 值 | 作用 |
|---|---|---|
| `journal_mode` | `WAL` | 读写不互斥，多 worker 并发的前提（DB 级持久属性，重复设置无害） |
| `synchronous` | `NORMAL` | WAL 下的性能/安全折中 |
| `busy_timeout` | `5000` | 抗瞬时锁竞争，避免 `database is locked` |
| `foreign_keys` | `ON` | 启用外键与级联删除 |

正常退出 `commit()`，异常 `rollback()` 后重抛，`finally` 一律 `close()`。

### 命名约定

数据库列采用 `snake_case`。仓储转换器会把对外的业务记录转成 `camelCase`（如 `arxiv_id` → `arxivId`）并解码 JSON 列。空间数据的读写显式传入 `space_id`。

---

## 2. 空间隔离（space-key 软隔离）

### 2.1 模型

```
用户填写口令 "lab-zhang"
        │  前端 SpaceGate 校验（>= 4 字符）
        ▼
services/api.ts 注入  X-Space-Key: lab-zhang
        │  后端 deps.normalize_space_key：trim + lower，不 hash
        ▼
space_id = "lab-zhang"  →  每条 SQL 带 WHERE space_id = ?
```

无账号、无密码、无 session。空间之间是**数据视图隔离**，不是安全边界——知道口令即可访问，适用于可信内网小团队。

### 2.2 隔离范围

**由通用迁移维护的表**（`SPACE_TABLES`，见 `scripts/db/core.py`；含 `development_run_steps`/`development_artifacts`/`rag_*` 等，数量以 `_meta.json` 为准）：

```
papers cron_jobs software_projects tasks code_generations notes note_links
experiments experiment_runs version_history conversations chat_messages
agent_sessions agent_messages agent_generated_files formula_history
obsidian_vaults obsidian_files agent_runs agent_run_events agent_tool_approvals
agent_replay_messages agent_teams agent_role_templates agent_run_nodes
rag_sources rag_documents rag_chunks rag_index_jobs development_run_steps development_artifacts
```

**DDL 原生隔离表**：如 `cron_run_history`、`chat_expert_templates`（v7）。自定义专家模板存完整 config JSON，
按空间过滤；会话的 `metadata.expert` 保留完整配置快照及模板来源，模板修改/删除不关联回写会话。

**不隔离（全局）**：LLM 配置、SwanLab 配置、CORS/服务参数、备份导出（整库）、Skills 目录。

### 2.3 迁移机制

`init_db()` 先由跨进程锁串行检查 `schema_migrations`。无版本的新库或旧库执行
`v0001_baseline`：它创建完整结构，并对每张遗留表执行一次兼容归一化：

```sql
PRAGMA table_info(<table>);                        -- 检查是否已有 space_id
ALTER TABLE <table> ADD COLUMN space_id TEXT NOT NULL DEFAULT '__default__';
CREATE INDEX IF NOT EXISTS idx_<table>_space ON <table>(space_id);
```

存量数据因此自动归入 `__default__` 空间。baseline 验证结构与 `integrity_check` 后才写入版本记录；
以后每次结构变化必须新增连续、单向的迁移文件，禁止修改已执行迁移。迁移名称与校验和不匹配、版本断档，
或数据库版本高于应用支持版本时均拒绝启动。普通后续迁移的 DDL、验证和账本写入处于同一
`BEGIN IMMEDIATE` 事务，失败不会推进版本。

新表仍应在 DDL 中原生声明 `space_id`；只有 baseline 需要兼容既有无空间列老表时，才依赖
`SPACE_TABLES` 的补列迁移。迁移完成后不会在每次启动时重放历史结构探测。

子表（`note_links` / `chat_messages` / `experiment_runs` / `agent_messages` / `code_generations`）**反范式冗余写入父实体的空间**，保证任何查询都能单列过滤、无需 JOIN。

---

## 3. 表结构

> 业务记录按空间存储；部署配置 `global_config`、嵌入规格 `rag_embedding_profiles` 和索引写者租约 `rag_worker_lease` 是全局表。

### 3.1 论文

**`papers`** — 主键 `id TEXT`

| 字段 | 说明 |
|---|---|
| `title` / `abstract` | 标题与摘要 |
| `authors` / `categories` / `tags` | JSON 数组 |
| `arxiv_id` | `NOT NULL`，与 `space_id` 组成 `UNIQUE(space_id, arxiv_id)`，仅在空间内去重 |
| `pdf_url` / `local_path` | 远程链接与本地归档路径 |
| `summary` | AI 总结结果（可为空） |
| `is_read` / `is_favorite` | 阅读态与收藏 |
| `published_date` / `added_at` / `updated_at` | 时间戳 |

`id` 是全局不透明存储主键。旧记录的 ID 原样保留；官方 arXiv 抓取的新记录按 `space_id + arxiv_id` 生成确定性 UUID，业务调用继续用独立的 `arxivId` 字段识别论文。旧版全局唯一约束通过事务化重建表迁移，迁移后执行 `PRAGMA foreign_key_check`，不会改写笔记的 `paper_id`。

### 3.2 任务与项目

**`software_projects`** — 主键 `id TEXT`
`name` / `description` / `idea_description` / `tech_stack`(JSON) / `status`(design·developing·testing·deployed·archived) / `local_path` / `github_url` / `architecture`(JSON) / `features`(JSON) / `milestones`(JSON) / `ai_generated_code` / 时间戳

**`tasks`** — 主键 `id TEXT`
`title` / `description` / `status`(todo·in_progress·done·archived) / `priority`(low·medium·high·urgent) / `deadline` / `tags`(JSON) / `project_id`→FK / `parent_task_id`（自引用，支持子任务树） / `ai_suggested` / `completed_at` / 时间戳

**`code_generations`** — 主键 `id TEXT`
`project_id`→FK CASCADE / `prompt` / `generated_code` / `file_path` / `language` / `status`(pending·applied·rejected)

### 3.3 知识

**`notes`** — 主键 `id TEXT`
`title` / `content` / `summary` / `type`(note·idea·summary·code_snippet) / `tags`(JSON) / `paper_id`→FK / `project_id`→FK / `parent_note_id` / `is_favorite` / `ai_generated` / 时间戳
> `update_note()` 内部会自动调用 `create_version()` 生成版本快照。

**`note_links`** — 复合主键 `(source_note_id, target_note_id)`，双 FK CASCADE，实现笔记双链。

### 3.4 实验

**`experiments`** — 主键 `id TEXT`
`name` / `description` / `project_id`→FK / `status`(planning·running·completed·failed) / `config`(JSON) / `tags`(JSON) / `swanlab_project` / `swanlab_experiment_id` / `total_runs` / `best_metric_name` / `best_metric_value REAL` / 时间戳

**`experiment_runs`** — 主键 `id TEXT`
`experiment_id`→FK CASCADE / `run_number` / `status`(running·completed·failed·aborted) / `config`(JSON) / `metrics`(JSON) / `swanlab_run_id` / `started_at` / `ended_at` / `duration`

### 3.5 对话

**`conversations`** — `id TEXT` / `title`（默认「新对话」） / `current_leaf_id`（当前分支叶子）/ 时间戳
**`chat_messages`** — `id TEXT` / `conversation_id`→FK CASCADE / `parent_id`（分支父节点）/ `role`(user·assistant·system) / `content` / `timestamp` / `metadata`(JSON)

消息读取从 `current_leaf_id` 沿 `parent_id` 回溯得到当前分支。尾部截断后必须同步把 `current_leaf_id` 指回保留的锚点，不能让它引用已删除消息。

### 3.6 Agent

**`agent_sessions`** — `id TEXT` / `project_id`→FK CASCADE / `session_type` / `status`(running·completed·failed) / `input_data`(JSON) / `output_data`(JSON) / `progress`(0-100) / `current_step` / `error_message` / 时间戳
**`agent_messages`** — `id TEXT` / `session_id`→FK CASCADE / `agent_role` / `message_type`(thinking·action·output·error) / `content` / `step_name` / `metadata`(JSON)
**`agent_generated_files`** — `id TEXT` / `session_id`→FK CASCADE / `file_path` / `content` / `file_type` / `description`

**`agent_runs`**（后台运行主表）— `id TEXT` / `space_id NOT NULL`(DDL 内建) / `project_id` / `requirement` / `roles`(JSON) / `status`(pending·running·completed·failed·cancelled) / `error_message` / `result_summary`(JSON) / `created_at` / `started_at` / `completed_at`

0.4.0 为其增加 `team_id` / `team_name` / `team_snapshot`(JSON) / `input_context`(JSON)。团队在提交时完整快照，后续编辑或删除不影响历史运行。

0.5.0 为研发运行增加 `run_kind` / `phase` / `iteration` / `max_iterations` / `deadline_at` / `workspace_snapshot` / `checkpoint` / `authorization` / `lease_owner` / `lease_expires_at` / `budget_used_ms`。旧行的 `run_kind` 幂等默认为 `dag`。

**`development_run_steps`** — 按运行、轮次和阶段保存角色节点、尝试、状态、输入摘要、结构化输出、错误和起止时间。

**`development_artifacts`** — 保存计划、命令日志、测试报告和审查结果；大产物只保存工作区相对路径。

**`software_projects.development_config`** — JSON，保存运行时、包管理器、测试/构建参数数组和忽略路径。

**`agent_teams`** — 当前空间的用户团队元数据与完整 DAG JSON；内置团队保存在
`backend/resources/agents/teams/*.json`，不写入数据库。

**`agent_role_templates`** — 当前空间的用户角色模板。拖入团队时复制节点快照，不形成共享引用。

**`agent_run_nodes`** — `(run_id,node_id)` 复合主键；保存节点状态、文本/结构化输出、错误及排队/起止时间。

**`agent_run_note_deliveries`** 的主键为 `(space_id,run_id)`。`status` 取 `pending`、`saved` 或 `failed`。`note_id` 和 `error` 分别记录已保存的笔记与最近一次保存失败的原因。笔记和成功回执在同一事务中提交，手动重试只重做交付。删除笔记后保留回执及笔记 ID，查询时通过空间内的笔记记录判定链接是否可用。保存旧版本已完成的团队运行也使用同一张表。

**`agent_run_events`**（事件流）— `id INTEGER AUTOINCREMENT`（**SSE 游标**） / `run_id` / `space_id NOT NULL` / `type` / `data`(JSON，与 SSE 帧同构) / `created_at`

**`agent_tool_approvals`** — 工具审批审计表：`id` / `run_id` / `node_id`(可空，兼容旧运行) / `tool` / `parameters`(JSON) / `status` / 决策时间。

**`agent_replay_messages`** — 模型可见消息重放表：按 `run_id` / `phase` / `round` 保存 role、content、tool_calls 与 tool_call_id。

> `agent_run_events.id` 自增是 SSE 增量推送的核心：`get_agent_run_events(after_id=last_id)` 靠它做游标。

### 3.7 其他

**`version_history`** — `id TEXT` / `entity_type` / `entity_id` / `version_number` / `data`(JSON 全量快照) / `change_summary` / `created_by` / `created_at`
> 支持 note / task / project 三类实体；`delete_old_versions(keep_count=20)` 控制膨胀。

**`cron_jobs`** — `id TEXT` / `name` / `description` / `schedule` / `command` / `job_type` / `payload`(JSON) / `enabled` / `last_run` / `next_run` / `run_count`。自动调度用旧 `next_run` 作乐观锁令牌，在同一条 UPDATE 中校验到期、写 `last_run`、推进 `next_run` 并递增计数。
**`cron_run_history`** — 定时任务执行历史：`id` / `cron_job_id` / `status` / `output` / 起止时间 / `duration_ms`
**`formula_history`** — `id TEXT` / `image_data`(Base64) / `latex_code` / `confidence REAL` / `source_type`(upload·paste·screenshot) / `is_favorite` / `tags`(JSON) / `note`
**`obsidian_vaults`** — `id INTEGER` / `name` / `vault_path` / `sync_mode` / `last_sync_at` / `is_active`
**`obsidian_files`** — `id INTEGER` / `vault_id`→FK / `relative_path` / `file_hash` / `modified_time` / `content_preview` / `frontmatter` / `tags` / `links` / `backlinks` / `sync_status`

### 3.8 RAG

**`rag_sources`** — `(space_id,id)` 复合主键；索引状态、目标路径、活动代
`active_generation_id`，以及当前嵌入 profile/model/provider/revision/dims。

**`rag_documents`** — `(space_id,id)` 复合主键；源内文件元数据、全文哈希、
`file_mtime_ns`、`index_signature`、页数、字符数、切片数与 `generation_id`。
本地扫描用大小 + 纳秒修改时间 + 切片器签名快速判定未变化文件；时间戳变化时再以正文与来源映射的联合哈希确认，避免页标签/布局变化时沿用旧定位。

**`rag_chunks`** — `(space_id,id)` 复合主键；正文、页码/字符区间、token 估算、
`chunk_hash`、可选向量 JSON、`embedding_profile_id` 与 `generation_id`。
新增可空 `provenance TEXT`（JSON）：章节层级与识别依据、PDF 页标签、原页字符区间、文本行坐标，以及切片正文到原页的映射。版面分区扩展仍写入此 JSON：区域类型/图题/区域框、置信状态与页眉页脚排除记录，无新增列。原有字符区间仍对应抽取/重建全文；正文流和图示流可重排且原页位置不连续，页码应从逐段 sourceSpans 计算；旧切片元数据为空且可继续使用。

**`rag_embedding_cache`** — `(space_id,profile_id,chunk_hash)` 复合主键；保存完全相同切片在
不可变 embedding profile 下的向量。缓存只用于派生数据复用，删除后可由真源重建。

**`rag_embedding_profiles`** — 不可变向量空间定义：provider / model / revision /
dims / normalized / query instruction；不同 profile 的向量禁止相互计算相似度。

**`rag_index_jobs` / `rag_worker_lease`** — local、paper、web 共用的持久任务队列；
`generation_id`、`phase`、`checkpoint` 记录文件级/向量批次级断点，job lease 负责故障接管，
全局 writer lease 保证多进程仅一个索引写者。

**`rag_chunks_fts`** — FTS5 稀疏候选，FTS 与主表同事务显式维护；查询 JOIN 活动主表，历史代与孤儿不可见。

**`rag_faiss_state` / `rag_faiss_changes`** — v6 引入。以 space/source/generation/profile 为键，
保存当前 revision、快照 revision/path 和日志截断位置；变更日志记录 chunk_id。
触发器覆盖向量新增、修改、删除，更新前后作用域都失效。查询从同一个 WAL 读快照读取
版本与当前向量，重复变更按 ID 合并，避免部分提交。FAISS 文件是可重建派生数据，
不替代 rag_chunks 的正文、embedding、provenance。旧 vec 虚表与元表在升级时退役。

v5 为 `rag_chunks` 增加待嵌入行的部分索引，避免每批重新遍历已经嵌入的行；
不重写切片或 FTS 内容。FTS 继续采用原有集合删除；定位方式的优化须验证整体维护成本。

本地索引的切片向量、复用缓存与 FAISS 变更日志在同一批次事务维护；进度以增量计数更新，
每 5 秒最多保存一次展示断点，启动/激活时再核对持久化统计。取消后暂存代保持不可见，
由下次索引分批清理；清理按批耗时让步 50ms–1s，嵌入批次之间让步 50ms。
本地模型默认最多 4 个 CPU 推理线程，可通过 `RAG_CPU_THREADS` 调整，重启后生效。

---

## 4. 持久层模块分组

`scripts/database.py` 仅保留初始化、路径配置与兼容 re-export；路由和现有脚本仍可使用
`from scripts import database`。新实现按下列模块维护：

| 模块/分组 | 代表函数 |
|---|---|
| `db/core.py` | `get_db` · `_fetchall` · `_fetchone` · `with_busy_retry` |
| `db/migrations/` | `run_migrations` · `v0001_baseline` · schema 校验 |
| 论文 | `get_all_papers` · `get_paper_by_arxiv` · `insert_paper` · `update_paper` · `delete_paper` · `get_papers_count` |
| 任务 | `get_all_tasks` · `insert_task` · `update_task` · `delete_task` · `get_tasks_by_project` |
| 项目 | `get_all_projects` · `get_project_by_id` · `insert_project` · `update_project` · `delete_project` |
| 代码生成 | `get_code_generations_by_project` · `insert_code_generation` · `update_code_generation_status` |
| 笔记 | `get_all_notes` · `get_note_links` · `get_linked_notes` · `insert_note` · `update_note`(触发版本) · `add_note_link` |
| 实验 | `get_all_experiments` · `get_experiment_runs` · `insert_experiment_run` · `update_experiment_run` |
| 版本 | `create_version` · `get_versions` · `compare_versions` · `restore_version` · `delete_old_versions` |
| 对话 | `get_all_conversations` · `insert_chat_message` · `get_conversation_messages` · `delete_chat_messages_after` · `switch_to_message` |
| 搜索 | `global_search(query, space_id, limit)` |
| Agent 会话 | `create_agent_session` · `update_agent_session` · `add_agent_message` |
| Agent 后台运行 | `create_agent_run` · `update_agent_run` · `get_agent_run_status` · `add_agent_run_event` · `create_agent_tool_approval` · `append_agent_replay` · `cancel_agent_run` |
| Cron | `get_cron_jobs` · `create_cron_job` · `get_due_cron_jobs` · `try_acquire_cron_job` · `add_cron_run_history` |
| RAG | `enqueue_rag_job` · `activate_rag_generation` · `clear_rag_generation` · `insert_rag_chunks` · `fts_search_chunk_ids` · `get_rag_chunks_for_retrieval` |

---

## 5. 更新语义约定

按空间修改或删除单条记录时，查询条件应同时匹配实体 ID 和 `space_id`。返回布尔值的接口用 `rowcount > 0` 表示成功。例如，删除其他空间的任务会匹配 0 行，仓储返回 `False`，路由返回 404。

部分仓储有更具体的返回值。`update_agent_team` 返回更新后的团队或 `None`，`delete_old_versions` 返回删除的记录数。

---

## 6. 验证

```bash
# 空间隔离、管理边界与架构验收
pytest tests/backend/infrastructure/test_imports.py

# 后台 Agent runner 与审批/重放验收
pytest tests/backend/agents/test_runtime.py

# LLM 可达性与状态端点（不触网）
pytest tests/backend/infrastructure/test_optional_dependencies.py -k llm_status

# 显式迁移账本、幂等、校验和、未来版本拒绝与事务回滚
pytest tests/backend/infrastructure/test_migrations.py -k schema-migrations
```

共享 fixture 使用隔离的临时 `DATA_DIR` + 真实 aiosqlite + `TestClient`，不会污染现有数据库。运行前安装 `backend/requirements-dev.txt`。
