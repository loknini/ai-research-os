# Changelog

本项目并非严格语义化版本发布，以下按**里程碑**记录关键架构与文档变更。版本号仅作阶段标记。

---

## [Unreleased]

### 2026-12-07 · RAG 索引并发清理

- 清理数据源、索引代次或单篇文档时，在同一个 SQLite 写事务里选取并删除切片和全文索引记录，避免并发写入时删错或遗漏记录。

### 2026-12-04 · 跨任务 Agent 状态总览

- 侧边栏集中展示当前空间的后台运行。在任何页面都能查看并行工作的专家、研发阶段和待处理的工具审批，并可直接打开对应运行的审批记录。

### 2026-12-04 · 从聊天关联和派发任务

- 聊天页与悬浮助手支持识别闲聊、新任务和已有任务的后续要求，可手动选择归属和执行方式。多个候选任务或项目可在原消息下选择。
- 任务回执记录在当前空间的用户消息上。派发后可直接打开任务和后台运行，重复处理同一条消息复用同一回执。

### 2026-12-03 · 本机技能发现与前端路径别名

- 技能管理支持直接读取 Codex、WorkBuddy、CodeBuddy 和共享技能目录。外部技能按来源分别启用，聊天与专家团队可加载指引和包内参考文本。
- 前端将 `@/*` 显式映射到 `./src/*`，移除 TypeScript 6.0 已弃用的 `baseUrl`。

### 2026-12-03 · Agent Skills 开放格式

- 四个内置技能包使用与目录一致的标准名称，本地工具绑定独立保存。Chat 支持按标准名称调用，原有团队配置、工具 ID 和历史会话继续可用。
- 技能管理页显示包名，启停状态保存到本机数据目录。加载器支持标准 YAML 多行描述和元数据，兼容旧格式自定义技能。

### 2026-12-03 · 聊天发送、工具调用与公式历史

- 完整聊天页和悬浮助手共用发送流程。用户消息写入成功后才启动回答，保存失败时保留草稿和附件。编辑重发也遵循同一规则。
- Chat、Agent 和聊天 CLI 共用模型工具参数校验。无参调用传 `{}`，无效参数会向模型返回与该调用 ID 配对的错误。
- 公式历史的 CLI 和 HTTP 入口共用仓储的更新与删除方法。移除了前端未引用的聊天状态 Hook 和下拉菜单组件。

### 2026-12-03 · 项目文档核对

- 项目目录树改用仓库相对路径，更新了快速开始、LLM 配置生效方式、API 示例和前端路由说明。
- CI 使用 `python -m scripts.gen_docs_meta --check` 检查已提交的架构统计是否与代码一致。

### 2026-12-03 · Windows 批处理启停入口

- Windows 用户可双击 `start.bat` 和 `stop.bat` 启停服务，也可从命令提示符和 PowerShell 传入端口与日志目录等参数。
- 移除绑定旧会话和本机路径的聊天排障脚本、单次笔记诊断，以及已由 `scripts.eval_rag_golden` 接替的旧检索评测入口。

### 2026-10-12 · 会话 PDF 附件与单行技能菜单

- 修复 RAG 索引任务认领异常分支遗漏 `_is_locked_error` 导入的问题。
- 技能菜单每项一行展示名称与用途，窄屏省略用途，保留键盘操作。
- 完整聊天页隐藏悬浮助手入口，避免覆盖发送按钮；其他 Hub 保留入口。
- 完整与浮动聊天支持选择、拖拽图片和 PDF；PDF 在发送时上传解析，展示状态与错误，失败保留草稿可重试。每次最多 5 个附件，图片 10 MB、PDF 25 MB / 200 页。
- 创建会话期间点击停止也会取消后续上传与生成；删除会话在写事务内收集附件，避免并发上传遗漏文件清理。
- 新增 v8 会话附件元数据表；PDF 和带页码、坐标的解析缓存存文件系统，删除会话同时清理附件。消息分支、追问、编辑重答保留附件关联，其他会话或空间不可读取。
- PDF 仅参与当前分支上下文：短文完整提供，长文使用附件内关键词排序、相邻片段或分散概览，总正文预算 16000 字符；跳过本轮全库检索，不产生嵌入或全库重建任务，实际引用可打开原文页。扫描件需先 OCR。

### 2026-10-12 · 流式渲染优化与技能标签

- 流式增量按 50ms 合并，不再拆成 8 字符的人工打字队列；结束与工具边界立即显示剩余文本。历史回答复用渲染，流式正文按 Markdown AST 块复用已完成内容，未闭合代码块暂缓高亮，跨块引用保留整篇解析。
- 自动滚动合并到动画帧，只在读者靠近底部时跟随；浮动聊天不再每个增量抢输入焦点。聊天的阻塞模型读取、上下文压缩与工具执行移到工作线程，模型流仅保留一次在途读取并在退出时关闭。
- 技能菜单只显示名称与一句用途；选择后在输入框显示可删除标签，直接输入问题、网页链接或 arXiv ID。用户消息以正文加技能元数据存储，编辑重答、重新生成与两个聊天入口共用结构化请求，原 `/skill` 命令仍兼容。
- 结构化技能选择仍校验当前启用状态、Chat 工具范围和会话专家子集，本轮跳过自动 RAG，不修改会话的知识增强设置；无需新增数据库迁移。

