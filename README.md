# AI-Research-OS

> 面向研究生与科研工作者的**一站式 AI 研究与开发工作台** —— 模块化、可视化、AI 驱动。

当前版本：**0.5.0**

软件研发团队在 Git worktree 或受控目录副本中修改代码、运行测试并审查，用户确认差异后才应用到原项目。聊天支持会话专家、技能、图片与 PDF 附件。完整聊天页与其他页面的悬浮助手共享会话。

AI-Research-OS 把论文管理、任务追踪、知识沉淀、实验管理与 AI 辅助软件开发整合到一个工作台中。你可以抓取并总结 arXiv 论文、管理研究任务、记录 Markdown 笔记、查询本地文档，或让专家团队把想法拆解成开发计划。Cron 支持定时执行命令、Agent 任务和 arXiv 抓取。

**三条设计硬约束**

- **本地优先**：任务、项目、论文记录和笔记保存在本机 SQLite 与文件系统中。
- **LLM 客户端**：使用 Python 标准库 `urllib` 调用兼容端点。PDF 解析和向量检索另有运行依赖。
- **不登录多人可用**：靠 space-key 软隔离，内网共享同一部署。

---

## ✨ 核心特性

### 业务域（侧边栏一级导航）

| 页面 | 功能 | 亮点 |
|------|------|------|
| **仪表盘** | 全局概览、待办聚合 | 实时数据卡片、最近动态、跨 Hub 任务聚合 |
| **AI 助手** | 智能对话（Chat Hub） | 流式问答、工具调用、RAG 引用、会话分支，以及从聊天新建、关联和派发任务 |
| **论文中心** | 论文抓取 / 管理 / 总结 | arXiv 自动抓取、AI 中文总结、PDF 在线预览、标签系统、**BibTeX 引用生成**、引用工具（Citation Hub） |
| **知识库** | 研究笔记管理 | Markdown 编辑器、版本历史对比恢复、**公式 OCR 工具**、Obsidian 联动 |
| **专家团队** | 多角色 Agent 编排 | 可视化静态 DAG、固定研发流程、角色模板、导入导出、明确“去使用”入口 |
| **研发实验** | 软件研发与实验视图 | **隔离代码工作区**、自动实现/测试/审查、差异显式应用；SwanLab 同步的已知限制见下方配置说明 |
| **运行历史** | 后台 Agent 运行 | 侧边栏跨任务总览、运行进度、工具审批、消息回放 |
| **设置** | 全局配置与数据管理 | LLM 连接、集成服务、**RAG 索引源管理**、数据备份迁移、Skill 管理 |

