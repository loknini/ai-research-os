# API 参考

> [元数据](./_meta.json)统计挂载的 Router 模块。每个 HTTP 端点的请求与响应模型见运行时 `/openapi.json`。
> 交互式文档：`http://localhost:8000/docs`

---

## 通用约定

### 空间头

除标注为「全局」的接口外，所有请求必须带：

```
X-Space-Key: <你的空间口令>
```

服务端去除首尾空白并转为小写，直接将结果作为 `space_id`。空间键缺失或归一化后少于 4 个字符时返回 HTTP 400，响应的 `error` 为 `HTTP_ERROR`，`message` 说明具体原因。
前端请求统一经过 `services/api.ts`，由 transport 注入空间键；业务调用方无需手动设置。

### 管理头

设置、备份、SwanLab 与 Skills 是部署级能力。本机 loopback 请求保持免登录；其它设备必须先在后端配置
`ADMIN_TOKEN`，并发送：

```
X-Admin-Token: <ADMIN_TOKEN>
```

前端设置页的“系统管理访问”只把令牌保存在当前标签页 `sessionStorage`，关闭标签页后自动清除。
经代理访问时必须保留真实客户端地址；项目自带 Vite 代理已启用 `xfwd`。

### 响应格式

成功响应各接口自定义（多数为 `{success: true, data: ...}` 或直接返回数据）。
`APIError`、业务代码抛出的 `HTTPException` 和未捕获的服务端异常使用以下格式。请求参数未通过 FastAPI 校验时，通常返回 422 和包含校验详情的 `detail` 数组。

```json
{ "success": false, "error": "NOT_FOUND", "message": "论文不存在" }
```

错误码来源：`APIError`（自定义 code）、`HTTPException` → `HTTP_ERROR`、未捕获异常 → `INTERNAL_ERROR`。

### 命名风格

许多业务字段使用 camelCase。Chat 请求和 SSE 事件也使用 snake_case，例如请求里的 `rag_enabled`、`rag_source_ids` 和事件里的 `estimated_tokens`。调用方按对应接口的模型或事件格式传值。

---

## 1. 健康检查 `health.py` · 全局

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/healthz` | 存活探针。返回 version、DB 路径与是否存在。零外部依赖，任何时候都应 200 |
| GET | `/api/llm/status` | LLM 配置与可达性。30s TTL 缓存，探测走 `asyncio.to_thread` 不阻塞事件循环 |
| GET | `/` | 存在 `frontend/dist/` 时由静态站点返回前端页面，缺少构建目录时返回服务元信息 JSON |

---

## 2. 全局搜索 `search.py`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/search?q=&limit=50` | 跨 papers / tasks / projects / notes / experiments 搜索 |

---

## 3. Agent `agent.py` — prefix `/api/agent`

### 3.1 后台运行（推荐）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/agent/runs` | 提交后台运行，**立即返回** `{runId, status:"running"}`，不阻塞 |
| GET | `/api/agent/runs?projectId=&limit=50` | 运行列表（limit 1..200） |
| GET | `/api/agent/activity?limit=50&offset=0` | 当前空间排队和执行中的运行，待工具审批的运行优先。返回全空间在途运行数 `activeCount`、其中待审批的运行数 `waitingCount`、分页标志 `hasMore` 和本页 `runs`（limit 1..100）。记录包含任务和项目名称（可空）、正在工作的节点、执行阶段、待批工具及最近事件摘要。 |
| GET | `/api/agent/runs/{run_id}?after=0` | 运行详情，含 `run`、`events`、`nodes`、`primaryOutput`、`pendingApprovals`、`delivery` 和 `done`。`after` 为事件游标 |
| GET | `/api/agent/runs/{run_id}/status` | 当前空间的运行摘要，返回 `{success,run}`。`run` 含状态、团队名、节点状态和错误、待审批数量、最多 20 个待审批工具与节点，以及笔记交付状态 `delivery` |
| POST | `/api/agent/runs/{run_id}/note` | 无请求体。将已完成运行的主输出保存为笔记，或重试失败的交付，返回 `{success,delivery}`。当前空间找不到运行时返回 404，运行未成功完成或保存失败时返回 409 |
| GET | `/api/agent/runs/{run_id}/stream` | **SSE** 实时事件流（DB 轮询 0.6s，跨 worker 安全） |
| POST | `/api/agent/runs/{run_id}/cancel` | 取消运行（内存 Event + DB 状态双写） |
| POST | `/api/agent/runs/{run_id}/approvals/{approval_id}` | **工具审批决策**：`{approved: bool}`；仅 pending 生效，决策后 runner 轮询恢复 |
| GET | `/api/agent/runs/{run_id}/approvals` | 列出该运行全部工具审批记录（含历史，审计用） |
| GET | `/api/agent/runs/{run_id}/replay` | **可重放会话日志**：按 `(phase, round)` 返回模型实际看到的消息序列 |

`delivery` 在尚无保存请求时为 `null`，登记后包含 `status`（`pending`、`saved`、`failed`）、`noteId`、`noteAvailable`、`error`。用户在委托中明确要求保存且具有笔记写入权限时，服务端登记自动交付。运行成功后即使关闭聊天页也会写入笔记。运行历史中的手动保存与后台交付共享同一回执，重复保存返回已有结果。用户删除笔记后回执保留原 ID，`noteAvailable` 变为 `false`。

