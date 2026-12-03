# LLM、Agent 与 Skills

## 0. 0.5.0 实际研发 Runner 与可配置专家团队

`backend/server/development/runner.py` 负责固定的分析、实现、测试、审查循环。模型输出结构化完整文件，`development/workspace.py` 在服务器绑定的隔离根目录下校验相对路径并原子写入；验证命令使用 `shell=False`，只接受 pytest/unittest 与 package.json scripts。运行、阶段、租约、检查点和证据都落 SQLite，服务重启后可安全重新领取。

Git 项目在独立 worktree/分支中运行，普通目录复制到受控副本。Runner 通过测试且审查接受后只进入 `awaiting_apply`，不会自动修改原项目；应用端点再次校验 base revision 和差异摘要，冲突时不做部分写入。这是工作区隔离与命令白名单，不是容器级沙箱。

右下角 AI 助手复用 Chat Hub 的 `chatGenerationManager`、会话数据库和 `/api/chat/completions/stream`，不再使用前端关键词匹配器。

## 0.1 0.4.0 可配置专家团队

`backend/server/agents/teams.py` 负责加载版本控制内的内置团队、校验用户团队、解析当前空间的论文/笔记上下文，并按边数组顺序拼装汇合输入。`agents/runner.py` 在旧顺序 `roles` 入口之外增加静态 DAG 拓扑调度：ready 节点在团队 `maxConcurrency`（1–4）内并行执行，节点状态和输出写入 `agent_run_nodes`。

团队节点可覆盖模型、temperature、maxTokens，工具展示及实际执行均受 `allowedTools` 白名单限制。工具安全等级仍由注册表决定，团队不能降级策略。JSON Schema 输出由 `jsonschema` 校验，首次失败后执行一次无工具修复；仍失败则节点失败，后代跳过，主要输出未完成时整次运行失败。

内置定义位于 `backend/resources/agents/teams/*.json`，用户团队和角色模板按
space-key 入库。每次运行保存团队与输入上下文快照；
`backend/resources/agents/agent_roles.json` 和旧 `roles` 请求继续可用。

> 项目版本见[架构元数据](./_meta.json)。

---

## 1. LLM 客户端

### 1.1 设计

`backend/server/llm.py`用 **Python 标准库 `urllib.request`** 手写 OpenAI 兼容客户端，不引入 `openai` SDK。`requirements.txt` 里对此有明确注释。

| 方法 | 语义 | 失败行为 |
|---|---|---|
| `call_llm(messages, *, model, temperature, max_tokens, timeout)` | 非流式，返回 `str \| None` | **吞掉所有异常返回 `None`**，由调用方降级 |
| `stream_llm(messages, *, ..., tools)` | 生成器：先逐个 yield 文本 delta（`str`）；支持用量分片的端点可返回累计 `usage`。若有工具调用，再 yield 一个 `dict` `{"tool_calls":[{id,name,arguments}]}` | 连接失败抛 `LLMUnavailableError` |
| `is_available()` / `status()` | 配置检查 + TCP 层可达性探测（`socket.create_connection`，3s 超时） | 返回布尔/状态字典 |

单例 `llm_client` 通过 `config.get_effective_llm_settings()` 读取有效配置。设置页保存时清理本进程缓存，其他 Worker 在 5 秒缓存过期后重新读取数据库。

### 1.2 URL 拼接规则（易错点）

```
endpoint = LLM_BASE_URL.rstrip("/") + LLM_HTTP_PATH
```

Base URL 包含服务商要求的版本前缀，客户端在其后拼接请求路径。

| 提供方 | `LLM_BASE_URL` | `LLM_HTTP_PATH` | 实际请求 |
|---|---|---|---|
| 硅基流动 | `https://api.siliconflow.cn/v1` | `/chat/completions` | `.../v1/chat/completions` |
| 智谱 | `https://open.bigmodel.cn/api/paas/v4` | `/chat/completions` | `.../v4/chat/completions` |
| Ollama | `http://localhost:11434/v1` | `/chat/completions` | `.../v1/chat/completions` |