### 2026-10-11 · 显式技能跳过自动文档检索

- `/skill` 在查询改写和检索之前识别，显式技能本轮跳过 RAG 与查询嵌入；完整聊天和浮动聊天直接进入工具处理阶段，会话的知识增强设置仍用于后续普通提问。
- 修复显式技能总结未收到执行结果的问题：将当前问题、对话历史与配对的工具调用/结果传给总结模型，使回答依据真实搜索结果，并保留技能与专家范围检查。

### 2026-10-11 · 聊天斜杠命令提示

- 完整聊天和浮动聊天输入 `/` 后展示可用技能、用途、参数提示及示例；支持按命令名或中文名称筛选、方向键选择、Enter/Tab 填入和 Esc 关闭。选择后只填入 JSON 模板并定位到参数值，填写参数后再发送，中文输入法确认不会误选或发送。
- 新增按空间与会话专家过滤的只读 `/api/chat/commands`，列表与实际聊天执行共用工具范围检查，仅包含已启用且允许手动调用的技能，不展示 Agent 专属能力。加载、无匹配和失败状态有明确提示。
- 输入框增加 `/ 查看命令` 提示；浮动聊天宽高随窄屏视口收缩，避免命令菜单超出屏幕。

### 2026-10-10 · 聊天公式与上下文检索修复

- 聊天接入 remark-math / 本地 KaTeX 字体与样式，支持 `$…$`、`$$…$$`、`\(…\)`、`\[…\]`；长块公式局部滚动，代码示例保持原文，公式和代码中的数组下标不再被替换为引用角标。保留分段有序列表的起始序号。
- 对依赖前文的追问使用最近 4 条消息改写为独立检索问题（排除图片与大段代码，最多等待 4.5 秒）；不可用时携带有界主题和回答要点检索。原问题、实际查询、改写策略和耗时一起保存展示，检索测试接口仍使用原查询。
- 查询嵌入移到工作线程，模型首次加载不再阻塞事件循环；增加冷启动、模型加载/等待、分词与推理、设备和进程计时。移除聊天流式每个文本增量触发的重复会话元数据写入，完成后一次持久化。
- 明确本地 RAG 不替代联网搜索：用户要求联网、来源查证或最新信息时提示模型调用已启用的 web_search；稳定概念问答仍按需调用，专家的工具子集继续生效。

### 2026-10-10 · 聊天宽度自适应与窄屏裁切修复

- 聊天滚动区内部改用块布局，修复长消息撑宽后右侧用户头像和正文被裁切；正文长链接可换行，代码与表格保留局部横向滚动。
- 取消消息与输入区域的 1200px 固定上限，统一使用聊天面板宽度与左右各 3%（至少 12px）的边距；窄屏按钮可换行，图片和输入框不撑开父容器。
- 小于 768px 时主导航自动收为图标栏，不改写用户的宽屏展开偏好。

### 2026-10-10 · 会话专家模板与紧凑聊天布局

- 新增 v7 空间隔离的专家模板库；提供四种只读内置模板、自定义模板创建/更新/删除，以及每会话的完整配置快照。模板变更不影响已有会话，聊天顶部可配置角色、专业领域、语言、风格、指引和工具子集。
- 完整聊天与浮动聊天统一传会话 ID，由后端读取配置并保留 Chat 能力边界；工具子集同时约束模型调用和手动技能。知识来源独立按会话保存，元数据按字段合并，旧快照写回不覆盖新配置。
- 聊天正文与输入改为 14px、代码 13px；消息与输入区域统一加宽至最大 1200px，窄屏顶部控件可换行。

### 2026-10-10 · 会话标题提炼与聊天界面简化

- 新会话首轮回答完成后异步提炼主题标题，不再截取首条问题；会话菜单增加「提炼标题」。自动命名不覆盖手动标题，写回校验标题与分支变化，失败保留原名，不阻塞流式回答。
- 修复带初始消息的新会话创建顺序：先创建会话与消息，再绑定叶子节点，避免外键拒绝；初始多模态内容使用统一编码。
- 左侧 Hub 导航只显示名称；对话检索详情默认隐藏并提供按需查看入口，引用来源和设置页检索指标保留。
- 会话专家采用模板与配置快照，专家身份不改变 Chat 的执行权限，详见本次专家模板更新。

### 2026-10-10 · 普通 Chat 与 Agent 工具范围分离

- 普通 Chat 仅提供统计、搜索与用户明确要求的笔记/任务/项目创建；代码请求默认返回代码和解释。代码执行、文件操作及工作流引导到专家团队，由用户配置并发起任务。
- 显式工具清单及执行前校验阻止模型、自定义提示、旧会话和 `/skill` 越界；技能启停在新请求中即时生效。Chat 不提供审批流程，部署级强制审批覆盖仍会拒绝执行。
- Agent 独立加载全量注册表，展示及执行均受节点白名单限制；保留危险工具 strict 审批。技能管理页仍可测试全部已启用技能。

### 2026-10-10 · PDF 版面分区与图示独立切片