聊天只读工具 `read_run_status` 默认查询当前消息分支最近的委托。指定可选的 `runId` 可查询该分支的更早委托。服务端从当前空间已保存的用户消息沿父链核对派发回执。

**请求体**（`POST /runs`）：

```json
{ "requirement": "做一个论文阅读进度追踪工具", "projectId": "可选", "roles": ["architect","planner"] }
```

`roles` 省略时使用 `backend/resources/agents/agent_roles.json` 的启用顺序。

团队运行时 `teamId` 优先于旧 `roles`；论文和笔记正文只由后端按当前空间解析，前端只能提交实体 ID（最多 20 个）：

```json
{
  "teamId": "builtin-paper-review",
  "requirement": "比较这些论文的方法与证据",
  "context": {"kind": "papers", "entityIds": ["paper-id-1"], "variables": {}}
}
```

### 3.2 专家团队与角色模板

| 方法 | 路径 | 说明 |
|---|---|---|
| GET / POST | `/api/agent/teams` | 内置与当前空间团队列表 / 创建用户团队 |
| GET / PUT / DELETE | `/api/agent/teams/{id}` | 详情 / 更新 / 删除；内置项只读 |
| POST | `/api/agent/teams/{id}/clone` | 克隆内置或用户团队到当前空间 |
| GET | `/api/agent/teams/{id}/export` | 导出团队定义，不包含凭据、历史或审批 |
| POST | `/api/agent/teams/import` | 导入并生成新 ID；重名自动追加“副本” |
| GET / POST | `/api/agent/role-templates` | 内置与用户角色模板列表 / 创建 |
| PUT / DELETE | `/api/agent/role-templates/{id}` | 更新 / 删除用户模板 |
| POST | `/api/agent/role-templates/{id}/clone` | 复制模板快照 |
| GET | `/api/agent/tools` | 团队可配置的工具目录，包含稳定 ID、显示名、模块、说明、来源、策略和开放入口 |

团队定义固定 `schemaVersion: 1`。保存及导入会校验节点/边唯一性、端点、无环、所有节点可达主要输出、模型参数及 JSON Schema；缺失工具仅警告，运行时自动剔除。

**审批决策**（`POST /runs/{run_id}/approvals/{approval_id}`）：

```json
{ "approved": true }
```

- 团队运行使用团队快照中的 `approvalMode`；旧 `roles` 运行使用 `AGENT_APPROVAL_MODE`。取值均为 `auto`（sensitive 直通）/ `manual`（sensitive 等待审批）/ `strict`（sensitive + dangerous 均等待审批）。
- `dangerous` 工具在非 strict 模式一律拒绝（fail-closed）；未提供审批通道的调用方同样拒绝。
- 超时（`AGENT_APPROVAL_TIMEOUT`，默认 300s）按拒绝处理；取消运行会把待审批项标记为 `cancelled`。

### 3.3 实际软件研发工作区

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/projects/{id}/workspace/validate` | 识别 Git / 普通目录 / 受管理项目，返回运行时和建议验证命令，不执行代码 |
| PUT | `/api/projects/{id}/development-config` | 保存 Python/Node 验证命令参数数组与忽略路径 |
| POST / GET | `/api/projects/{id}/development-runs` | 创建 / 列出项目研发运行；创建体含 goal、teamId、successCriteria 与双预算 |
| GET | `/api/development/runs/{id}` | 返回运行、步骤、产物、审批和差异摘要 |
| GET | `/api/development/runs/{id}/stream` | SSE 研发阶段与测试事件 |
| POST | `/api/development/runs/{id}/cancel` | 取消运行并终止当前验证进程 |
| POST | `/api/development/runs/{id}/continue` | 为预算耗尽的运行追加轮数/时间和可选反馈 |
| GET | `/api/development/runs/{id}/diff` | 返回文件列表、受限 patch、baseRevision 与 diffDigest |
| GET | `/api/development/runs/{id}/artifacts` | 返回计划、命令日志、测试和审查产物 |
| POST | `/api/development/runs/{id}/apply` | 携带已审阅 baseRevision/diffDigest 显式应用；过期或冲突返回 409 |

研发接口从项目和 space-key 解析工作区，拒绝客户端提交根目录或 shell 字符串。默认授权不包含联网、安装依赖、敏感文件或破坏性操作。

### 3.4 会话接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/agent/sessions` | 创建 agent session |
| GET | `/api/agent/sessions?projectId=` | session 列表 |
| GET | `/api/agent/sessions/{session_id}/messages` | session 消息 |

### 3.5 SSE 事件帧

```
data: {"type":"run_start", ...}
data: {"type":"phase_start","role":"architect","label":"架构师"}
data: {"type":"start", ...}
data: {"type":"complete","role":"architect","output":"...","parsed":{...}}
data: {"type":"run_complete"} | {"type":"run_cancelled"} | {"type":"error","message":"..."}
data: [DONE]
```

