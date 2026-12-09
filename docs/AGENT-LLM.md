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

### 聊天中的任务归属与派发

主聊天页和悬浮助手共同使用消息级任务识别。比如“记一条待办：复核表 3”会创建任务；接着说“再用 macro-F1 算一遍”会关联该任务并派发。新会话可以按任务标题或项目名找回已有工作。出现多个候选时先在消息下选择。发送前可手动切换为只聊天、新建任务、关联已有任务，并指定仅记录或派发。

识别会优先使用明确措辞、空间内的任务和当前分支的父消息。对含义不明的表达，已配置的模型可辅助判断。工作台按输入和团队支持的上下文选择执行者，没有匹配的团队时使用内置研究分析师。派发时提供本次要求、已有任务的最近指令与最近一次运行信息。任务状态、团队审批和运行结果仍由任务中心和运行中心管理。

“第二篇讲了什么”在聊天中回答。“把刚才第二篇论文交给合适的团队研读，重点看弱标签怎么用，完成后记到我的笔记里”会产生后台运行。服务端沿当前用户消息的父链恢复实际展示的论文清单，再到当前空间核验第二项。已经删除的条目保留原序号。若序号失效或“这篇”可能指向多篇，回执会列出仍然可选的论文，等待用户指定。用户明确要求只看附件或本轮不用工作台资料时，识别器按该来源限制作答。

执行者从接受论文输入的当前空间 DAG 团队中选择。用户点名的团队优先，研读重点与团队名称、说明有明确匹配时可选用相应专门团队，常规论文研读使用内置论文评审团队。运行快照记录具体论文和重点，附入已索引正文的有限片段、页码和章节。缺少正文时标注采用摘要、已有总结或仅有元数据。节点按用户原始要求执行，论文内容和上游输出只作为证据。

有研读重点时，系统在该论文已发布的 SQLite 全文索引里按关键词查找相关页。命中片段排在前面，余下位置按文档顺序取样，单篇最多五段。未命中或索引未启用全文搜索时，快照标明按文档顺序取样，回答时应说明证据覆盖范围。

用户明确要求把完成结果保存为笔记时，派发前会检查当前会话的笔记权限与部署审批策略。最终笔记由运行交付流程负责，回执可用于跟踪同一项运行。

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
| `get_stats` | 默认返回本空间的论文、笔记、项目、任务总数及待办数。传入 `{"scope":"agents"}` 查询可用专家团队、角色模板、团队节点和活跃运行 |
| `list_library_papers` / `read_library_paper` | 查询本空间的馆藏与单篇详情，可区分作者摘要、已存总结和已索引的 PDF 正文片段 |
| `search_library_notes` / `read_library_note` | 查找知识笔记，返回命中原文，支持按记录 ID 分段读取 |
| 管理员已启用的外部指令技能 | 读取本机安装包的工作指引，按需读取该包的参考文本 |

“当前有多少 Agent”使用专家团队页的内置与本空间自定义配置，以及运行状态总览中的实时计数。
角色模板可以被多个团队采用，团队也能多次运行。回答分别列出这些数量，团队配置入口为 `/teams`，运行历史为 `/agent-runs`。

工具在 `@register_tool` 声明 `display_name`、`module` 及 `surfaces`，默认入口为 `("team",)`。显式声明 `"chat"` 且策略允许的工具可以配置给聊天专家。项目技能在 `ai-research-os.json` 声明 `displayName` 和 `surfaces`，缺省仅提供给团队。宿主安装且管理员已启用的外部技能继续提供只读指引。聊天专家设置及团队编辑器均从后端读取能力目录，以稳定工具 ID 保存选择。模型本轮接收的工具还受会话配置、个人技能写入意图和审批策略限制。执行时再次校验可用范围。

| 模块 | 已接入普通聊天或聊天委托的操作 | 其他主要操作的入口 |
|---|---|---|
| 论文中心 | 查询目录、读取库内论文、委托团队研读 | 论文中心管理入库记录和索引 |
| 知识库 | 检索、阅读、创建笔记 | 知识库编辑笔记和查看历史 |
| 专家团队与运行 | 统计团队并启动委托 | 专家团队编辑 DAG，运行历史处理待审批操作 |
| 任务与研发项目 | 创建、统计、关联已有任务 | 任务页更新状态，研发实验管理项目 |
| 实验、公式与引用 | 就用户提供的内容答疑 | 对应模块同步实验、识别公式和导出引用 |
| 设置与备份 | 查找、复用和保存当前空间的个人技能 | 管理入口配置模型、技能安装和备份 |

Chat 使用 `auto`，不创建审批任务；`AGENT_REQUIRE_APPROVAL_TOOLS` 的部署级强制覆盖仍有效，无审批通道时拒绝执行。`AGENT_APPROVAL_MODE` 适用于旧角色 Agent；团队使用团队自身的审批模式。