- 新增基于文字、图片和矢量坐标的版面分析：局部重复及标题/页码配对识别页眉页脚，正文按栏位读取，图题、续行与图内标签组成独立区域，页边旁注单独保留。整页扫描图不作为图示边界，证据不足的图题标为待确认。
- 正文仅在章节、栏位、字号与句子连续性均有依据时跨页连接；图示与旁注有独立切片边界，纸库的字符切片与本地的 token 切片都不跨区域混合。公式缺字触发原文回退时，仍保留可靠行坐标与字号。
- 切片 provenance 增加区域类型、图题、区域框、识别异常提示与排除记录；原页字符映射保持逐段精确，重排后的切片页码从 sourceSpans 计算。前端切片详情及 PDF 原文预览显示区域信息，无新增依赖或数据库迁移。
- 抽取升级为 paragraph-source-v3/layout-v1，本地签名升级为 local-layout-v5；旧活动代继续可用，新重建重新解析旧规则文件，相同文本仍可复用嵌入缓存，不同规则断点不得续跑。
- 增加版面回归与只读样本评测 CLI：`scripts.eval_pdf_provenance` 校验文字覆盖/排除及精确定位，`scripts.eval_pdf_layout` 可用既有本地模型比较原生顺序参考与分区结果的封闭样本向量召回，不将其作为生产检索准确率评测。
- 审查修正：PDF 页边排除只依据位置，避免把原生对象顺序中的首尾正文当成页眉；旧切片检索清洗同步调整原文映射；修复 FAISS 临时快照清理及旧 PDF 评测入口。合并重复的批次与取消回归，保留末批不足、旧活动索引、暂存清理和解析进程回收覆盖。

### 2026-10-10 · PDF 正文硬换行修复

- 正文续行不再要求属于同一个 PDF 文本块；根据字号、行距、缩进与栏宽合并独立绘制的视觉行，兼容首行两字缩进、短末行和 OCR 的微小旋转。
- 保留段落、列表、公式与表格分隔以及逐行原页坐标映射；同一视觉标题行中的小节编号与标题一起归入新章节，避免编号落在上一节切片尾部；英文双栏中的已有块内连接不受宽图注影响。版本升级为 paragraph-source-v2，重新索引时不克隆旧版切片，未变文本仍可命中向量缓存；不同规则的暂存断点拒绝混合续跑。

### 2026-10-09 · 本地索引流水线

- PDF 在单个独立进程中抽取、清洗和切片，最多预读两篇文档；协调器在推理线程中批量嵌入已落库切片，同时继续预读后续文件，数据库写入仍顺序执行。
- 保留活动索引隔离、向量缓存、文件复用和崩溃断点；取消或失败会回收解析进程，新代仅在完成后激活。界面显示解析与嵌入并行，以及当前已发现切片数。

### 2026-10-09 · FAISS CPU 替换 SQLite 向量扩展

- 默认检索改为常驻 IndexIDMap2(IndexFlatL2)，按空间、来源、模型和索引代隔离；保留 L2 展示分与真实余弦门槛、FTS 融合、精排及页码/章节溯源。
- v6 新增事务变更日志与快照状态；多 worker 查询前刷新缓存，单写者发布带校验的不可变索引文件，本地新代快照完成后才激活，缺失或损坏可从原始向量恢复。
- 中文 FTS 无命中时，关键词兜底仅读取活动切片的 ID/正文，跳过全库向量 JSON 与溯源解析；模型兼容检查使用向量作用域索引，避免遍历正文大页。
- 移除 vec 双写、旧存储模块和 backfill CLI；默认依赖改为 faiss-cpu 与 NumPy，启动检查执行原生检索，新增 scripts.build_faiss_index。旧比较报告保留，比较脚本退役。
- 增加 FAISS 线程、并发、缓存预算和文件目录配置；空闲检查与快照清理不按 embedding 批次触发。旧 vec0 虚表须在卸载扩展前一次性清理，详见 docs/OPERATIONS.md。
### 2026-10-09 · BGE 本地嵌入适配

- BGE v1/v1.5 本地快照使用 CLS 池化、右侧填充/截断和 512 token 上限；查询采用 BGE 提示，文档不添加提示或 Qwen EOS。保留 Qwen 的原有推理方式。
- BGE 推理配方纳入向量规格，防止复用此前末尾 token 池化生成的向量与缓存；无需新增依赖或数据库迁移。

### 2026-10-09 · RAG 索引 I/O 优化与向量后端对照

- 新增 v5 连续迁移：建立待嵌入行部分索引，不重写切片或 FTS 内容，不修改已执行迁移。sqlite-vec 删除使用含空间的稳定主键。
- 本地 Embedding 将切片与复用缓存合并到批次事务并复用序列化结果；缓存命中只在超过一分钟时更新时间，已有不可变向量不重复覆盖。取消逐批全代进度扫描，使用增量计数并在激活前核验。
- 进度断点按 5 秒节流，源进度仅变化时写入；清理按批耗时让步 50ms–1s，嵌入批次让步 50ms；本地推理默认最多 4 个 CPU 线程，可通过 RAG_CPU_THREADS 配置。
- 取消后停止计算并保留不可见暂存代，下次索引再分批清理；当前 Embedding 批次仍须结束才能停止，旧活动索引持续可检索。
- 新增只读活动向量导出和 scripts/benchmark_rag_vectors.py，在独立目录比较 sqlite-vec 与常驻内存 FAISS CPU 的精确 L2 召回、首次/热查询、连接及构建/持久化成本，并对照 FTS 删除查询计划；不触发生产重建或自动切换后端。

### 2026-10-09 · PDF 段落重建与切片溯源