DAG 运行还会发送 `node_queued` / `node_start` / `node_complete` / `node_failed` / `node_skipped`；每帧带 `nodeId`。并行工具审批同样带 `nodeId`，重放日志的 `phase` 使用节点 ID。

新增内部能力事件（2026-08-21）：

- `tool_approval`：工具审批状态。`{type, approvalId, tool, parameters, policy, status}`，`status` 为 `pending` / `approved` / `denied` / `timed_out` / `cancelled`。前端据 `pending` 弹审批卡片，据终态移出队列。
- `context_compressed`：上下文超预算被压缩。`{type, agent, round, message}`。

响应头带 `Cache-Control: no-cache` 与 `X-Accel-Buffering: no`（禁 nginx 缓冲）。

---

## 4. 对话 `chat.py` — prefix `/api/chat`

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/chat/completions` | ReAct 流式对话 |
| POST | `/api/chat/completions/stream` | 同上，别名，共用 handler |
| POST | `/api/chat/task-routing` | 对已保存的用户消息识别意图并返回处理回执，按需创建任务或提交后台运行 |
| POST | `/api/chat/conversations/{id}/attachments` | multipart `file` 上传 PDF；25 MB / 200 页，会话最多 20 份；返回 `attachment` 元数据，422 表示无法解析（含加密/扫描版） |
| GET | `/api/chat/conversations/{id}/attachments/{attachment_id}/file` | 当前空间、会话内的 PDF 原文，供预览页码与坐标定位 |
| DELETE | `/api/chat/conversations/{id}/attachments/{attachment_id}` | 移除未被消息引用的上传附件；已引用返回 409，随会话删除统一清理 |
| GET | `/api/chat/commands` | 当前已启用且 Chat 可手动调用的技能；可选 `conversationId` 按会话专家工具子集过滤，同空间会话可读，其他空间或不存在的会话返回 404，无需管理员权限 |
| GET | `/api/chat/capabilities` | 当前启用且可配置给聊天专家的工具目录。此列表包含专家尚未勾选的工具，用于重新启用。需要空间键 |

任务识别请求必须给出 `conversationId`、`messageId`。服务端在当前空间读取原文。`mode` 默认 `auto`，也支持 `chat`、`new`、`existing`。手动选择可传 `taskId`、`projectId` 和 `dispatch`；`dispatch: false` 只记录关联，`true` 为该任务提交后台运行。`teamId` 可指定当前空间中接受该输入的普通 DAG 团队。

响应的 `routing.kind` 为 `chat`、`new`、`existing` 或 `clarify`。任务回执含 `taskId`，派发回执另含 `runId`、`teamName`。收到 `clarify` 可使用同一消息 ID 并提交候选任务或项目进行消歧。已落实的回执在重试和刷新后保持一致，位于用户消息的 `metadata.taskRouting`。普通对话随后调用流式接口并传 `taskRouted: true`，显式选择只聊天时另传 `chatOnly: true`。

论文委托按当前分支展示的顺序解析“第二篇”等引用，按当前空间与会话专家权限核验资料。论文派发回执的 `papers` 为 `[{id,title}]`，`teamReason` 标明团队选择依据，有明确重点时 `reviewFocus` 保留用户指定的研究问题。授权自动保存最终笔记时另含 `noteRequested: true`。论文快照的 `evidenceSource` 为 `indexed_pdf`、`abstract`、`summary` 或 `metadata_only`，`evidence` 含已取到的正文片段和页码。

论文引用需要澄清时返回 `kind: "clarify"`、`clarificationType: "paper"`、`message` 和 `paperCandidates: [{id,title}]`。使用同一组 `conversationId`、`messageId`，附加所选 `paperId` 可继续。服务端核对该 ID 是否属于这条回执，并重新检查论文是否仍在本空间。候选清单为空时可在新消息中用《完整题名》或 arXiv ID 指定论文。

指定研读重点且读到正文时，论文快照带 `evidenceSelection`。`focus_first` 表示优先提供该篇论文中命中的片段，`focusMatchChunkIds` 列出其 ID。`document_order` 表示按原顺序取样。两种模式均遵守同一份证据预算。

请求可包含 `skill: {"name":"web-search"}` 或 `skill: {"name":"arxiv-reader"}`，也接受原工具 ID `web_search`、`arxiv_reader`。后端从最新用户消息提取关键词、网页链接或 arXiv ID/链接。结构化选择和手动 `/skill` 都按同一工具 ID 检查会话权限，本轮跳过自动 RAG。空查询返回 400。用户消息的 `metadata.skill` 保存所选技能，用于编辑重答和重新生成。

空间键通过 `get_space_id` 解析。命令列表提供 `name/command/title/description/argumentHint/example/template`。外部技能的命令使用来源限定的唯一工具 ID，例如 `/skill workbuddy-arxiv-reader`，支持直接跟上自然语言任务。技能指引和参考文件以工具消息返回，模型可继续使用当前会话允许的工具。命令列表不暴露宿主路径或执行配置。

当前空间已启用的个人技能使用 `name: "personal:<id>"`。这类命令另带 `toolName: "read_personal_skill"`，表示专家配置所需的读取权限。选中的个人技能提供操作方法，本轮仍可结合知识增强、附件或同一分支里的论文清单。

请求可包含 `attachment_ids: ["uuid", ...]`（最多 20），必须同时有 `conversationId`。每个 ID 校验当前空间与会话归属，不匹配返回 404。前端仅从当前消息分支的用户消息 `metadata.attachments` 收集 ID；图片继续使用 `image_url`。有 PDF 的请求以会话附件为证据范围，跳过全局 RAG；解析和有界关键词检索不触发全库索引或嵌入，短文完整提供，长文按问题与最近对话选片段。返回引用增加 `attachmentId/conversationId`，页码和坐标沿用 `provenance`。

**协议：SSE**（`Content-Type: text/event-stream`，每帧为 `data: <JSON>\n\n`）

| 帧 type | 载荷 |
|---|---|
| `text` | 增量文本内容 |
| `tool_start` | 工具调用开始（名称 + 参数） |
| `tool_result` | 工具执行结果 |
| `workspace_refs` | 本轮已展示的有序论文、笔记和当前论文引用，保存在助手消息的 `metadata.workspaceRefs`。携带 `conversationId` 和已保存用户消息的 `userMessageId` 可在该分支继续追问。 |
| `context` | `{estimated_tokens, limit, compressed}`，前端据此显示上下文占用 |
| `error` | 错误信息 |
| `rag_sources` | 实际引用的全局文档或会话 PDF；附件模式 `mode=attachments`，与全局 `rag_enabled` 独立 |
| `rag_retrieval` | 本次完整检索快照：原问题 `question`、实际查询 `searchQuery`、追问改写策略 `queryStrategy` 与耗时 `queryRewriteMs`，Top-K 正文与 ID、召回/融合分数、总耗时（含改写）、模型及降级原因；`queryEmbeddingDetails` 可记录冷启动、加载/等待、推理耗时、设备和进程号。生成回答前发送，独立于引用，随 assistant 消息 metadata 保存；旧快照兼容缺少新增字段 |

流末尾输出 `data: [DONE]`。前端解析器同时兼容早期无 `data:` 前缀的历史格式。

Chat 支持多轮工具调用（ReAct）、空间记忆与 `/skill` 命令。估算上下文超限时，后端调用 LLM 压缩历史。Chat 在载入 `backend/server/context.py` 时读取模型的 `contextWindow`，默认回落为 512000 tokens。Agent 单独读取 `AGENT_CONTEXT_TOKEN_LIMIT`，默认 24000。切换 Hub 时，前端单例 `chatGenerationManager` 继续接收生成事件。

---

## 5. 论文 `papers.py` — prefix `/api/papers`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/papers?limit=100&offset=0` | 论文列表 |
| GET | `/api/papers/record?paperId=...` | 按当前空间和完整记录 ID 打开一篇论文，返回 `{success, paper}`，找不到时返回 404 |
| POST | `/api/papers/fetch` | 从 arXiv 抓取并入库，返回 `{papers, inserted, count, total}`。兼容 query 参数（`?max=10&keywords=...`，前端契约）与 JSON body（`{"query", "keywords": [...], "max_results"}`）；query 优先 |
| POST | `/api/papers/batch` | 批量导入所选论文，按当前空间的 arXiv ID 去重 |
| DELETE | `/api/papers/{paper_id}` | 删除 |
| POST | `/api/papers/{paper_id}/download` | 下载 PDF 到 `data/papers/<space_id>/pdfs/` 并回写 `localPath` |
| GET | `/api/papers/{arxiv_id}/pdf` | 懒下载并以内联 `application/pdf` 流返回，供 PDF.js 预览 |
| POST | `/api/papers/{paper_id}/summarize` | AI 总结；LLM 不可用时降级为规则摘要，响应含 `source: "llm" \| "fallback"` |
| POST | `/api/papers/{paper_id}/bibtex` | 保存请求体提交的 BibTeX 到论文记录 |