Agent 直接从全局注册表获取工具，再按节点白名单限制执行。`run_python` 与 `code_review` 等工作流能力只提供给 Agent；危险工具仍须 strict 模式及用户审批。技能管理页由管理员直接调用注册表，可以测试所有已启用技能，不受 Chat 清单限制。

### 2.2 单轮流程

回答保存后，标题仍为「新对话」的会话会在后台调用
`POST /api/conversations/{id}/summarize-title`，根据当前分支的问答提炼主题。
若标题模型超时或返回无效结果，系统从用户提问中取一段简短文字作为标题。
只有任务回执的会话，在成功新建或关联任务后即可用任务名称命名。打开仍叫「新对话」的旧会话时，也会按相同规则补名。
自动命名保留会话的活动时间。写回时校验原标题和当前分支，以保护期间发生的手动改名或分支切换。
会话菜单的「提炼标题」通过 `force: true` 主动重新命名，提炼失败时保留原标题并提示用户。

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

`/skill <name> <args>` 开头的消息在查询改写和 RAG 检索之前识别，本轮跳过自动文档检索与查询嵌入。Chat 先按会话权限检查技能。内置搜索将真实结果交给模型总结；外部指引作为工具消息交给现有多轮循环，可以继续读取包内参考资料或调用本会话允许的其他工具。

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

Chat 每次请求读取已启用技能及会话专家工具子集，模型按 `tool_choice: auto` 选择调用。用户可在聊天顶部专家设置中选择联网搜索，也可用 `/skill web-search {"query":"关键词"}` 显式调用。技能可在设置的技能管理中启用。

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

新会话自动按问题选用资料。「我的实验记录中怎样计算 PCA」会查询索引，「PCA 是什么」直接回答。论文清单、团队数量和委托进度分别读取对应的工作台记录。完整聊天与浮动助手共用这条路径。

聊天顶部的「文档来源」可限定索引检索的范围，保存在独立的 `metadata.rag`。旧会话关闭或清空过的来源继续生效。用户说「只看刚上传的 PDF」时仅使用指定附件，说「这次不用我的资料」时跳过工作台资料与长期记忆。要求只查当前项目文档且尚未指定来源时，助手会请用户选择来源或上传文档。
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

### 5.1 安装与移植

```
backend/skills/
└── <skill-name>/
    ├── SKILL.md              # 必需，YAML 元数据和操作说明
    ├── scripts/              # 可选，可执行辅助脚本
    ├── references/           # 可选，补充资料
    ├── assets/               # 可选，模板等资源
    └── ai-research-os.json   # 可选，本工作台的工具绑定
```