- PDF 抽取增加保守的行合并，保持原生阅读顺序、公式与表格行；布局层缺字时回退到原生文本。每个切片记录章节路径、PDF 页标签、原页字符范围、页面坐标与正文映射，跨页切片保留多个位置。
- 章节优先来自 PDF 目录；无目录时仅识别有明确格式与布局依据的标题，Markdown 忽略代码围栏中的标题。章节边界限制切片重叠。
- 新增 v4 迁移，为切片保存独立 provenance JSON；索引落库、增量复制、检索及聊天引用均保留元数据，既有切片无需修改即可继续检索。
- 切片预览、检索详情及引用卡片展示章节与原文位置，支持打开本机 PDF 对应页并按原文行高亮；原文接口校验空间、索引代及已记录的文件修改时间。
- 更新切片签名，新元数据在显式重新索引时生成，未自动触发全库重建，未新增必需依赖。16 页样本验证清洗后非空白字符与原生顺序保留、映射准确；不代表 OCR 纠错或检索质量已提升。

### 2026-10-08 · RAG 清洗、精排与相关性门槛

- 新索引先清理已知推广提示、相邻装饰及确认的多页重复页边文字，再切片与嵌入；保留原文件和页码/字符坐标，保护代码、公式与普通正文链接。切片预览展示原文、清洗结果和删除原因。
- 混合召回后增加去重、规则精排与相关性门槛；无匹配关键词的兜底结果不再填满 Top-K。已有向量仍需重建，检索返回正文先清理推广文字并显示重建提示。
- RAG 设置新增部署级质量配置：默认规则精排，也可指定本机已下载的 Cross-Encoder；模型缺失或不兼容时明确回退，无新增必需依赖与自动下载。
- 检索详情显示实际余弦相关度、关键词覆盖、精排分、过滤原因与精排耗时；低相关时可返回少于 Top-K 或空结果。门槛须用实际样本校准，分数不代表正确率。

### 2026-10-08 · 中文 Markdown 强调修复

- Chat Markdown 解析增加 CJK 兼容，修复 `**决策树（decision tree）**是一类…` 等中文紧邻括号/标点时加粗标记被原样显示的问题。
- 回归覆盖截图原文与引用角标、中文标点、行内/围栏代码、转义星号和未完成的流式输出；历史消息无需重写。

### 2026-10-08 · 检索耗时指标

- 检索测试独立展示后端总耗时，并拆分配置检查、查询嵌入、向量召回、关键词召回、回退扫描及正文读取/融合排序耗时；Chat 检索详情同步展示。
- 明确计时范围、首次模型加载与实际向量检索方式；修正 sqlite-vec 距离换算分被误标为余弦相似度的问题，兼容没有阶段计时的历史消息。

### 2026-10-08 · 启动迁移修复

- 恢复 v1 基线迁移原始注释与校验值，解决已有数据库重启时 `migration v1 differs from the applied history` 导致的启动失败；保留严格历史校验，不修改数据库迁移记录。
- 新增原始 v1 校验值回归，防止注释修改再次破坏已应用的迁移历史。

### 2026-10-08 · 切片预览与检索详情

- RAG 设置支持分页浏览已生效文档和正在构建的文档切片，显示页码、字符区间与向量进度；队列面板展示排队数量、执行阶段及跳过文件。
- 设置页新增独立检索测试；Chat 在生成回答前显示本次全部 Top-K 命中、分数、耗时与降级原因，检索快照随消息保存，引用卡片继续仅显示实际引用。
- 手动本地/网页/论文任务优先于尚未执行的自动论文索引；手动论文请求可提升已排队同篇任务的优先级。本地嵌入批次降为 8，降低峰值内存占用。
- 新接口保持空间与索引代隔离，分页预览不读取/传输向量数组，取消和历史暂存代不会出现在构建预览中。

### 2026-09-17 · RAG 2.1 正确性与可恢复性