---

## 6. 任务 `tasks.py` — prefix `/api/tasks`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/tasks?projectId=&status=` | 任务列表 |
| POST | `/api/tasks` | 创建（服务端生成 uuid + 毫秒时间戳） |
| PUT | `/api/tasks/{task_id}` | 更新（`exclude_none`，只改传入字段） |
| DELETE | `/api/tasks/{task_id}` | 删除 |

---

## 7. 项目 `projects.py` — prefix `/api/projects`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects?status=` | 项目列表 |
| POST | `/api/projects` | 创建 |
| GET | `/api/projects/{project_id}` | 详情 |
| PUT | `/api/projects/{project_id}` | 更新 |
| DELETE | `/api/projects/{project_id}` | 删除 |
| GET | `/api/projects/{project_id}/tasks` | 该项目下的任务 |

---

## 8. 笔记 `notes.py` — prefix `/api/notes`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/notes?noteType=&paperId=&projectId=` | 笔记列表 |
| POST | `/api/notes` | 创建 |
| GET | `/api/notes/{note_id}` | 详情 |
| PUT | `/api/notes/{note_id}` | 更新（**自动生成版本快照**） |
| DELETE | `/api/notes/{note_id}` | 删除 |

---

## 9. 实验 `experiments.py` — prefix `/api/experiments`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/experiments?status=&projectId=` | 实验列表 |
| POST | `/api/experiments` | 创建 |
| GET | `/api/experiments/{experiment_id}` | 详情 |
| PUT | `/api/experiments/{experiment_id}` | 更新（含 bestMetricName / bestMetricValue） |
| DELETE | `/api/experiments/{experiment_id}` | 删除 |
| GET | `/api/experiments/{experiment_id}/runs` | 运行记录列表 |