项目自带技能放在 `backend/skills/`。已在后端电脑安装的技能可原地使用。进入「设置 → 扩展能力 → 全局技能」，点击「重新扫描」，按来源找到技能并启用。后续请求会在各后端 worker 中刷新目录。这里的 `~` 是**运行后端的操作系统用户**的主目录。[Agent Skills 规范](https://agentskills.io/specification)

| 来源 | 自动扫描的目录 |
|---|---|
| 共享技能目录 | `~/.agents/skills/` |
| Codex | `$CODEX_HOME/skills/` 和其 `.system/` 子目录，默认使用 `~/.codex` |
| WorkBuddy | `~/.workbuddy/skills/` |
| CodeBuddy | `~/.codebuddy/skills/` |

工作台扫描以上目录中直接安装的技能包，外部包默认关闭。管理员启用后，该部署的普通聊天可从 `/` 菜单选择该技能，专家团队可在节点工具列表中勾选。工作台只读原文件，各宿主分别管理自己的启停状态。API 的 `name` 是本工作台稳定的调用 ID；例如项目的 `arxiv_reader` 和外部的 `workbuddy-arxiv-reader` 可以同时使用。团队和会话配置保存这个 ID。

外部技能可用 `{}` 读取正文，用 `{"reference":"references/guide.md"}` 读取包内 UTF-8 文本。较长的参考资料会返回 `nextOffset`，下次调用时通过 `offset` 续读。工作台不会运行外部包里声明的命令，或自动接管原宿主的插件、MCP 连接和登录状态。实际可执行的步骤取决于当前会话或团队具有的工具。

例如，要在 Codex 或 DeepSeek Harness 项目中使用 arXiv 检索，可把整个 `backend/skills/arxiv-reader/` 复制到目标项目的 `.agents/skills/arxiv-reader/`。WorkBuddy 可从「添加技能 → 上传技能」导入本地包。使用 arXiv 检索时，宿主需要能运行 Python 并访问 arXiv。[Codex 技能目录](https://learn.chatgpt.com/docs/build-skills) · [DeepSeek Harness 技能目录](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) · [WorkBuddy 导入说明](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)

### 5.2 SKILL.md 格式

```markdown
---
name: arxiv-reader
description: 根据 arXiv ID、链接或关键词查找论文，核对作者、摘要和论文版本。
---

在技能目录运行 `python -X utf8 scripts/fetch_arxiv.py`，通过标准输入传入 JSON。
例如 `{"arxiv_id":"1706.03762v2"}`。从返回的 papers 中读取摘要、版本和链接。
```

`name` 与目录同名，最多 64 个字符，可使用小写字母、数字和单词之间的连字符。`description` 必填，最多 1,024 个字符。加载器使用 PyYAML 解析文件头，支持多行描述和由字符串键值对组成的 `metadata`。

### 5.3 工作台如何调用技能

仅有标准文件时，工作台把技能登记为指令型，调用时向模型提供正文。附带脚本或参考文件可以在正文中说明，目录本身不会触发执行。

需要直接注册为函数工具时，部署者可在 `ai-research-os.json` 指定 `command` 参数数组、`parameters` 对象 schema 和 `timeout` 秒数。工作台以技能目录为工作目录，通过标准输入发送 JSON，从标准输出读取 JSON，并用环境变量 `X_SPACE_KEY` 传递空间。可选 `toolName` 指定模型和团队配置使用的工具 ID。例如 [arxiv-reader 的绑定](../backend/skills/arxiv-reader/ai-research-os.json) 使用 `arxiv_reader`，已有团队、历史消息和工具白名单可继续引用它。

管理 API 和 Chat 显式技能命令都接受包名和工具 ID。Chat 仍会检查当前会话可用工具。每个技能的全局启停保存在 `data/skills/` 下，所有 worker 在后续调用时读取。

旧格式自定义技能可继续使用原文件头。迁移某个包时，把工具 ID 填入 `toolName`，把命令、参数和超时移入本地绑定。旧包若在文件头写了 `enabled: false`，可先用新版管理页禁用一次，将该选择保存到数据目录，再替换技能文件。

### 5.4 内置示例

| 技能包 | 工作台类型 | 说明 |
|---|---|---|
| `arxiv-reader` | tool | 纯标准库从 arXiv Atom API 抓论文，返回结构化 JSON |
| `web-search` | tool | 搜索网页或读取给定 URL，返回来源链接 |
| `code-review` | instruction | 按影响程度给出有代码依据的评审发现及修复建议 |
| `demo-echo` | tool | 冒烟测试：验证 stdin JSON / `X_SPACE_KEY` / stdout JSON 三段管线 |

### 5.5 个人技能

在「设置 → 扩展能力 → 个人技能」写下该技能适用的任务和具体做法。例如，将「读论文时先列作者主张，再逐条找证据，标出只能由摘要支持的判断」保存为一个技能。在同一空间的聊天输入框键入 `/`，按名称选择它，再输入论文问题。也可以手动输入 `/skill personal:<id> 问题`。

普通聊天通过 `list_personal_skills` 查找已启用的技能，通过 `read_personal_skill` 读取当前版本。专家工具清单和团队节点可以分别配置这些只读能力。正文作为工具结果提供给模型，查询论文、阅读笔记等步骤仍要使用当前会话或节点已有的工具。管理页可编辑指令、启停技能和恢复旧版本。[个人技能 API](./API.md#141-个人技能-apipersonal-skills)

### 5.6 在对话中积累和改进技能

例如，先说「把逐条对照作者主张与证据的做法存为论文评审技能」，之后接着说「再加一条实验可复现性检查」。助手可在第一次请求创建技能，在当前分支取得它的 ID 后，把新增步骤追加到同一技能的下一版。「这次用三列表格」只影响当前回答。语言或语气等单一偏好可在专家设置或长期记忆里维护。

1. `assess_skill_change` 接收拟议的名称、用途、步骤，返回一份有限的候选清单，包含空间内的技能简介和本轮可用的相关工具。模型根据输入资料、目标和产出判断是否直接使用已有能力。读取候选正文要经过 `read_personal_skill`。如果多个候选指向不同工作流程，助手应先请用户指定。
2. 对明确要求长期保存或改进的请求，`save_personal_skill` 支持复用、扩展和创建。扩展用实际读取的版本号，默认追加新步骤；明确要求改写时可提交替换文本。复用会返回已有版本。保存成功后，回复中的技能链接指向此次操作的版本。
3. 新建前会在写事务中核对评估时的空间目录，已有技能的编辑则核对该技能当前版本。并发变更使先前判断失效时，工具会返回冲突。已保存消息或团队节点的成功回执可用于重试；缺少稳定消息标识的直接调用仅依赖版本和内容去重。

个人技能只保存指令。助手评估时也会比较当前可用的宿主工具，按本轮权限调用；宿主技能包、命令绑定和工具源码由部署者维护。

---

## 6. 持久记忆

`backend/server/memory.py`，存储于 `data/memory/<space_id>.md`（纯 Markdown，可手工编辑）。

| 能力 | 说明 |
|---|---|
| 读 / 覆盖 / 追加 | `GET` / `PUT` / `POST /observe` |
| LLM 提炼 | `POST /extract`：从传入 messages 中提炼稳定事实并追加 |
| 注入 | Chat 请求时自动拼进 system prompt |

按空间隔离，每个 space 一份独立记忆文件。前端入口在「设置 → 记忆管理」。