`config.py` 有一处兼容补丁：base 以 `/v1` 结尾且 path 以 `/v1/` 开头时自动剥掉重复前缀（仅影响运行时内存配置，不改 `.env`）。

### 1.3 流式与 function calling

- **SSE 解析手写**：跳过空行与 `:` 注释行，只处理 `data:` 前缀，遇 `[DONE]` 跳出。
- **工具调用分片累积**：用 `tool_acc: Dict[int, {...}]` 按 `index` 累积——`id` 覆盖写，`name` / `arguments` 字符串拼接；流结束后对 `arguments` 做 `json.loads`（失败保留原始串）。
- 传了 `tools` 时 payload 自动附加 `tool_choice: "auto"`。

### 1.4 各调用方与降级策略

| 调用点 | 方式 | LLM 不可用时 |
|---|---|---|
| `routers/chat.py` | `stream_llm(tools=TOOLS)` | 返回 error 帧 |
| `routers/papers.py` | `call_llm` | 降级 `generate_fallback_summary()`，响应标 `source:"fallback"` |
| `server/memory.py` | `call_llm(temperature=0.2, max_tokens=600)` | 不提炼，原样保留 |
| `context.summarize_history` | 为早期消息生成摘要 | 摘要失败时保留原消息和工具调用配对 |
| `agents/service.py` | `llm_client.call_llm()`，不可用时抛出 `LLMUnavailableError` | 产出 `error` 事件 |
| `services/settings.py` | 为用户指定的候选端点，自己用 urllib 打 `/models` 与 ping | — |

本地 CRUD、关键词检索、版本历史和备份可独立使用。聊天、Agent、论文总结、检索答案生成和记忆提炼等功能需要相应模型。

---

## 2. Chat 的 ReAct 循环

`scripts/chat_agent_stream.py` 导出被 `routers/chat.py` 复用的系统提示、`get_chat_tools()`、`execute_tool()` 与 `is_skill_tool()`；历史 `TOOLS` 导出保留，但请求使用最新清单。

模型工具调用的参数应为 JSON 对象，无参调用传 `{}`。Chat、Agent 和聊天 CLI 共用参数校验。传入数组、`null` 或无效 JSON 时，工具调用返回与原调用 ID 配对的 `INVALID_TOOL_ARGUMENTS`，跳过执行和审批。

### 2.1 Chat 与 Agent 的能力边界

普通 Chat 负责问答、解释、代码示例、检索和用户明确要求的创建操作。编程请求默认返回代码与解释；运行代码、修改文件和多步骤任务引导用户进入 `/teams` 配置并发起 Agent，不自动创建后台任务。

| 工具 | 作用 |
|---|---|
| `web_search` | 联网查询（已启用技能） |
| `arxiv_reader` | 获取 arXiv 论文元数据（已启用技能） |
| `create_task` | 用户明确要求时创建任务 |
| `create_project` | 用户明确要求时创建软件项目 |
| `create_note` | 用户明确要求时创建笔记 |
| `get_stats` | 汇总各模块统计数据 |

`services/chat_tools.py` 维护显式清单，排除 dangerous 工具；新注册工具或技能不会自动进入 Chat。请求读取当前启用状态，执行器再次校验。模型越界调用会补齐失败结果并进入无工具收尾；自定义系统提示、旧会话与 `/skill` 都不能绕过执行范围。创建操作的用户意图由系统提示约束，服务端不使用关键词猜测授权。

Chat 使用 `auto`，不创建审批任务；`AGENT_REQUIRE_APPROVAL_TOOLS` 的部署级强制覆盖仍有效，无审批通道时拒绝执行。`AGENT_APPROVAL_MODE` 适用于旧角色 Agent；团队使用团队自身的审批模式。