- 后端回归迁入 pytest：按 Chat、Agent、RAG、论文与基础设施整理为 15 个测试模块，提供 `fast/core` markers 和共享子进程隔离夹具；原有复杂回归实现移出 `scripts/`，BAGEL 真实数据检查移入不自动收集的 `tests/diagnostics/`。
- 新增 GitHub Actions 前后端完整门禁与 JUnit 报告；pytest 增加 `isolated_runtime`、`app_client` 原生 fixture，Chat 工具循环和 LLM 状态不再依赖旧 case 子进程。3 个游离的前端 QA 脚本也已迁入 Vitest，SSE、Markdown 表格与专家团队架构契约会随 `npm run verify` 自动执行。RAG 黄金集 CLI 改用 argparse，非法命令不再误触发评测。
- Chat ReAct 新增请求级工具熔断：阻止相同参数重复调用，限制工具总量与 `web_search` 次数，连续失败后强制无工具收尾；后端跨 SSE 分块过滤文本式工具协议，前端删除原始工具调用调试面板并在渲染、复制、落库前二次清理。
- FastAPI 关闭时显式停止并等待 Cron、研发协调器、RAG dispatcher 与实例心跳，消除后台数据库线程在事件循环关闭后回调产生的 `Event loop is closed`。
- 日志统一收口到项目根 `logs/`：启动器、运行期、归档与 PID 状态分层存放；多 Worker 继续按 PID 安全写入，服务停止后按日期归档，启动时按保留天数和最大文件数双重清理。QA 自动使用临时日志目录，并新增跨 PID 统一查看命令。
- 后端启动器日志增加毫秒级时间戳，前端后台日志关闭 ANSI 颜色控制码，统一查看器按行时间合并多 PID 输出；Chat Token 面板区分下轮上下文估算与本轮多次模型调用累计，展示 API 请求次数，并对供应商重复发送的流式 usage 快照去重。
- 数据库层从 5,168 行单文件拆为连接内核、版本化迁移与 13 个领域仓储模块；`scripts/database.py` 保留兼容门面。新增 `schema_migrations` 账本、迁移校验和、跨进程启动锁、未来版本拒绝、事务回滚和专项 QA。
- 系统级设置、备份、SwanLab 与 Skills 增加管理访问边界：本机免登录，远程必须使用 `ADMIN_TOKEN` / `X-Admin-Token`；Vite 转发保留真实客户端地址，启动时明确报告保护状态。
- 备份导入改为完整暂存、SQLite 预检、原子文件替换和失败自动回滚；导入/导出增加跨 Worker 互斥锁，并用持久导入日志在 Worker 崩溃后的下次启动自动恢复一致性快照。
- 嵌入向量按 provider/model/revision/dims/query instruction 指纹隔离；批处理中禁止 API/本地模型静默互换，配置不兼容时降级 FTS5。
- local 重建采用 generation staging + 原子激活，构建失败、取消或进程崩溃不再先删除可用旧索引。
- local/paper/web 统一进入持久队列；新增数据库全局 writer lease，修复多 Worker 可同时认领不同任务及跨线程 event loop 续租失效。
- 检索改为全语料候选优先：FTS5/sqlite-vec top-N，扩展缺失时 keyset 分页 + 有界 heap；移除 3000 切片截断。
- RAG 三张核心表迁移为 `(space_id,id)` 复合主键；FTS 写删与主表同事务，查询只见活动代。
- sqlite-vec 派生表使用空间+切片的内部复合键，FTS/vec 批量删除同时限定 `space_id`，避免不同空间同 ID 时覆盖或误删。
- 网页索引增加 DNS/重定向逐跳 SSRF 防护；本地模型关闭 `trust_remote_code`、只加载 safetensors，并区分 query instruction 与 document embedding。
- `sqlite-vec==0.1.9` 进入默认后端依赖；启动预检会实际加载扩展并查询版本，避免安装成功但扩展不可加载时延迟到检索阶段才失败，运行时仍保留 FTS5/流式余弦降级。
- 备份导出改用 SQLite Online Backup API 生成 WAL 一致性快照，排除实例心跳、WAL/SHM 与备份输出；导入前的回滚快照采用同一规则，修复 Windows 文件占用导致的导出失败。
- 公式历史更新/删除收回共享异步数据库层，不再通过子进程争用 SQLite 写锁；只读 CLI 子进程跳过后端已完成的重复迁移，修复请求偶发卡满 60 秒并误报 500，独立 CLI 仍自动初始化数据库。
- RAG 2.1 回归覆盖旧库迁移、空间隔离、原子换代、单写者、3000+ 全库召回与 SSRF；现由 `tests/backend/rag/` 统一发现和执行。

### 技术债审计核销记录（T1–T16，2026-09-30 汇总）

本节承接原 `docs/TECH-DEBT.md` 的历史说明。当前技术债文件只保留未完成事项；历史治理提交可参考
`5c03c5a`、`26ecf0e`，RAG 2.1 与本轮审计基线为 `dd6a4dd`。

- **T1–T8**：确认 `mask_key` 重复实现、PDF worker CDN、旧 Agent 端点、暗色开关、前端死代码、
  流式协议伪债、路由懒加载/404 与 `version` 遮蔽均已解决。Chat 路由空间依赖、LLM 客户端去重、
  RAG 全量扫描治理、关键复合索引和 ChatHub 首轮拆分也完成核验。
- **审计纠正**：原 T9“无 `sys.path` 注入”与“`apiFetch` 已统一”的结论不符合当时代码实况，
  分别重新列为 T15 和 T12；原“backup 全租户泄露已修复”只明确了全局能力语义，访问控制问题重新列为 T13。
- **T10 测试门禁**：建立 `pytest -m fast/core` 与完整回归入口，新增 `isolated_runtime`、`app_client`
  和统一子进程 fixture；Chat 工具循环与 LLM 状态原生化，3 个游离前端 QA 迁入 Vitest。
  GitHub Actions 在 Windows 上执行前端 `npm run verify`、后端完整 pytest 并上传 JUnit 报告。
  GitHub required check 属于仓库设置，启用步骤仍记录在 `docs/TECH-DEBT.md`。
- **T11 数据库分层与迁移**：拆分 `db/core.py`、版本化 `db/migrations/` 与领域 `db/repos/`，
  `database.py` 缩为兼容门面；`schema_migrations` 记录版本、名称、校验和、时间与耗时，迁移由跨进程锁串行执行，
  并覆盖幂等、历史篡改、未来版本拒绝和事务回滚。
- **T12 前端传输与巨石拆分**：建立唯一 HTTP transport，统一空间键、管理员令牌、连接状态、错误、超时、
  JSON/FormData/Blob/SSE；删除全局 `fetch` monkey patch，拆分 Chat 和 Settings 入口，ESLint 与
  `check:architecture` 阻止业务代码重新直连 `fetch` 或入口文件重新膨胀。