---

## 10. 会话 `conversations.py` — prefix `/api/conversations`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/conversations` | 列表 |
| POST | `/api/conversations` | 创建（可带初始 messages） |
| GET | `/api/conversations/{id}` | 详情 |
| PUT | `/api/conversations/{id}` | 更新 title / updatedAt；metadata 按字段合并，expert 由专用接口维护 |
| POST | `/api/conversations/{id}/summarize-title` | 给默认标题的会话自动命名，支持当前分支问答或已分派的任务。传 `force=true` 可手动重新提炼 |
| GET | `/api/conversations/expert-templates` | 内置只读模板与当前空间自定义模板列表 |
| POST | `/api/conversations/expert-templates` | 创建当前空间的自定义专家模板 |
| PUT | `/api/conversations/expert-templates/{template_id}` | 更新自定义模板，不改变会话快照 |
| DELETE | `/api/conversations/expert-templates/{template_id}` | 删除自定义模板，已有快照保留 |
| PUT | `/api/conversations/{id}/expert` | `{templateId?, config?}` 保存本会话专家配置副本 |
| DELETE | `/api/conversations/{id}` | 删除（级联删消息） |
| GET | `/api/conversations/{id}/messages` | 消息列表 |
| POST | `/api/conversations/{id}/messages/delete-after` | 删除锚点后的消息，并把当前分支叶子指回锚点 |
| PUT | `/api/conversations/{id}/messages/{message_id}` | 编辑消息内容 |
| POST | `/api/conversations/{id}/messages` | 追加消息 |
| POST | `/api/conversations/{id}/switch-branch/{message_id}` | 切换到包含指定消息的分支 |

专家 config 字段：`name`（1–60 字符）、`domain`（≤160）、`instructions`（≤8000）、
`language`（auto/zh/en）、`style`（balanced/concise/detailed/socratic）、`toolNames`（null=默认，空数组=禁用）。
模板写接口直接接收 config；会话接口只给 templateId 时复制模板，提供 config 时保存编辑后的完整配置。
Chat 请求可携带 `conversationId`，后端按当前空间读取专家快照；其他空间的 ID 返回 404。

---

## 11. 版本历史 `versions.py` — prefix `/api/versions`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/versions/{entity_type}/{entity_id}?limit=50` | 某实体的版本列表 |
| GET | `/api/versions/detail/{version_id}` | 单版本详情 |
| POST | `/api/versions/compare` | 比较，body `{versionId1, versionId2}` |
| POST | `/api/versions/restore` | 回滚，body `{versionId}` |

> `/detail/{version_id}` 在通配 `/{entity_type}/{entity_id}` 之前注册，确保详情请求不会被列表路由抢先匹配。

---

## 12. 定时任务 `cron.py` — prefix `/api/cron`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/cron/jobs` | 任务列表 |
| POST | `/api/cron/jobs` | 创建 |
| POST | `/api/cron/jobs/{job_id}/toggle` | 启停切换 |
| POST | `/api/cron/jobs/{job_id}/run` | 立即执行；与自动调度共用 command / agent_run / arxiv_fetch 分派和超时/参数校验，写执行历史但不推进原 `next_run`；响应输出截断 2000 字符 |
| GET | `/api/cron/jobs/{job_id}/history` | 单个任务最近执行历史 |
| GET | `/api/cron/history` | 当前空间全部 Cron 执行历史 |
| DELETE | `/api/cron/jobs/{job_id}` | 删除 |

`agent_run` 的 `payload` 可使用 `{requirement, teamId, context}`；`teamId` 优先，论文/笔记实体仍按任务所属空间解析。未传团队时继续接受 `{requirement, roles}`。

---

## 13. 设置 `settings.py` — prefix `/api/settings` · 受保护的全局管理接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/settings/llm` | 读取 LLM 配置（apiKey 掩码） |
| POST | `/api/settings/llm` | 保存部署配置到 SQLite，刷新当前 Worker 缓存并更新项目根 `.env` |
| GET | `/api/settings/llm/models?baseUrl=&apiKey=` | 拉取模型列表，兼容 OpenAI `data[].id` 与 Ollama `models[].name`，去重保序 |
| POST | `/api/settings/llm/test` | 发一条 `max_tokens=1` 的 ping，报告延迟；对 401/403/404/429 给出中文诊断 |
| GET / POST | `/api/settings/integration` | 读取或保存部署级集成设置 |
| GET / POST | `/api/settings/rag` | 读取或保存 RAG 清洗、精排与相关性阈值 |
| GET | `/api/settings/embed-local-models` | 列出本地嵌入模型 |
| POST | `/api/settings/embed-download` | 请求下载嵌入模型 |
| GET | `/api/settings/embed-download-status` | 查询模型下载状态 |
| GET | `/api/settings/embed-download-active` | 查询正在进行的模型下载 |