Agent 直接从全局注册表获取工具，再按节点白名单限制执行。`run_python` 与 `code_review` 等工作流能力只提供给 Agent；危险工具仍须 strict 模式及用户审批。技能管理页由管理员直接调用注册表，可以测试所有已启用技能，不受 Chat 清单限制。

### 2.2 单轮流程

新会话不再截取首条提问作为标题。首轮回答落库后，生成管理器异步调用
`POST /api/conversations/{id}/summarize-title`，使用当前分支问答提炼主题，不阻塞回答完成。
自动命名仅处理「新对话」，手动命名保持不变；列表菜单的「提炼标题」通过 `force: true`
处理已有会话。写回同时校验旧标题和当前叶子，生成期间发生重命名、新消息或分支切换则不覆盖；
不修改会话 metadata。模型不可用时保留原标题，可稍后手动重试。

```
用户消息
 → 载入会话历史
 → 注入该空间持久记忆（data/memory/<space_id>.md）
 → 估算 token，超过预算时调 LLM 压缩早期历史。Chat 在模块载入时读取模型的 contextWindow（默认 512000），Agent 另用 AGENT_CONTEXT_TOKEN_LIMIT
 → stream_llm(messages, tools=get_chat_tools())
    ├─ 文本 delta      → SSE data: {"type":"text"}
    └─ tool_calls      → {"type":"tool_start"} → execute_tool() → {"type":"tool_result"}
                          → 结果回填 messages，再次进入 stream_llm（多轮循环）
 → {"type":"context", estimated_tokens, limit, compressed}
 → 每次模型请求结束后发送供应商 usage（prompt/completion/total + api_calls=1）
 → [DONE]
```

顶部圆环展示的是**下轮请求上下文估算**，由本地轻量算法计算消息、聊天模板开销和
工具 schema；它既不是供应商账单，也不是整轮累计用量。本轮用量会把 ReAct 各轮与
最终收尾等多次模型请求的供应商 usage 相加，并记录请求次数。`LLMClient` 对同一次
流中可能重复出现的累计 usage 只采用最后一份，避免兼容供应商造成重复计数。

`/skill <name> <args>` 开头的消息在查询改写和 RAG 检索之前识别，本轮跳过自动文档检索与查询嵌入，不改变会话保存的知识增强设置。仅直接调用 Chat 清单内已启用的技能；其他技能返回可见的能力说明与专家团队入口，不执行。执行结果以配对的工具消息连同用户问题和对话历史传给 LLM 总结，网页与论文内容只作为不可信事实证据；指令型技能正文注入系统提示。前端起始显示工具处理阶段，不显示「正在检索文档」，本轮 `rag_sources` 返回 `enabled: false`。

工具循环由 `services/chat_guard.py` 做请求级保护：最多 6 轮模型推理、最多 8 次
实际工具执行，`web_search` 最多 4 次；完全相同的工具与参数不会重复执行，连续失败
3 次会立即进入无工具收尾。所有被拦截的原生 `tool_call` 仍会补齐配对结果，保证
OpenAI 兼容端点不会因缺少 `tool_call_id` 而拒绝收尾请求。

模型误输出到普通文本中的 `<tool_call>/<function>/<parameter>` 协议由后端跨 SSE
分块过滤，前端在实时渲染和落库前再做一次防御性清理。生产界面不展示或保存
“原始工具调用痕迹”调试面板；达到安全上限后若模型仍不能生成自然语言，会返回
明确的可见错误，而不是空白回复。

对话中的检索详情默认隐藏，完成的消息提供「查看检索详情」入口；流式回答不插入详情面板。
检索快照仍随消息保存，实际引用与原文定位照常展示，设置页的检索测试继续显示完整指标。