- **T13 管理访问边界**：通过“本机免登录、远程 `ADMIN_TOKEN`”解决，并由远程拒绝与令牌放行测试覆盖。
- **T14 备份事务化**：通过同盘完整暂存、SQLite 预检、原子替换、跨 Worker 互斥、持久导入日志及
  失败/崩溃自动恢复解决。
- **T15 包导入规范化**：移除业务、测试、评测与回填脚本中的 `sys.path` 注入；后端子进程统一从项目根目录
  使用 `python -m <package.module>`，不再设置 `PYTHONPATH`，公开 CLI 的错误启动方式会给出明确提示。
- **T16 Obsidian 与临时产物治理**：接通 Obsidian 文件详情和 Markdown/元数据预览；明确 `requests`
  是 Formula Hub 的 SimpleTex OCR 运行时依赖；清理 Vite 时间戳与 `dist-verify` 残留并同步相关文档。

---

## [0.5.0] - 2026-08-28 · 实际 Agent 研发工作区

- 新增内置软件研发团队与固定“分析 → 实现 → 测试 → 审查”流程；角色提示词、模型和参数可配置，静态 DAG 与旧 roles 接口保持兼容。
- 新增持久化研发 Runner：以 SQLite 租约和检查点支持多 Worker 唯一领取与重启恢复，默认双预算为 12 轮或 60 分钟。
- Git 项目使用独立 worktree/分支，非 Git 项目使用受控副本；模型只能写安全相对路径并运行 Python/Node 白名单验证命令，完成后必须审阅差异并显式应用。
- 新增研发运行、步骤、产物、差异、继续、取消和应用 API；软件 Hub 与 Agent Runs 展示实时阶段、测试日志和应用状态。
- 专家团队卡片增加中文用途和“去使用”深链；论文/笔记上下文要求选择 1–20 个同空间实体。
- 右下角 AI 助手删除本地关键词执行器，改为与 Chat Hub 共享会话、历史和 LLM 流式生成；未配置模型时提供设置入口。
- 新增离线研发工作区 QA，应用版本统一为 `0.5.0`；SwanLab 实验数据流保持不变。

---

## [0.4.0] - 2026-08-27 · 可配置专家团队与 DAG 编排

- 新增独立“专家团队”一级页面：内置软件规划、论文研读、知识综合三支只读团队，用户可按 space-key 克隆、编辑、删除及 JSON 导入导出。
- 新增静态 DAG 编排器，支持多根节点、并行分支、扇入汇合、1–4 并发上限、团队快照和节点级运行历史；不支持条件边、环和自动返工。
- 节点支持模型、temperature、maxTokens、允许工具及 Text/JSON Schema 输出契约；结构化校验失败只进行一次无工具修复。
- 新增 `agent_teams`、`agent_role_templates`、`agent_run_nodes`，扩展运行快照、输入上下文及节点级审批字段；迁移保持幂等和旧运行可读。
- 软件、论文、知识 Hub 接入专家团队，所有生成结果先预览，再由用户明确应用或保存；SwanLab 与实验接口保持不变。
- 新增 `jsonschema` 与 `@xyflow/react` 依赖、`qa_verify_agent_teams.py` 离线回归；应用版本统一为 `0.4.0`。

---

## [0.3.0] - 2026-08-26 · 正确性修复与文档同步

- 修复 `LLMClient._reachable()` 因定义丢失导致 `/api/llm/status` 与 `is_available()` 抛 `AttributeError`；新增无网络回归 `qa_verify_llm_status.py`。
- 修复旧 `cron_jobs.json` 迁移 SQL 的列数/占位符不一致（11 列误写 12 个值）。
- 修复聊天重新生成/编辑时删除尾部消息后未更新 `current_leaf_id`，导致当前分支读取为空。
- QA 去除对本机真实 LLM 和仓库根 Node 模块解析的偶然依赖；空间迁移、Agent runner、Chat-RAG、Markdown 用例改为确定性执行。
- 文档按代码实况同步为 21 个 Router、113 条 `/api` 路由、26 张业务表；Chat 流协议更正为 SSE。
- Cron 到期领取改为单条原子 SQL（旧 `next_run` 作为乐观锁令牌），首次执行与多 Worker 并发均只领取一次；手动/自动运行共用三类任务分派与历史落库，手动运行不推进计划时间。
- `papers` 从全局 `arxiv_id UNIQUE` 幂等迁移为 `UNIQUE(space_id, arxiv_id)`；事务重建保留原 ID、论文行、笔记外键和索引，新抓取论文使用按空间确定的 UUID。
- 修复 `/api/versions/detail/{id}` 被通配路由遮蔽、公式更新契约不一致与不存在记录虚报成功、RAG 更新虚报成功、数据库/Agent CLI 入口错误。
- 新增 ESLint 8 + React + TypeScript 配置并清零 lint；Windows Unicode QA 显式使用 UTF-8；新增 `qa_verify_correctness.py` 覆盖 32 项关键回归。
- FastAPI、health、前端 package/package-lock 的正式版本统一为 `0.3.0`。

---

## [v0.3] - 2026-08-21 · Agent 工程能力（对齐 DeepSeek Harness 四项差距）