LLM 有效配置优先读取 `global_config`。其他 Worker 在 5 秒缓存过期后的下次读取使用新值。远程管理请求需要 `X-Admin-Token`。

---

## 14. 技能 `skills.py` — prefix `/api/skills` · 受保护（`run` 仍按空间写入）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/skills` | 列出本机发现的技能（含已禁用）。`skillName` 是原包名，`name` 是唯一工具 ID。另含 `source`（project、agents、codex、workbuddy、codebuddy）、`description`、`type`、`enabled`、`hasScript`、`path` |
| POST | `/api/skills/reload` | 重扫本机技能目录，通知其他 worker 刷新，返回已启用数量 |
| POST | `/api/skills/{name}/enabled` | 以包名或工具 ID 切换全局启停状态，配置保存于本机数据目录 |
| POST | `/api/skills/{name}/run` | 以包名或工具 ID 调用已启用的技能，按 `X-Space-Key` 传递当前空间 |

管理客户端应使用列表返回的唯一 `name` 进行启停和调用，同名技能可分别启用。外部技能的运行请求示例为 `{"params":{}}`（读取正文）和 `{"params":{"reference":"references/guide.md"}}`（读取参考文件）。外部包的源文件及原宿主的开关保持只读。

### 14.1 个人技能 `/api/personal-skills`

每个请求都使用 `X-Space-Key`。以下路径相对于 `/api/personal-skills`。创建和编辑接收 `name`（1–80 字符）、`description`（1–512 字符）、`instructions`（1–16000 字符）和 `enabled`。创建时 `enabled` 默认为真，编辑时四项均必填。名称在当前空间内唯一，可改名，技能 ID 一直保留。

| 方法 | 路径 | 返回与行为 |
|---|---|---|
| GET | 根路径 | `skills`，包含启用、停用技能的简介与版本号 |
| POST | 根路径 | 201 和 `skill`，首次保存为 v1 |
| GET | `/{id}` | `skill`，包含当前版本正文 |
| PUT | `/{id}` | 另传 `expectedVersion`。内容有变化时创建下一版本，返回 `skill` |
| GET | `/{id}/versions` | `versions`，从新到旧的版本摘要，时间为 Unix 毫秒 |
| GET | `/{id}/versions/{version}` | `version`，包含该版本正文 |
| POST | `/{id}/versions/{version}/restore` | 传 `expectedVersion`，恢复旧版本的名称、描述、正文与启用状态，返回新版本 `skill`；版本摘要中 `restoredFrom` 记录来源 |

其他空间的技能和缺失的版本返回 404。重名和过期写入分别返回 409 及 `PERSONAL_SKILL_NAME_CONFLICT`、`PERSONAL_SKILL_VERSION_CONFLICT`。聊天用 `GET /api/chat/commands` 查看可选择的个人技能，结构化选择传 `{"skill":{"name":"personal:<id>"}}`。

通过聊天或团队发起的技能维护复用现有工具事件。`assess_skill_change` 返回候选简介，重答同一条已处理的消息时可返回 `decision: "already_applied"` 和原 `receipt`。`save_personal_skill` 的成功结果含 `action`（`created`、`updated`、`reused`）和 `skill: {id, name, version}`。历史版本可通过上表的版本详情接口读取。

---

## 15. SwanLab `swanlab.py` — prefix `/api/swanlab` · 受保护的全局管理接口