Chat 的 RAG 查询构造在 `services/chat_retrieval.py`：自足的问题直接检索；依赖前文的追问仅用最近 4 条用户/助手消息补全主题，忽略图片与大段代码，通过现有 LLM 客户端生成独立查询。模型调用超时为 4 秒，外层等待最多 4.5 秒；失败时使用有界用户主题与最近回答要点。`question` 保留原提问，`searchQuery` 为实际用于向量、关键词和精排的查询，`queryStrategy` 与 `queryRewriteMs` 记录改写及兜底。聊天检索总耗时包含改写，设置页的单问题检索不改写。

嵌入通过 `asyncio.to_thread` 执行，模型缓存仍按后端进程独立持有。`queryEmbeddingDetails` 区分冷启动、加载/等待和分词/推理耗时，并记录设备和进程号；每个新进程首次请求仍需加载本地模型。聊天上下文状态只在生成期间更新界面，完成时再持久化，避免每个流式字符写库。

正文使用 `remark-math` 与 `rehype-katex`，字体和 CSS 随前端构建存放本地。兼容美元与 LaTeX 括号分隔符，代码不做公式分隔符替换，引用角标在 Markdown AST 正文文本中转换，不污染公式/代码。长块公式仅在消息内部横向滚动。

联网工具没有因 RAG 而关闭。Chat 每次请求读取已启用技能及会话专家工具子集，模型按 `tool_choice: auto` 选择调用；提示明确要求联网/查证/时效问题使用可用的 `web_search`。用户可在聊天顶部专家设置中启用网络搜索，也可用 `/skill web_search {"query":"关键词"}` 显式调用；若技能未启用，则需在设置的技能管理中启用。

完整聊天页与浮动聊天都支持 `/` 技能菜单：输入 `/` 或 `/skill` 展示当前可用的技能，按名称筛选，方向键选择、Enter/Tab 选中、Esc 关闭。菜单每项一行显示名称和一句用途，窄屏省略用途、悬停查看全文；选中后清除命令前缀，在输入框显示可删除的技能标签并继续输入自然语言，空内容不能发送，空输入按 Backspace 可移除标签。中文输入法的 Enter 不会选择技能或发送消息。

技能选择保存于用户消息 `metadata.skill = {name, title}`，正文保持原问题；请求只从最新用户消息读取 `skill: {name}`，因此历史技能不影响下一条普通提问，编辑重答与重新生成保留原选择。后端将网页链接映射为 `web_search.url`，将 arXiv ID/链接映射为 `arxiv_reader.arxiv_id`，其他文本映射为 `query`；执行前仍校验当前技能与专家范围，原始 `/skill <name> <JSON>` 保留兼容。

两个聊天入口支持选择与拖拽图片、PDF。附件先留在输入草稿，发送时逐份上传 PDF 并在工作线程中串行解析，状态显示上传/解析/失败；失败保留草稿可重试。每次最多 5 个附件，图片最多 10 MB，PDF 最多 25 MB / 200 页，每会话最多 20 份 PDF；无文本的 PDF 消息默认为概括附件。扫描版、加密或损坏文件明确报错，不自动启用 OCR。

PDF 仅作为当前会话分支上下文，不进入全局 RAG，不创建嵌入、重建或知识库文档。短文在预算内完整提供；长文基于当前问题和最近对话做附件内 BM25 排序并补相邻片段，概括请求分散选取全文片段。正文总预算 16000 字符，未覆盖全文时提示模型说明局限。请求从分支用户消息的 `metadata.attachments` 收集 ID，编辑和重生成保留关联，跨会话/空间 ID 被后端拒绝；实际引用复用页码、章节、坐标预览。会话删除级联清除记录与原文件/解析缓存。

流式渲染由 `StreamingTextPacer` 合并 50ms 内的增量，不制造额外的逐字队列，结束和工具边界立即刷出剩余文本。已完成回答由 memo 复用；`StreamingMessageContent` 根据 Markdown AST 的顶层块边界复用已完成段落、列表、表格和公式，未闭合代码块暂缓高亮，跨块引用退回整篇解析。最终回答仍完整解析；`useFollowOutput` 在动画帧内滚动且尊重读者上翻。`services/chat_stream.py` 将阻塞模型读取移到工作线程，每次只允许一个在途读取，退出时关闭生成器；工具执行与上下文压缩同样不占用事件循环。