对照 DeepSeek Harness（dsh）差距分析，落地四项工程能力：**工具审批 / 可重放日志 / 上下文管理 / 插件化**。

### 工具审批（P0，安全护栏）
- `backend/server/tool_registry.py`：`ToolSpec` + `@register_tool` 注册表；策略 `safe`（只读直通）/ `sensitive`（写库，manual/strict 等待审批）/ `dangerous`（不可逆，非 strict 一律拒绝 = fail-closed）。
- 审批模式环境变量 `AGENT_APPROVAL_MODE`（auto 默认 / manual / strict），`AGENT_REQUIRE_APPROVAL_TOOLS` 单工具强制覆盖，`AGENT_APPROVAL_TIMEOUT` 超时（默认 300s，超时按拒绝）。
- 生成器双向通信：`run_role` 遇敏感/危险工具 `yield {"type":"__approval_required",...}` 暂停，`gen.send(decision)` 回传决策（拒绝即 fail-closed）。
- 后台 runner 审批等待：`agent_tool_approvals` 表落 pending 行 + 异步轮询（跨 worker 可见），与取消机制同一哲学；SSE 事件 `tool_approval`（pending/approved/denied/timed_out/cancelled）。
- 前端：Agent 协作面板（`agent-workflow.tsx`）审批卡片「允许执行 / 拒绝」；`AgentRunsHub` 详情抽屉新增「工具审批」tab（待审批决策按钮 + 历史记录）；事件流展示审批状态。

### 可重放日志（P1，Model-visible ⟺ logged）
- `agent_replay_messages` 表：每轮「模型实际看到的消息序列」按 `(phase, round)` 落库（含 tool_calls / tool 回灌），`append_agent_replay` / `get_agent_replay`（按 phase, round, id 升序取回）。
- `run_role` 初始消息落 round 0，每工具轮落 round n；runner 消费 `__replay` 内部事件持久化。
- `GET /api/agent/runs/{id}/replay` + 前端「会话回放」tab：按角色/轮次分组渲染 system/user/assistant/tool 消息与工具调用。

### 上下文管理（P1，替代粗暴截断）
- `backend/server/context.py`：`estimate_tokens`（CJK≈1 token）+ `summarize_history`（LLM 摘要）+ `compact_messages(messages, limit, keep_last)`——超预算时把早期历史压缩为单条 system 摘要，切分点选在最近 user 边界，**保证不切断 assistant(tool_calls) 与 tool 结果配对**；找不到干净边界则跳过压缩。
- Chat 与 Agent 管线共用（`chat.py` 抽出，`agent_service` 集成 `AGENT_CONTEXT_TOKEN_LIMIT` / `AGENT_CONTEXT_KEEP_LAST`）；压缩时发 `context_compressed` 事件。
- `AGENT_MAX_TOOL_ROUNDS` 默认 3→8。

### 插件化（P2）
- `backend/server/tools/` 目录 + `pkgutil.iter_modules` 自动发现：新增工具只需写一个 `@register_tool` 模块，**无需改动 Agent 主循环**。
- 5 个内置工具从 `chat_agent_stream.py` 迁移为装饰器注册（fetch_papers/get_stats=safe，create_task/create_project/create_note=sensitive）；技能工具经 `get_tools()` 合并。
- `run_coro_sync` 跨上下文 DB 执行助手（检测 running loop，线程池提交，修复 Agent runner 线程内 `asyncio.run` 崩溃隐患）。

### 验证
- 新增 `scripts/qa_verify_agent_harness.py`（61 项，全部 PASS）：审批策略矩阵、生成器暂停/恢复、重放往返、上下文压缩、插件发现、HTTP 审批全链路（拒绝+批准+写库断言）。
- 前端 `tsc --noEmit` + `vite build` 通过。

---

## [v0.2] - 2026-07-30 · 文档重构 + 多人内网化

### 文档
- **基于代码实况全面重写文档**：原文档多为早期设计推测，与实现严重偏离，本次统一以代码为准。
- 新增 `docs/` 专门文档集：
  - `ARCHITECTURE.md` — 系统定位（本地优先 / 零重依赖 / 不登录多人可用）、进程模型、分层、请求生命周期、关键架构决策。
  - `DATA-MODEL.md` — SQLite 数据模型、space-key 软隔离、20 张表结构、更新语义。
  - `API.md` — 全部 `/api/*` 路由（93 条）、SSE/NDJSON 帧格式、curl 速查（修正旧 README 的错误示例）。
  - `AGENT-LLM.md` — LLM 客户端、Chat ReAct 循环、角色化 Agent 管线、`agent_runner`、Skills 约定、模块导入约定（正规包导入）。
  - `FRONTEND.md` — 前端技术栈、路由、状态管理、设计系统。
  - `OPERATIONS.md` — 启动、配置、多人内网、备份、故障排查、验收脚本。
  - `TECH-DEBT.md` — 已知技术债与重复实现清单。
  - `README.md` — 文档索引。
- 归档过时/冗余文档至 `.archive/docs-legacy-20260730/`（非 git 仓库，先归档而非直接删）：`DESIGN.md`、`FEATURES.md`、`dev-log.md`、`docs/system_design.md`、`docs/design_space_isolation.md`、`docs/prd_space_isolation.md`、`docs/hub-split-plan.md`、`docs/obsidian-integration-design.md`、以及 `docs/*.svg` / `docs/*.mermaid`。
- 重写 `README.md` 与 `AGENTS.md`，与实现对齐（修正 API 示例、更新项目结构树、标注已实现状态、补充 space-key 与后台 Agent 说明）。