这些路由通过子进程执行 `scripts.swanlab_api`。未配置时，状态接口返回 `connection: "not_configured"`。读取本地配置或缓存不会创建 `.swanlab` 目录。远程操作需要有效凭据及可选的 `swanlab` SDK。[集成限制](./TECH-DEBT.md#swanlab-远程同步)

| 方法 | 路径 | 说明 |
|---|---|---|
| GET / POST | `/api/swanlab/config` | 读取 / 保存配置（apiKey、apiUrl、enabled、defaultWorkspace） |
| POST | `/api/swanlab/test` | 测试连接 |
| POST | `/api/swanlab/fetch` | 拉取实验数据 |
| GET | `/api/swanlab/workspaces` | 工作空间列表 |
| GET | `/api/swanlab/projects` | 项目列表 |
| GET | `/api/swanlab/experiments?project=` | 实验列表 |
| GET | `/api/swanlab/experiment/detail?project=&expId=` | 实验详情 |
| GET | `/api/swanlab/cache` | 本地缓存数据 |
| GET | `/api/swanlab/status` | 集成状态 |

---

## 16. 备份 `backup.py` — prefix `/api/backup` · 受保护的全局管理接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/backup/export` | 整个 `DATA_DIR` 打包为 zip 流式返回，含 `manifest.json`；DB 通过 SQLite Online Backup API 生成 WAL 一致性快照；排除缓存、实例心跳与 DB sidecar |
| POST | `/api/backup/import` | 上传 zip（字段名 `file`，≤500MB，仅 `.zip`）：校验 manifest/路径/体积/SQLite → 同盘完整暂存 → 生成一致性回滚快照 → 原子替换；任一步失败自动恢复，进程中断则下次启动按持久日志恢复 |

> 全局操作：**整库覆盖**替换所有空间数据。导入与导出使用跨 Worker 文件锁互斥；远程请求必须携带 `X-Admin-Token`。

---

## 17. 公式识别 `formula.py` — prefix `/api/formula`

识别、历史读取与统计由 `scripts.formula_service` 子进程处理，路由通过 `SPACE_ID` 传入空间。历史记录的更新和删除由 HTTP 路由直接调用公式仓储，CLI 也调用同一仓储，共用字段映射、空间过滤与 SQLite 锁重试。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/formula/recognize` | 识别，body 支持 `imagePath` 或 `imageBase64`（后者落临时文件，finally 清理） |
| GET | `/api/formula/history?favorites=&limit=100` | 识别历史 |
| PUT | `/api/formula/history` | 规范请求为平铺 `{id, isFavorite, tags, note}`；兼容旧 `{recordId, updates}` 及 camelCase/snake_case，记录不存在返回 404 |
| DELETE | `/api/formula/history/{record_id}` | 删除记录；不存在返回 404 |
| GET | `/api/formula/stats` | 统计 |

---

## 18. 引用生成 `citation.py` — prefix `/api/citation` · 全局

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/citation/search?q=` | Crossref 检索（q 为空 → 400） |
| POST | `/api/citation/resolve` | 按 DOI → arXiv → 标题关键词三级解析论文元数据 |
| POST | `/api/citation/generate` | 根据 paper 对象生成引用（APA / MLA / Chicago / GB7714 / BibTeX / RIS） |

---

## 19. Obsidian `obsidian.py` — prefix `/api/obsidian`

Vault 元数据接口经 `run_script("obsidian_service.py", ...)` 注入 `SPACE_ID`。服务端目录浏览、添加 Vault 与扫描会读取部署机器的文件系统，因此额外受 `require_admin` 保护：本机免令牌，远程请求必须提供 `X-Admin-Token`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/obsidian/vaults` | vault 列表 |
| GET | `/api/obsidian/directories?path=` | 浏览后端机器目录；省略 path 返回磁盘/根目录（管理员能力） |
| POST | `/api/obsidian/vaults` | 添加 vault（name / 服务端绝对 path；管理员能力） |
| POST | `/api/obsidian/vaults/{vault_id}/scan` | 扫描（vault_id 为整数；管理员能力） |
| GET | `/api/obsidian/vaults/{vault_id}/files` | 完整 Markdown 文件列表（保留 Vault 相对路径，默认按修改时间倒序） |
| GET | `/api/obsidian/files/{file_id}` | 读取文件内容 |

---

## 20. 持久记忆 `memory.py` — prefix `/api/memory`

存储位置：`data/memory/<space_id>.md`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/memory` | 读取该空间记忆全文 |
| PUT | `/api/memory` | 整体覆盖，body `{content}` |
| POST | `/api/memory/observe` | 追加一条，body `{entry}` |
| POST | `/api/memory/extract` | 从 `messages` 中由 LLM 提炼事实并追加 |

---

## 21. RAG `rag.py` — prefix `/api/rag`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/rag/capabilities` | 返回 PDF 解析、嵌入配置等能力状态 |
| GET | `/api/rag/sources` | 索引源列表与统计 |
| GET | `/api/rag/sources/{source_id}` | 索引源详情 |
| GET | `/api/rag/documents?sourceId=&limit=20&offset=0&building=false` | 分页文档列表；`source_id` 兼容旧调用，`building=true` 只预览当前运行任务的暂存代 |
| GET | `/api/rag/documents/{doc_id}/chunks?limit=10&offset=0&building=false` | 分页切片原文、`cleanedContent` 清洗预览及 `removedLines` 原因、页码/字符区间、token 估算与向量存在状态；不返回向量数组；不可见文档返回 404 |
| GET | `/api/rag/documents/{doc_id}/file?building=false` | 返回当前空间、所选索引代中的本机原始 PDF；不存在或不可见返回 404，已记录的文件修改时间不匹配返回 409；用于按 PDF 页码定位与原文行高亮 |
| POST | `/api/rag/retrieve` | 仅检索，不调用回答 LLM；请求与 query 相同，返回完整检索快照；`elapsedMs` 为后端总耗时（包含查询嵌入，不包含网络传输/回答生成），`timingsMs` 分别记录配置检查、查询嵌入、向量召回、关键词召回、回退扫描和正文读取/融合排序、清洗与精排过滤（`rerankMs`）耗时，单位 ms；`denseBackend=faiss` 表示 FAISS CPU，`indexRefreshMs` 是包含在向量召回内的加载/刷新耗时，`vectorDegradedReason` 在索引异常并回退时返回 |
| POST | `/api/rag/index` | 后台建立文件/目录索引 |
| POST | `/api/rag/web` | URL 列表进入统一后台索引队列，返回 `status=queued/jobId` |
| POST | `/api/rag/papers/{paper_id}/index` | 单篇论文进入统一后台索引队列，返回 `status=queued/jobId` |
| POST | `/api/rag/sources/{source_id}/reindex` | 重建指定索引源 |
| POST | `/api/rag/sources/{source_id}/cancel` | 取消进行中的索引 |
| DELETE | `/api/rag/sources/{source_id}` | 级联删除索引源、文档与切片 |
| POST | `/api/rag/query` | 检索并生成带引用回答，返回命中切片 |

所有写索引接口均为异步入队；客户端通过 `/api/rag/sources` 的 `status/progress`
观察完成状态。重建期间旧活动代继续可查，成功后一次切换。

质量配置通过管理接口 `GET/POST /api/settings/rag` 读写，对所有空间生效，
沿用本机免令牌、远程需要 `X-Admin-Token` 的管理边界。POST 完整配置：

```json
{
  "cleaningEnabled": true,
  "rerankMode": "rules",
  "rerankModel": "",
  "rerankCandidates": 30,
  "minCosine": 0.35,
  "minKeywordCoverage": 0.25,
  "minRerankScore": 0.5
}
```

`rerankMode` 支持 `rules/local/off`。规则模式采用实际余弦相关度、关键词覆盖
和归一化 RRF 分数排序；关键词覆盖或余弦相关度至少满足一项门槛。
`local` 进一步批量计算问题/片段 Cross-Encoder 分数并应用模型门槛；
`rerankModel` 必须指向本机已下载的单分数或二分类模型目录，需要可选
torch/transformers 及 safetensors 权重，不自动下载或执行远程模型代码，
加载失败回退规则精排。`off` 关闭精排与相关性门槛，仍按清洗开关清理正文及去重。

检索快照新增 `rerankMode/rerankFallback/rerankEvaluated`、
`cleanedCandidates/filteredCandidates/needsReindex/thresholds/rejectedCandidates`；
命中新增 `cosineScore/keywordCoverage/rerankScore/removedLines`。
过滤原因最多保留 10 条，空结果不会补入无关片段；这些分数用于筛选与排序，
默认门槛并非经黄金集校准的正确率。多 Worker 配置最长约 5 秒刷新。

新建索引在切片及嵌入前清洗，清洗变更更新索引签名；原文件与页码/字符坐标保留。
旧向量需重新索引后才体现输入清洗，已有切片先在预览和检索返回正文中清理已知推广提示；
重复页边文字的识别需要完整文档的多页上下文，仅在重新抽取时执行。

---

切片预览与检索命中的 `provenance` 可为空（兼容旧索引），新切片包含：

- `version`、`sectionPath`（章节路径）、`sectionSource`（目录/标题等识别依据）、`offsetBasis: "original-page-text"`。
- `sourceSpans[]`：`page` 是从 1 开始的 PDF 物理页；`pageLabel` 是 PDF 内声明的标签，不推断印刷页码。
- `charStart/charEnd` 为原页抽取文本的半开区间，`textStart/textEnd` 为当前切片正文的半开区间（包括切片前缀）；重建所插入的空格/换行不伪造原文坐标。
- `bbox` 为未旋转页面上的文本行矩形（PDF points），无法可靠定位时为空；`pageWidth/pageHeight/rotation` 用于预览高亮。行内截取按整行定位。
- PDF 版面元数据为可选扩展：`layoutVersion`、`chunkType`（body/figure/aside/unknown）、`regionId` 或 `regionIds`、`caption`、`layoutStatus`（confirmed/uncertain）、`regionBoxes[]`（page/pageLabel/bbox/pageWidth/pageHeight/rotation）。
- `textWarnings[]` 表示需核对的图内短字符；`excludedRegions[]` 记录页边排除项的原文、page、kind、charStart/charEnd、bbox 与判定原因。区域框用于图示/旁注蓝框，sourceSpans 的逐行黄色框仍是精确文本来源。
- 分区后的正文与图示可能在重建全文中重排，一个切片的来源区间也可能不连续；pageStart/pageEnd 从 sourceSpans 计算，不能用单个字符区间或大框替代逐段映射。
- 原有切片顶层 `charStart/charEnd` 仍表示抽取/重建全文中的字符区间，与原页字符区间不同。聊天来源同时携带 `docId` 与 `provenance`；历史引用保持兼容。

---

## 附录：curl 速查

```bash
KEY="my-space"

# 健康检查（无需空间头）
curl http://localhost:8000/api/healthz
curl http://localhost:8000/api/llm/status

# 论文（query 参数形式，前端契约）
curl -H "X-Space-Key: $KEY" "http://localhost:8000/api/papers?limit=10"
curl -X POST -H "X-Space-Key: $KEY" \
  "http://localhost:8000/api/papers/fetch?max=10&keywords=image+generation"

# 论文（JSON body 形式，schema 契约）
curl -X POST -H "X-Space-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"query":"diffusion model","max_results":10}' \
  http://localhost:8000/api/papers/fetch

# 任务
curl -X POST -H "X-Space-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"title":"读完 DDPM","priority":"high"}' \
  http://localhost:8000/api/tasks

# Agent 后台运行 + 跟流
RID=$(curl -s -X POST -H "X-Space-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"requirement":"设计一个实验记录工具"}' \
  http://localhost:8000/api/agent/runs | python -c "import sys,json;print(json.load(sys.stdin)['runId'])")
curl -N -H "X-Space-Key: $KEY" "http://localhost:8000/api/agent/runs/$RID/stream"

# 备份导出
curl -X POST http://localhost:8000/api/backup/export -o backup.zip
```