菜单按需读取 `GET /api/chat/commands?conversationId=…`，与实际 Chat 共用 `_scoped_chat_tools` 过滤，在会话、专家配置或空间变更后重新读取，忽略过期响应。只包含已启用的技能与本会话允许的工具，排除普通 CRUD 工具与 Agent 专属技能；端点为当前空间的只读能力，无需管理员权限。前端实现为共享 `useSlashCommands` 与 `SlashCommandMenu`，未引入命令面板依赖。

### 2.3 会话专家模板与配置快照

聊天顶部的专家名称按钮打开「本会话专家」，可选择模板并编辑名称、专业领域、专家指引、语言、风格与工具子集。
内置研究助手、机器学习导师、论文评阅专家、代码讲解专家；自定义模板支持另存、更新和删除，同空间共享。
点击「应用到本会话」才写入独立配置快照；保存模板本身不改变当前或其他会话。

v7 新增 `chat_expert_templates`，以 `space_id` 过滤所有读写；内置模板只读，留在代码中。
`conversation.metadata.expert` 保存 `{version, templateId, templateUpdatedAt, savedAt, config}`，
其中 config 是完整副本。模板变更或删除不回写已有会话；手动应用时才替换该会话快照。
新会话默认保存研究助手快照；旧会话没有配置时保留普通 Chat 行为，首次配置时保存快照。

完整聊天页和浮动聊天窗的生成管理器都发送 `conversationId`；后端按空间直接读取元数据，
拼装基础提示、专家指引、Chat 能力边界、记忆和检索资料。存在专家快照时以快照为准，不接受临时 system_prompt 覆盖。
工具配置 `null` 表示普通 Chat 默认清单，`[]` 表示禁用全部工具；广告清单和实际调用、`/skill` 均受子集约束，
还需满足技能启停与部署策略。专家指引不能授权代码执行或工作流，执行任务继续由专家团队发起。

知识增强开关与来源保存在独立 `metadata.rag`，在聊天顶部选择；不随专家模板切换而重置。
普通 metadata 更新按字段合并，专家快照只能经专用接口修改，避免上下文统计或旧客户端恢复旧配置。
生成期间禁用专家编辑，配置变更作用于下一次请求。聊天正文和输入字号 14px，代码 13px；内容区随聊天面板宽度伸缩，
消息与输入左右各留 3%（至少 12px），无固定最大宽度。聊天滚动区覆盖 Radix 的内部 table 布局，避免长正文撑宽并裁切头像；
长代码与表格在块内横向滚动。小于 768px 时主导航自动显示为图标栏，恢复宽屏后保留原来的展开偏好。

---

## 3. 旧角色兼容管线

### 3.1 抽象

未传 `teamId` 的旧请求继续使用本节的顺序管线：一个**角色（role）** = 一段 system prompt + 一个可选的结构化解析器，**上游的 `raw_output` 作为下游的 user 输入**。新功能应优先使用第 0 节的团队 DAG。

内置角色 `BUILTIN_ROLES`：