### 架构 / 功能（已实现，本次补文档）
- **space-key 软隔离**：内网多人共享部署，按空间密钥（trim+lower，不哈希）隔离数据，20 张表各加 `space_id` + 处理器级 `get_space_id` 依赖。
- **后台非阻塞 Agent 运行**：`/api/agent/runs` 落库即返 run_id，线程 + 自建事件循环跑管线，DB 轮询式 SSE（`/stream`）+ 双重取消（`/cancel`）。
- **前端完成提醒**：切走页面后后台 Agent 完成仍通过 `agentRunStore` + `agent-run-watcher` 弹 toast。

---

## 技术债偿还（2026-07-30）

基于 `docs/TECH-DEBT.md` 已偿还 4 项（含 2 项高风险）：
- **T1 mask_key 统一**：新建 `backend/server/utils.py:mask_key` 为唯一实现，`llm.py` / `settings.py` / `health.py` 统一调用，删除 `llm.py` 与 `settings.py` 中两套不一致实现。
- **T2 PDF worker 本地化**：`frontend/src/components/ui/pdf-viewer.tsx` 改为从 `pdfjs-dist/build/pdf.worker.min.mjs?url` 经 Vite 本地打包（并显式把 `pdfjs-dist@5.4.296` 加入 `package.json` 依赖），去掉对 `cdnjs.cloudflare.com` 的运行时依赖；`npm run build` 通过，worker 已打入 `dist/assets`。
- **T3 旧 Agent 端点标注 deprecated**：`routers/agent.py` 的 `/api/agent/run`、`/api/agent/collaborate` 加 DEPRECATED 注释并在响应头返回 `Deprecation: true`（端点已于 2026-07-31 确认无调用方后整体删除）；新前端走 `/api/agent/runs` 后台体系。
- **T5 死代码归档**：`scripts/db_api.py`、`scripts/workflow_engine.py`、`frontend/src/components/ui/tag-system.tsx`、`frontend/src/utils/performance.ts` 移入 `.archive/dead-code-20260730/`（保留原目录结构，归档前 grep 确认零外部引用）。

## 技术债偿还（2026-07-31）

延续上节，再偿还 3 项，并将 T3 旧端点彻底移除：
- **T3 旧 Agent 端点彻底删除**：用户确认无调用方后，`routers/agent.py` 的 `/api/agent/run`、`/api/agent/collaborate` 两个遗留一次性 SSE 端点整体删除（含仅服务它们的 `import agent_service`、`LLMUnavailableError`）；前端唯一活调用方 `services/aiAgent.ts` 第 368 行的 `/api/agent/run` 回退分支改为优雅降级（「复杂任务请到 Agent 面板处理」）。
- **T6 前端流式协议核查 → 伪债关闭**：全仓流式解析点仅 2 处且分属不同功能（Chat=NDJSON `chatApi.ts`、Agent=SSE `agent-workflow.tsx`），无重复实现；`aiAgent.ts` 仅做本地工具分发，从不实现第二套聊天流。关闭。
- **T9 导入陷阱彻底解决**：`agent_service` 从 `backend/scripts/` 移入后端正规包（当前正式路径为 `backend/server/agents/service.py`），删除 `backend/scripts/` 目录；`backend/server/__init__.py` 去除全部 `sys.path` 注入；后端改用正规包导入，QA 脚本同步。两套隔离 QA 全绿（space 26/26、agent-runner 19/0），DB 路径隔离仍有效。

> 当时待办为 T10“初始化 git + 固化 QA 脚本为回归”；该项已在 2026-09-30 的汇总审计中核销。

---

## [v0.1] - 2026-07-28 · 独立 FastAPI 后端 + LLM 可配置化

### 架构
- **OpenClaw 全量移除**：代码 / 配置 / 文档中不再依赖 OpenClaw；LLM 改为任意 OpenAI 兼容端点（设置页或 `backend/.env` 配置）。
- **后端独立化**：从「Vite 插件式后端」迁移为独立 FastAPI 服务（`uvicorn backend.server.main:app`，端口 8000，多 worker）。
- **零 SDK LLM 客户端**：`backend/server/llm.py` 用标准库 `urllib` 实现 OpenAI 兼容客户端，不引入 `openai` SDK。
- **前端巨石拆分**：5 个 Hub（paper/chat/knowledge/software/task）按 barrel 模式零破坏性拆分。
- **前端设计语言**：确立苹果 HIG 风（Manrope + Space Grotesk 字体、`.glass` 毛玻璃、近黑字 + 单一蓝强调色、径向晕染纵深）。
- **数据库异步化 + WAL**：`aiosqlite` + `journal_mode=WAL; busy_timeout=5000`，每请求独立连接，支持多 worker 并发。

---

## 更早（参考，约 2026-03）

- 项目立项与早期设计文档（`DESIGN.md` / `FEATURES.md`），已在本次重构中归档至 `.archive/`。
- 初始 Hub 骨架（Dashboard / Paper / Software 等）搭建。

---

> 记法说明：本项目无正式 release 流程，版本号用于标记文档与架构的关键转折点。