已有 Codex 或 WorkBuddy 技能时，可在「设置 → 扩展能力 → 技能管理」按来源启用，然后在聊天框输入 `/` 选择。工作台从后端运行用户的安装目录读取技能指引及参考文本。[支持的目录与调用方式](./docs/AGENT-LLM.md#51-安装与移植)

### 工具（Cmd+K 命令面板，不占一级导航）

| 工具 | 说明 |
|------|------|
| 公式识别 | 图片公式 → LaTeX，历史收藏 |
| 引用生成 | 引用检索 → BibTeX / 标准格式 |
| 任务清单 | 独立待办视图（数据与仪表盘/论文联动） |
| 定时任务 | Cron 调度：定时跑命令 / Agent / arXiv 抓取 |

### 全局能力

- ⌨️ **命令面板**：`Ctrl / Cmd + K` 唤起，无输入时浏览分组命令，有输入时跨 Hub 实时搜索（论文 / 任务 / 项目 / 笔记 / 实验）
- 💬 **悬浮 ChatPanel**：在完整聊天页以外的页面继续同一会话
- 🗂️ **版本历史**：笔记和任务更新时保存版本，可对比并恢复记录。
- 🤖 **Agent 运行与调试**：**工具审批**（safe / sensitive / dangerous 三级策略 + 前端审批卡片）、**可重放日志**（每轮模型实际看到的消息序列落库，可回放）、**上下文管理**（超预算自动 LLM 摘要压缩，不切断 tool 配对）、**插件化工具**（`backend/server/tools/` 新增工具零改动主循环）
- 📚 **RAG 文档检索**：为 PDF、Markdown 和文本建立本地索引，可配置 API 或本地嵌入模型，支持关键词检索。在 Chat 开启「知识增强」后，可查看引用片段与原文位置
- ⏰ **Cron 定时调度**：`command` / `agent_run` / `arxiv_fetch` 三种任务，自研零依赖解析器；到期领取与推进 `next_run` 由单条原子 SQL 完成，多 worker 不重复执行
- 🔐 **space-key 软隔离**：内网多人共享同一服务时，按空间密钥隔离数据，无需登录（见下方「多人 / 内网使用」）

---

## 🏗️ 系统架构

```
┌──────────────────────────────────────────────────────────┐
│               前端层 (React 18 + TypeScript + Vite)         │
│   仪表盘 · AI 助手 · 论文中心 · 专家团队 · 知识库             │
│   研发实验 · 运行历史 · 设置                                   │
│   Cmd+K 工具命令：公式 / 引用 / 任务 / Cron                    │
│   开发态: vite dev(:5173) 通过 proxy 把 /api 转发到后端      │
│   生产态: npm run build → dist/ 由后端直接静态托管           │
└───────────────────────────┬──────────────────────────────┘
                             │  HTTP /api/*  (vite proxy → 后端 :8000)
                             │  + 每个请求注入 X-Space-Key 头（空间隔离）
                             ▼
┌──────────────────────────────────────────────────────────┐
│         后端 API 层 (独立 FastAPI + uvicorn :8000)         │
│  · 路由：tasks / papers / projects / notes / chat / agent │
│    / rag / cron / experiments / formula / citation / ...  │
│  · LLM 客户端：urllib 实现的 OpenAI 兼容客户端（零新依赖） │
│  · Agent 工程：tool_registry(审批) / context(压缩) /       │
│    agents/runner(后台) / tools/(插件化) / cron_scheduler   │
│  · space-key 软隔离：处理器级 get_space_id 依赖过滤数据    │
└───────────────────────────┬──────────────────────────────┘
                             │  Python (stdlib + 少量依赖)
                             ▼
┌──────────────────────────────────────────────────────────┐
│        领域与应用服务层 (backend/server + scripts)          │
│  agents/ · development/ · rag/ · services/                 │
│  scripts/database.py · db/repos · fetch_arxiv.py           │
│  swanlab_*.py · formula_service.py · citation_service.py   │
│  obsidian_service.py（Obsidian Vault 扫描与读取）          │
└──────────┬───────────────────────────────┬───────────────┘
           │ SQLite (WAL)                   │ 可选外部 LLM / 服务
           ▼                                ▼
   data/ai_research_os.db          OpenAI 兼容 LLM（SiliconFlow /
                                   智谱 / Ollama … 由 LLM_BASE_URL 配置）
                                   SwanLab (实验数据) · 博查/维基 (web_search)
```

本地记录、搜索与实验数据管理可在未配置 LLM 时使用。抓取 arXiv 论文需要网络；论文 AI 总结、Chat 和 Agent 生成需要可用的模型端点。RAG 可单独完成索引和检索，启用带回答的知识增强时才需要生成模型。SwanLab 同步和 SimpleTex 公式 OCR 需要各自的凭据。

架构和模块分工见[系统架构](./docs/ARCHITECTURE.md)，其他专题见[文档索引](./docs/README.md)。

---

## 🧰 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | React 18、TypeScript、Vite 5、TailwindCSS + shadcn/ui（源码内置）、Zustand、React Router v6 |
| API 层 | **独立 FastAPI + uvicorn 后端（端口 8000）**；Windows 后台单 worker，交互启动及其它平台可多 worker；开发态前端经 `vite proxy` 转发 `/api` |
| 后端脚本 | Python 3.10+（依赖见 `backend/requirements.txt`） |
| LLM | 任意 OpenAI 兼容端点（`urllib` 客户端）；RAG 嵌入可单独配置 |
| 存储 | SQLite（`data/ai_research_os.db`，WAL 模式）+ 文件系统，按 space-key 软隔离 |

---

## 📋 环境要求

| 依赖 | 版本 | 说明 |
|------|------|------|
| **Node.js** | 推荐 Node 22（与 CI 一致） | 前端运行时与 Vite |
| **Python** | ≥ 3.10，CI 使用 3.12 | 后端服务与脚本（启动脚本会自动创建 `.venv` 虚拟环境，不污染全局） |
| **npm** | 随 Node 自带 | 安装前端依赖 |
| 兼容 LLM 端点 | — | **仅 AI 功能需要**；默认留空，需在「设置 → LLM API 配置」中填写（硅基流动 / 智谱 / Ollama 等任意 OpenAI 兼容服务） |
| SwanLab 账号 | — | **SwanLab 实验同步需要** |
| 博查 Bocha Key | — | 选用博查搜索时需要；也支持 DuckDuckGo 和 Wikipedia |

> Windows 可双击项目根目录的 `start.bat`，也可在命令提示符或 PowerShell 中运行。macOS / Linux 使用 `start.sh`。
> Python 后端依赖见 `backend/requirements.txt`：`fastapi`、`uvicorn[standard]`、`pydantic`、`pydantic-settings`、`python-dotenv`、`requests`、`python-multipart`、`aiosqlite`、`jsonschema`、`PyMuPDF`、`faiss-cpu`、`numpy`。FAISS CPU 是默认向量检索引擎，启动脚本会执行原生索引增添与查询检查；SQLite 保留切片、向量真源及 FTS5，异常时支持有界内存的流式余弦降级。旧版升级步骤见 [运维文档](docs/OPERATIONS.md#faiss-迁移)。

---

## 🚀 安装步骤

### 1. 获取代码

```bash
git clone https://github.com/loknini/ai-research-os.git
cd ai-research-os
```

### 2. 一键安装并启动（推荐，Windows）

```powershell
.\start.bat
```

该脚本会自动完成：检查 Python → 创建项目内 `.venv` 虚拟环境 → 按 `backend/requirements.txt` 内容指纹同步后端依赖到 `.venv` → 安装前端依赖 → 创建数据目录 → 启动 FastAPI 后端（Windows 后台固定单 worker，规避 IDE 控制信号与 SQLite 写锁竞争）→ 启动前端开发服务器。requirements 变化或已安装包缺失时会自动补装，**无需手动装依赖**。

macOS / Linux：

```bash
chmod +x start.sh
./start.sh
```

### 3. 手动安装（可选，想完全自己控制时）

从仓库根目录运行，前端依赖按锁文件安装。下列第一组命令创建项目内 Python 虚拟环境。

```bash
npm --prefix frontend ci
python -m venv .venv
```

Windows PowerShell：

```powershell
.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
```

macOS / Linux：

```bash
.venv/bin/python -m pip install -r backend/requirements.txt
```

### 4. （可选）配置 LLM 以启用 AI 功能

初次配置且仓库根目录尚无 `.env` 时，可复制示例并填写所需字段。

```bash
cp -n backend/.env.example .env
# 编辑 .env，设置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL
```

- 默认 LLM 配置为空；推荐启动后在**前端「设置 → LLM API 配置」**中填写。设置页支持测试连接和读取模型列表。保存时写入 SQLite 全局配置及根目录 `.env`，当前 worker 立即生效，其他 worker 最多约 5 秒后刷新。
- 初次配置可直接编辑根目录 `.env`。设置页已保存的数据库值优先于环境配置；手工修改 `.env` 后需重启对应进程。

首次启动时自动创建数据目录并执行 SQLite 迁移。默认数据库为 `data/ai_research_os.db`。

---

## ▶️ 运行项目

### 方式一：一键启动脚本

**Windows**（以下带注释的命令可在 PowerShell 中运行）

```powershell
.\start.bat                        # 后端 + 前端，默认后台运行且不弹新终端
.\start.bat -SkipFrontend          # 仅启动后端
.\start.bat -SkipBackend           # 仅启动前端（核心功能需另行提供 /api）
.\start.bat -ApiPort 9000          # 自定义后端端口
.\start.bat -ApiWorkers 4          # 交互模式可指定；Windows 后台模式为稳定性固定单 worker
.\start.bat -DataDir "..\airos-data" # 数据目录示例，相对仓库根目录
.\start.bat -ReuseBackend          # 端口已有健康后端实例时复用，不重启
.\start.bat -ShowTerminals         # 调试时为前后端分别打开可见终端
.\stop.bat                         # 停止本项目的后台服务
.\stop.bat -ApiPort 9000           # 使用自定义端口时与启动命令保持一致
```

**macOS / Linux（bash）**

```bash
./start.sh                          # 启动后端 + 前端
./start.sh -s                       # 仅启动后端（--skip-frontend）
./start.sh -b                       # 仅启动前端（--skip-backend）
./start.sh -p 9000                  # 自定义后端端口
./start.sh -w 4                     # 指定 worker 数
./start.sh -d ~/Sync/airos-data     # 数据目录指向同步盘
```

> 也可把数据目录路径写进项目根 `.airos-data-dir` 文件（首行即路径），之后直接启动即可，无需每次传参。

### 方式二：手动启动（跨平台）

下列命令从仓库根目录运行。文中的 `python` 指已安装项目依赖的解释器，Windows 可使用 `.venv\Scripts\python.exe`，macOS / Linux 可使用 `.venv/bin/python`。

```bash
# 终端 1：启动 FastAPI 后端（多 worker，生产推荐不加 --reload）
# 两个终端均从仓库根目录开始，后端使用已安装依赖的 Python 环境
python -m uvicorn backend.server.main:app --host 0.0.0.0 --port 8000 --workers 4
# 开发时如需自动重载，将 --workers 4 替换为 --reload。
# 后端健康检查：http://localhost:8000/api/healthz

# 终端 2：启动前端（开发态，/api 经 vite proxy 转发到 :8000）
cd frontend
npm run dev
# 默认访问 http://localhost:5173
```

### 方式三：生产部署（后端同时托管前端静态资源）

```bash
# 1. 构建前端（类型检查 + 产物输出到 frontend/dist/）
cd frontend && npm run build

# 2. 仅启动后端（main.py 检测到 dist/ 存在后自动静态托管整个 SPA）
cd ..
python -m uvicorn backend.server.main:app --host 0.0.0.0 --port 8000 --workers 4
# 此时访问 http://localhost:8000 即完整应用；/api/* 与前端同源，无需 CORS
```

---

## 🔐 多人 / 内网使用（space-key 软隔离）

项目定位为**不登录的内网小服务**：同一份部署在局域网内被多人访问，靠 **space-key** 做数据软隔离，而非账号体系。

- **空间选择**：首次进入会提示填写一个稳定的空间密钥（或携带 `?space=<key>` 共享链接）。密钥会被 `trim + lower` 后直接作为 `space_id`（不哈希、允许中文/符号、最小长度 4）。
- **数据隔离**：空间业务数据按 `space_id` 过滤，历史数据位于 `__default__`。备份和 LLM、SwanLab、Skills 等系统配置跨空间共享，远程管理需要 `X-Admin-Token`。
- **跨设备互通**：同一 space-key 在不同设备 / 浏览器即同一份数据，便于团队共享某个研究空间。
- **共享链接**：在界面里复制「分享空间」链接（`?space=<key>`），对方打开即进入同一空间。

> 边界说明：本期未实现空间重命名/删除、按空间备份、空间级 LLM 配置（P2）。同一时刻仍遵循 SQLite「单写源」纪律（见下节备份与同步）。

---

## 📦 数据备份与多设备同步

默认数据库位于 `data/ai_research_os.db`。外部 Obsidian Vault 与绑定的开发项目仍存放在原始目录，其备份需要单独管理。

### 1. 更换数据目录

启动时传入 `-DataDir`（Windows）或 `--data-dir`（macOS / Linux）。也可在仓库根目录的 `.airos-data-dir` 首行写入本机的数据目录，或在环境中设置 `DATA_DIR`。多设备共享通常只需运行一个后端，再从其他设备访问同一实例。

### 2. 应用内导出 / 导入备份包（迁移到新设备最稳妥）

打开 **「设置 → 数据备份与迁移」** 卡片：

- **导出备份**：把 `DATA_DIR` 整个打成 zip 下载（SQLite 使用 Online Backup API 生成 WAL 一致性快照；自动剔除缓存、实例心跳及 DB sidecar，并附 `manifest.json` 清单）。
- **导入备份**：选择旧机器导出的 zip，后端会先完整校验和同盘暂存，再把当前数据快照到
  `<DATA_DIR 同级>/.backup-时间戳`；正式应用采用原子文件替换，任一步失败都会自动回滚；Worker 中断时下次启动自动恢复。
- **管理保护**：本机操作免令牌；从其它设备导入/导出时需配置 `ADMIN_TOKEN`，并在设置页解锁或发送 `X-Admin-Token`。

对应接口（供脚本 / 自动化调用）：

```bash
# 导出（返回 zip 字节流，浏览器会触发下载）
curl -X POST http://localhost:8000/api/backup/export -o airos-backup.zip

# 导入（字段名 file，仅接受 .zip，上限 500MB）
curl -X POST http://localhost:8000/api/backup/import -F "file=@airos-backup.zip"
```

### 3. 在两台设备间轮流使用同一份数据

如果使用 Syncthing 等文件同步工具，切换设备前先停止当前实例，等待数据库及相关文件同步完成，再在另一台设备启动。运行中的 SQLite WAL 数据库应使用上面的应用内备份导出。迁移步骤见[运维文档](./docs/OPERATIONS.md)。

---

## 📖 使用示例

### A. 界面操作

**论文工作流**
1. **抓取论文**：进入 *论文中心* → 点击「抓取论文」→ 设置关键词和数量 → 预览结果 → 勾选要导入的论文。
2. **AI 总结**：在论文列表点击「总结」，根据题名、摘要等元数据生成中文总结；实验设置和数值仍需核对论文原文。
3. **导出引用**：点击论文卡片的「引用」按钮，生成 BibTeX 并保存回这篇论文。

**Agent 开发工作流**
4. **专家团队规划**：进入 *研发实验* → 新建项目并描述想法 → 选择兼容 `software_idea` 的团队协作输出项目草案；预览确认后再应用到项目（可后台运行，完成时 toast 提醒）。
5. **跟踪后台工作**：点击侧边栏底部的「Agent 状态总览」，可按任务和项目辨认当前空间的后台运行，查看正在工作的专家和研发阶段。选择待审批的运行可直接进入「工具审批」，查看调用参数后批准或拒绝。
6. **查看回放**：在侧边栏 *运行历史* 打开某次运行 → 「工具审批」tab 看审批决策，「会话回放」tab 看每轮模型实际看到的消息序列。

**RAG 文档问答**
7. **建立索引**：在设置的 RAG 面板录入后端可读取的 PDF、Markdown 或文本路径，触发索引并查看后台任务进度。
8. **接地问答**：进入 *AI 助手* → 开启「知识增强」，选择资料来源并提问。回答下方可展开引用片段，支持定位的 PDF 可打开相应原页。

**自动化**
9. **定时任务**：打开 *定时任务*（Cmd+K 搜「cron」）→ 新建任务，类型可选 `command`（在后端主机运行命令）/ `agent_run`（跑多 Agent 管线）/ `arxiv_fetch`（定时抓论文入库）→ 设 Cron 表达式（如 `0 9 * * 1` 每周一 9 点）→ 查看执行历史。

**通用**
10. **全局搜索**：按 `Ctrl / Cmd + K`，输入关键词跨所有 Hub 检索，或直接 ↑↓ + Enter 直达命令。
11. **会话式助手**：右下角 ChatPanel 或 *AI 助手*，可让 AI「帮我抓取关于 diffusion 的最新论文」「创建一个任务：复现 XXX」。

### B. 通过 API（curl）

以下示例在 Bash 中运行，后端默认监听本机 8000 端口。健康检查为系统级接口；论文、Chat、Agent 和 RAG 等数据接口要求 `X-Space-Key`，使用界面中相同的空间键即可查看同一份数据。

```bash
api=http://localhost:8000/api
space=research-demo
curl "$api/healthz"
curl -H "X-Space-Key: $space" "$api/papers?limit=10"

# 为仓库自带的 Markdown 文档建立索引。相对路径基于后端工作目录。
curl -X POST "$api/rag/index" -H "X-Space-Key: $space" \
  -H 'Content-Type: application/json' -d '{"paths":["docs"],"fileTypes":["md"],"recursive":true}'

# 索引完成后检索原文片段
curl -X POST "$api/rag/retrieve" -H "X-Space-Key: $space" \
  -H 'Content-Type: application/json' -d '{"question":"如何停止后台服务？","topK":5}'

# 已配置生成模型时，在聊天中使用检索材料
curl -N -X POST "$api/chat/completions" -H "X-Space-Key: $space" \
  -H 'Content-Type: application/json' -d '{"message":"如何停止后台服务？","rag_enabled":true}'
```

更多任务、论文、Agent 运行、工具审批与备份请求见 [API 文档](./docs/API.md)。运行时接口及请求字段也可在本机 `http://localhost:8000/docs` 查看。

### C. 直接调用 Python 脚本

```bash
# 抓取最近 1 天的 cs.CV 论文（最多 10 篇，不下载 PDF）
python -m scripts.fetch_arxiv fetch --max 10 --days 1

# 带关键词抓取并自动下载 PDF
python -m scripts.fetch_arxiv fetch --keywords "vision transformer" --max 20 --download

# 列出已存论文（前 50 篇）
python -m scripts.fetch_arxiv list --limit 50

# AI 总结单篇论文，将 PAPER_ID 替换为记录 ID
python -m scripts.summarize_paper PAPER_ID
```

> 以上 CLI 默认操作历史空间 `__default__`；`PAPER_ID` 取自论文记录的 `id`。需要使用其他空间时，请通过界面或带空间头的 API 操作。

---

## 📁 项目结构

```
ai-research-os/
├── frontend/                  # React + TypeScript 前端
│   ├── src/
│   │   ├── hubs/              # 各功能模块页面（Hub），hook/组件按 Hub 内聚
│   │   ├── components/        # 通用 / 布局 / UI 组件
│   │   ├── stores/            # Zustand 状态管理
│   │   ├── services/          # 前端 API 客户端（单点注入 X-Space-Key）
│   │   ├── config/            # 导航 manifest（navGroups / toolCommands，单一数据源）
│   │   ├── hooks/             # 少量跨 Hub 公共 hooks（大多内聚在各 Hub 内）
│   │   ├── types/             # 类型定义
│   │   └── utils/             # 工具函数
│   ├── vite.config.ts         # 含 /api proxy（开发态转发到后端 :8000）
│   └── package.json
├── backend/                   # 独立 FastAPI 后端
│   ├── server/
│   │   ├── main.py            # FastAPI app 入口（CORS / 路由装配 / 静态托管）
│   │   ├── core/              # 配置、日志、异常、安全、健康检查与生命周期
│   │   ├── agents/            # Agent 服务、团队定义与后台 DAG 运行器
│   │   ├── development/       # 研发工作区与后台运行器
│   │   ├── rag/               # RAG 切片、嵌入、索引、检索与后台任务
│   │   ├── services/          # 聊天、附件、备份与设置应用服务
│   │   ├── llm.py            # urllib 实现的 OpenAI 兼容 LLM 客户端（含 embeddings，零新依赖）
│   │   ├── db.py             # 进程内引导 database.py + init_db()
│   │   ├── deps.py           # get_space_id 空间隔离依赖
│   │   ├── context.py        # 上下文管理（token 估算 / LLM 摘要 / compact_messages）
│   │   ├── tool_registry.py  # 工具注册表 + 审批策略内核（safe / sensitive / dangerous）
│   │   ├── tools/            # 插件化内置工具（@register_tool，自动发现；含受限代码执行工具 code_exec）
│   │   ├── cron_scheduler.py # 自研零依赖 Cron 调度器（原子领取 + 统一执行/历史入口）
│   │   └── routers/          # 各 Hub 路由（tasks/papers/.../agent/chat/rag/cron）
│   ├── resources/agents/      # Agent 角色、角色模板与内置团队 JSON
│   ├── skills/               # Agent Skills 标准技能包，可附工作台工具绑定
│   ├── requirements.txt       # 后端 Python 依赖（不含 openai）
│   └── .env.example          # LLM / DB / CORS / Agent / web_search 配置示例
├── scripts/                   # Python 后端业务与运维脚本
│   ├── database.py            # SQLite 兼容门面（保留既有导入路径）
│   ├── db/                    # 连接内核、显式迁移、领域 repositories
│   ├── fetch_arxiv.py         # arXiv 抓取
│   ├── summarize_paper.py     # AI 论文总结
│   ├── chat_agent_stream.py   # 聊天 / 工具调用
│   ├── swanlab_*.py           # SwanLab 集成
│   ├── formula_service.py     # 公式 OCR
│   ├── citation_service.py    # 引用检索
│   └── obsidian_service.py    # Obsidian 集成
├── tests/                     # pytest 后端回归（按 chat/agents/rag/papers/infrastructure 分域）
│   ├── conftest.py            # 临时 DATA_DIR/LOG_DIR、子进程隔离与假绿检测
│   └── backend/               # 按领域组织的测试与隔离回归实现
├── data/                      # 数据目录（SQLite / PDF / 导出，已 gitignore）
├── docs/                      # 架构与设计文档（见 docs/README.md 索引）
├── AGENTS.md                  # 项目与开发规范（给 AI 协作者）
├── CHANGELOG.md               # 版本与里程碑变更记录
├── start.bat / stop.bat        # Windows 启停脚本
├── start.sh                   # macOS / Linux 启动脚本
└── .airos-data-dir            # （可选）数据目录指针，首行即路径
```

---

## ⚙️ 配置说明

后端通过环境变量或项目根 `.env` 配置（`backend/.env.example` 提供完整样例）：

### LLM 与服务

| 变量 | 默认 | 说明 |
|------|------|------|
| `LLM_BASE_URL` | `（空）` | OpenAI 兼容 LLM 基址，需在设置页 / `.env` 填写（按供应商要求填写完整基址） |
| `LLM_HTTP_PATH` | `/chat/completions` | 聊天补全路径；最终 endpoint = `{BASE_URL}{LLM_HTTP_PATH}` |
| `LLM_API_KEY` | `（空）` | Bearer Token |
| `LLM_MODEL` | `（空）` | 模型名，可在设置页从接口读取可用模型 |
| `LLM_TEMPERATURE` | `0.7` | 采样温度 |
| `LLM_MAX_TOKENS` | `4000` | 最大生成 token |
| `LLM_TIMEOUT` | `120` | 请求超时（秒） |
| `DB_PATH` | `<DATA_DIR>/ai_research_os.db` | SQLite 路径 |
| `DATA_DIR` | `<项目根>/data` | 数据目录。相对路径以项目根为起点 |
| Uvicorn `--host` / `--port` | 手动运行默认 `127.0.0.1` / `8000` | 实际监听地址与端口由启动命令指定 |
| `ADMIN_TOKEN` | `（空）` | 远程系统管理令牌；为空时只允许本机管理设置、备份、SwanLab 与 Skills |
| `CORS_ORIGINS` | `*` | 允许的前端来源（逗号分隔，生产建议收敛） |
| `LOG_DIR` | `<项目根>/logs` | 长期日志目录 |
| `LOG_LEVEL` | `INFO` | 应用日志最低级别 |
| `LOG_RETENTION_DAYS` | `30` | 运行日志与归档的保留天数 |
| `LOG_MAX_FILES` | `500` | 日志文件总数上限；活跃 Worker 文件不会被删除 |

### Agent 工程（v0.3）

| 变量 | 默认 | 说明 |
|------|------|------|
| `AGENT_APPROVAL_MODE` | `auto` | `auto`（敏感工具直接执行，危险工具拒绝）/ `manual`（敏感工具等审批）/ `strict`（敏感与危险均等审批） |
| `AGENT_REQUIRE_APPROVAL_TOOLS` | `（空）` | 逗号分隔的工具名，强制这些工具即使 auto 也要审批（如 `create_note,create_task`） |
| `AGENT_APPROVAL_TIMEOUT` | `300` | 审批等待超时（秒），超时按拒绝处理 |
| `AGENT_CONTEXT_TOKEN_LIMIT` | `24000` | 上下文预算，超限后把早期历史 LLM 压缩为摘要 |
| `AGENT_CONTEXT_KEEP_LAST` | `6` | 压缩时保留最近的消息条数 |
| `AGENT_MAX_TOOL_ROUNDS` | `8` | 单角色最大工具轮数（硬上限） |

### 集成与调度

| 变量 | 默认 | 说明 |
|------|------|------|
| `WEB_SEARCH_PROVIDER` | `duckduckgo` | Agent 联网搜索首选源：`duckduckgo`（零密钥）/ `bocha`（博查，国内直连）/ `wikipedia`（百科兜底） |
| `BOCHA_API_KEY` | `（空）` | 选用博查作为搜索源时使用的 API Key |
| `CRON_SCAN_INTERVAL` | `60` | Cron 调度器扫描间隔（秒） |
| `CRON_SUBPROCESS_TIMEOUT` | `120` | command 型 Cron 任务子进程超时（秒） |

- **LLM 可配置化**：不依赖 `openai` SDK，改用 `backend/server/llm.py` 中基于 `urllib` 的客户端，可对接任意 OpenAI 兼容端点；RAG 可单独配置 API 或本地嵌入模型。连接状态见 `/api/llm/status`。
- **数据库路径**：默认 `data/ai_research_os.db`，可通过 `DB_PATH` / `DATA_DIR` 覆盖；数据库以 WAL 模式打开，支持多 worker 并发。
- **前端端口**：`frontend/vite.config.ts` 中 `server.port`（默认 5173），其 `server.proxy['/api']` 转发到 `VITE_API_TARGET`（默认 `http://localhost:8000`；`start.bat` 会根据 `-ApiPort` 自动设置）。
- **SwanLab**：设置页保存 API Key 时会创建 `<DATA_DIR>/.swanlab/config.json`。拉取实验后，缓存保存在同目录的 `cache.json`。远程同步需要可选的 `swanlab` SDK。
- **Cron 定时任务**：通过 `/api/cron/jobs` 管理（或前端「定时任务」工具页），配置与执行历史存入数据库（`cron_jobs` / `cron_run_history` 表）。

---

## 🛠️ 开发命令

```bash
# 前端
npm --prefix frontend run dev       # 启动开发服务器（/api 经 proxy 转发到后端 :8000）
npm --prefix frontend run build     # 类型检查 + 生产构建（输出 dist/，由后端静态托管）
npm --prefix frontend run preview   # 预览生产构建
npm --prefix frontend run lint      # ESLint 检查（--max-warnings 0，零警告通过）

# 后端
python -m uvicorn backend.server.main:app --port 8000 --workers 4   # 启动后端（多 worker）
python -m compileall -q backend scripts tests                       # Python 全量语法检查

# 后端 pytest（先安装 backend/requirements-dev.txt）
pytest -m fast                                 # 日常快速回归
pytest -m core                                 # 提交前核心回归（包含 fast）
pytest                                         # 完整回归
pytest tests/backend/chat/test_tool_loop.py    # 按领域或文件定位
pytest --collect-only                          # 只查看收集结果

# RAG 黄金集门禁仍是独立评测命令
python -m scripts.eval_rag_golden gate
```

Python 脚本无需构建，直接 `python -m scripts.<模块名>` 运行。

---

## 🤝 贡献指南

欢迎 Issue 与 PR！

### 提交流程

1. **Fork** 本仓库并克隆到本地。
2. 从 `main` 新建分支：
   - 功能：`feat/简短描述`（如 `feat/paper-batch-export`）
   - 修复：`fix/简短描述`
   - 文档：`docs/简短描述`
3. 在分支上开发，**提交前必须通过下方「验证清单」**。
4. 提交信息遵循 **Conventional Commits**：
   ```
   feat(paper): 支持按标签批量导出 BibTeX
   fix(chat): 修复流式响应中断后状态未复位
   docs(readme): 补充安装与使用示例
   ```
5. 推送分支并发起 **Pull Request**，在描述中说明：动机、改动点、测试方式。
6. 至少 1 名维护者 Review 通过后方可合并。

### 验证清单（提交前逐项确认）

```bash
# 前端：lint、Vitest、架构边界、类型检查与构建
npm --prefix frontend run verify

# 后端：语法检查 + 核心 pytest 回归
python -m compileall -q backend scripts tests
python -m pytest -m core
```

> 前端使用 Vitest；后端使用 pytest。复杂的 SQLite、多进程与模块级环境回归仍由共享夹具放入隔离子进程执行，普通新增测试应直接写成 pytest 测试与 fixture。
> GitHub Actions 会在 Pull Request 与 `main` push 上执行前端 `npm run verify` 和后端完整 pytest；仓库管理员应将 `Frontend and backend verification` 配置为 `main` 的 required check。

### 代码规范

- **前端**
  - TypeScript 开启严格模式；禁止 `any` 滥用。
  - 组件文件 `PascalCase`（如 `PaperHub.tsx`），工具函数 `camelCase`。
  - 跨 Hub 类型放 `src/types/`，跨页面状态用 Zustand；Hub 内部也可维护专用类型和局部状态。
  - **新增页面/能力的归属判断**：有独立数据模型 → 才考虑一级导航（`src/config/navigation.ts` 的 `navGroups`）；否则 → 作为工具命令（`toolCommands`）暴露给 Cmd+K，并嵌入所属业务域。导航 manifest 是单一数据源，侧边栏无硬编码。
  - 提交前通过 ESLint（`--max-warnings 0`）。
- **后端（Python）**
  - 遵循 PEP 8；优先使用标准库，新增第三方依赖需同步更新 `backend/requirements.txt` 与 README 安装步骤。
  - **禁止 `openai` SDK**：LLM 调用一律走 `backend/server/llm.py`。
  - 调用方统一走 `scripts.database` 兼容 API；新增 SQL 放到 `scripts/db/repos/<domain>.py`，不要散落在路由或业务脚本。
  - 数据库结构变更必须在 `scripts/db/migrations/` 新增连续迁移，禁止修改已执行历史。
  - **空间隔离**：新增数据表/路由必须加 `space_id` 列并通过 `Depends(get_space_id)` 过滤；系统级接口可豁免。
  - **更新语义**：写操作返回 `rowcount > 0`，不要跨空间返回 True。
  - **新增工具 = 新模块**：用 `@register_tool` 装饰器写在 `backend/server/tools/<name>.py`（自动发现），不要在 Agent 主循环里硬编码工具分支；策略标注 `safe`（只读）/ `sensitive`（写库）/ `dangerous`（不可逆）。
  - 模块导入用正规包导入（`from . import x` / `from scripts import database`），**无 `sys.path` hack**。
  - 脚本入口采用 `python -m scripts.xxx <command> [--options]` 风格，输出 JSON 供后端解析。
- **提交**
  - 一个大功能拆成多个小 PR 更易 Review。
  - 不提交 `data/`、`node_modules/`、`*.db`、`.env`、`credentials/` 等（已在 `.gitignore`）。

### Issue 指南

- Bug：附复现步骤、环境（Node/Python 版本）、截图或日志。
- 新功能：描述使用场景与预期行为。

---

## 🔧 故障排查

| 现象 | 可能原因 | 解决 |
|------|----------|------|
| `/api/llm/status` 显示 `reachable=false` | 未配置 LLM 端点 / 服务未启动 | 检查 `.env` 的 `LLM_BASE_URL`/`LLM_API_KEY`；启动兼容 LLM 端点；`curl http://localhost:8000/api/llm/status` 验证 |
| `/api/*` 返回 404 | 前端 proxy 未指向后端 / 后端未启动 | 确认后端 `:8000` 已起；确认 `vite.config.ts` 的 `server.proxy['/api'].target` 指向 `VITE_API_TARGET` |
| `/api/*` 返回 500 | Python 后端异常 | 运行 `.venv\Scripts\python -m scripts.log_view --kind error --lines 100`；确认 `pip install -r backend/requirements.txt` 已完成 |
| AI 总结显示元数据模板 | LLM 端点不可达 / 模型名错误 | `curl http://localhost:8000/api/llm/status`；检查 `LLM_MODEL` 及端点是否支持配置的聊天补全路径 |
| RAG 索引失败 / 回答无引用 | LLM 不支持 `/v1/embeddings` 或索引未建 | 确认在设置页「RAG 文档检索」录入并触发索引；确认 `rag_enabled=true` 且勾选了来源；不支持 embedding 时后端会自动降级关键词检索 |
| Agent 卡在「等待审批」 | 审批模式为 manual/strict 或工具被 `AGENT_REQUIRE_APPROVAL_TOOLS` 强制 | 在前端审批卡片 / 运行历史「工具审批」tab 处理；或调 `AGENT_APPROVAL_MODE=auto`；超时（默认 300s）自动按拒绝处理 |
| Cron 任务没触发 | 表达式写错 / 调度器未启动 / 多 worker 抢锁 | 检查表达式（5 字段 cron 或 daily/weekly/hourly 快捷词）；带空间头请求 `GET /api/cron/jobs` 看 enabled 与 next_run；查看执行历史 `/api/cron/jobs/{id}/history` |
| 实验拉取失败 | 凭据无效、缺少可选 SwanLab SDK，或远程 API 不可达 | 检查设置页的连接测试，确认后端 Python 环境已安装 `swanlab`。私有化端点见[集成限制](./docs/TECH-DEBT.md#swanlab-远程同步)。 |
| 前端依赖装不上 | Node 版本过低 | 使用与 CI 一致的 Node 22 并运行 `npm --prefix frontend ci` |
| 数据库偶尔写入失败（busy） | 多进程/多设备并发写 | 检查是否有额外部署或同步设备同时写入同一数据库，并缩短长写事务 |

---

## 📄 文档索引

除本文外，更深入的设计与实现文档集中在 [`docs/`](./docs/README.md)：

- **ARCHITECTURE.md** — 系统定位、进程模型、分层、请求生命周期、关键架构决策
- **DATA-MODEL.md** — SQLite 数据模型、space-key 隔离、业务表（数量以 `docs/_meta.json` 为准）、更新语义
- **API.md** — 全部 `/api/*` 路由、SSE 帧格式、curl 速查
- **[AGENT-LLM.md](./docs/AGENT-LLM.md#5-agent-skills)** — LLM 客户端、Chat ReAct 循环、角色化 Agent 管线、技能包格式与安装
- **FRONTEND.md** — 前端技术栈、路由、状态管理、设计系统
- **OPERATIONS.md** — 启动、配置、多人内网、备份、故障排查、验收脚本
- **TECH-DEBT.md** — 已知技术债与重复实现清单

---

## 📄 许可证

本项目当前以内部 / 研究用途为主，许可证待定。如需商用或二次分发，请联系维护者。

---

发布变更见 [CHANGELOG.md](./CHANGELOG.md)，表、路由模块和懒加载页面统计见 [项目元数据](./docs/_meta.json)