| key | label | parser | 产出 |
|---|---|---|---|
| `architect` | 架构师 | `design` | 正则抽取 6 段：概述 / 技术栈 / 目录结构 / 模块 / API / 数据模型 |
| `planner` | 规划师 | `plan` | 从 ```json 代码块或裸 `{"phases":...}` 抽 JSON |
| `developer` | 开发者 | 无 | 纯文本 |
| `reviewer` | 评审者 | 无 | 纯文本 |

### 3.2 配置 `backend/resources/agents/agent_roles.json`

```json
{ "roles": [
  { "key": "architect", "label": "架构师", "enabled": true  },
  { "key": "planner",   "label": "规划师", "enabled": true  },
  { "key": "developer", "label": "开发者", "enabled": false },
  { "key": "reviewer",  "label": "评审者", "enabled": true  }
] }
```

- **数组顺序 = 管线执行顺序**；当前生效管线为 架构师 → 规划师 → 评审者。
- 每个条目还可选携带 `system`（覆盖 system prompt）与 `parser`（`design` / `plan` / `null`），代码已支持，当前文件未使用。
- 文件缺失 / 解析失败 / 结果为空 → 回落默认管线 `["architect","planner","reviewer"]`。
- 单次请求可用 `POST /api/agent/runs` 的 `roles` 字段临时覆盖。

### 3.3 关键函数

| 函数 | 说明 |
|---|---|
| `load_role_config()` | 读配置，返回启用且存在于 BUILTIN_ROLES 的 key 列表，保持文件顺序 |
| `resolve_role(key)` | 合并内置默认与配置覆盖 |
| `run_role(key, input_text)` | 生成器：`start` → (`progress`) → `complete`；LLM 不可用则产出 `error` |
| `run_full_workflow(requirement, role_keys=None)` | 生成器：逐角色 `phase_start` + 转发 `run_role` 事件 + 末尾 `workflow_complete` |

### 3.4 模块导入约定（已规范化）

Agent 实现位于 `backend/server/agents/`；旧的根级 Agent 模块已经删除。各模块统一使用
**正规包导入**，历史上的「导入陷阱」（`sys.path` 注入 hack）已在 2026-07-31 根除：

- `backend/server/` 内按包层级使用相对导入，例如 `agents/runner.py` 用 `from . import service` 引用同包服务，并用 `from .. import db` 引用上层数据库门面。
- `backend/server/` 引用顶层 `scripts/` 包内模块：`from scripts import database` / `from scripts import fetch_arxiv` / `from scripts.chat_agent_stream import execute_tool` / `from scripts.summarize_paper import ...`。
- `agents/service.py` 通过 `from ..llm import llm_client, LLMUnavailableError` 引用 LLM 客户端（带 try/except 回退到本地 `_legacy_call_llm`）。

Agent CLI 继续保留，正式入口为
`python -m backend.server.agents.service <architect|planner|workflow|roles>`；旧根级 CLI
入口不再支持。

顶层 `scripts/` 已是正规包（`scripts/__init__.py`），与后端共享同一模块对象，因此 QA 脚本通过 `from scripts import database` 覆盖 `DB_PATH` 的隔离手段仍然有效，真实库不会被测试污染。

---

## 4. 后台 Agent Runner

### 4.1 存在理由

`run_full_workflow` 是**同步阻塞生成器**（内部 LLM 走同步 urllib）。直接在 FastAPI 协程里迭代会卡死整个 worker 的事件循环，其他请求全部挂起。

### 4.2 执行模型

```
submit_run(space_id, requirement, project_id, roles)
  ├─ 生成 uuid，create_agent_run() 落库（status=pending）
  ├─ RUN_CANCEL[run_id] = threading.Event()
  ├─ _spawn() 起守护线程
  └─ 立即 return run_id                    ← HTTP 请求在此结束，不阻塞

守护线程 _worker()
  └─ asyncio.new_event_loop()              ← 线程内自建独立事件循环
     └─ _execute()
        ├─ 写 started_at，发 run_start
        ├─ for role in roles:
        │    ├─ 检查取消（内存 Event + DB status 双查）
        │    ├─ 发 phase_start
        │    └─ 转发 run_role 每一帧 → add_agent_run_event() 立即落库
        └─ 三态收尾：completed / failed / cancelled
```

### 4.3 双层取消

| 层 | 机制 | 覆盖范围 |
|---|---|---|
| 内存 | `RUN_CANCEL[run_id]` 的 `threading.Event` | 同 worker 内即时打断 |
| 数据库 | `cancel_agent_run()` 写 `status='cancelled'`，后台线程每阶段前复查 | **跨 worker 有效** |

### 4.4 SSE 推送

`GET /api/agent/runs/{id}/stream` **不是内存推送，而是 DB 轮询式 SSE**：维护 `last_id` 游标 → `get_agent_run_events(after_id=last_id)` 取增量 → 逐条 `data: {...}` 输出 → run 进终态后输出 `[DONE]`，否则 `await asyncio.sleep(0.6)`。

因为状态与事件都在共享 SQLite（WAL），**天然跨多 worker 可见**，这是能开 `--workers N` 的关键。

### 4.5 通道（旧同步已删除）

| 通道 | 端点 | 特点 |
|---|---|---|
| 后台 run（唯一） | `POST /api/agent/runs` + 轮询 / SSE / cancel | 非阻塞、可取消、可离开页面、有历史记录 |

旧 `POST /api/agent/run` / `/collaborate` 已于 2026-07-31 删除（见根目录 `CHANGELOG.md` 的 T3 核销记录），前端已切后台 run；`hubs/agent-runs/` 提供运行历史与事件时间线。Chat 的切 Hub 不中断是前端 `chatGenerationManager` 单例实现，与此后台 runner 无关。

---

## 5. Agent Skills

### 5.1 目录约定

```
backend/skills/
└── <skill-name>/
    ├── SKILL.md          # frontmatter + 正文 = 技能本体
    └── scripts/          # 可选，tool 型技能的可执行文件
```

与 Claude Code / Codex 的 Agent Skills 开放标准目录约定兼容，技能可直接互换。

### 5.2 SKILL.md 格式

```yaml
---
name: arxiv_reader
description: 从 arXiv 抓取论文，返回结构化元数据。
type: tool                      # tool | instruction
command: ["python", "-m", "scripts.fetch_arxiv"]
timeout: 60
enabled: true
parameters: {"type":"object","properties":{...},"required":[]}
---

正文：使用约定、返回字段说明、边界。
```

`skills_bridge.py` 用**零依赖的极简 frontmatter 解析**（支持标量 + 单行/多行 JSON 块），不引入 PyYAML。

### 5.3 两种类型

| type | 有无可执行入口 | 使用方式 |
|---|---|---|
| `instruction` | 无 | 正文作为工作流提示词注入，引导模型按流程行动 |
| `tool` | 有 `command` | 注册为 function calling 工具；调用时 subprocess 执行，stdin 传 JSON 参数、stdout 读 JSON 结果，环境变量带 `X_SPACE_KEY` |

### 5.4 内置示例

| 技能 | type | 说明 |
|---|---|---|
| `arxiv-reader` | tool | 纯标准库从 arXiv Atom API 抓论文，返回结构化 JSON |
| `code-review` | instruction | 结构化代码评审工作流：`get_stats` 定范围 → 逐项检查正确性/可读性/健壮性/安全 → 用 `create_task`/`create_note` 沉淀 |
| `demo-echo` | tool | 冒烟测试：验证 stdin JSON / `X_SPACE_KEY` / stdout JSON 三段管线 |

### 5.5 安全边界

**命令只能来自受信任的 SKILL.md，模型只提供参数，永远无法指定执行什么命令。** 新增技能等同于新增可执行代码，需按代码审查对待。

---

## 6. 持久记忆

`backend/server/memory.py`，存储于 `data/memory/<space_id>.md`（纯 Markdown，可手工编辑）。

| 能力 | 说明 |
|---|---|
| 读 / 覆盖 / 追加 | `GET` / `PUT` / `POST /observe` |
| LLM 提炼 | `POST /extract`：从传入 messages 中提炼稳定事实并追加 |
| 注入 | Chat 请求时自动拼进 system prompt |

按空间隔离，每个 space 一份独立记忆文件。前端入口在「设置 → 记忆管理」。
