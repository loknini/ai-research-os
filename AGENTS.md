# AGENTS.md - AI-Research-OS 项目说明

> 本文档面向 **AI 协作者 / 自动化 Agent**。架构、数据模型、API、Agent/LLM 设计与前端细节见 [`docs/`](./docs/README.md)，数字以 `docs/_meta.json` 为准，本文只给概览与开发规范。

## 项目概览

**项目名称**: AI-Research-OS
**项目定位**: 面向研究生与科研工作者的**一站式 AI 研究与开发工作台**
**核心理念**: 本地优先的可视化工作台，支持模块扩展和多人内网使用。

**三条硬约束**

1. **本地优先**：本地记录和检索使用 SQLite 与文件系统。抓取论文、远程模型推理和实验平台同步按需连接相应服务。
2. **零重依赖约束**：LLM 客户端使用标准库 `urllib`，禁止引入 `openai` SDK。默认后端依赖以 `backend/requirements.txt` 为准，包含 PyMuPDF、NumPy 和 FAISS。可选模型推理依赖另列于 `backend/requirements-optional.txt`。
3. **不登录多人可用**：靠 space-key 软隔离，而非账号体系；内网共享同一部署。

---

## 项目结构

```
./
├── frontend/              # React 18 + TypeScript 前端
│   └── src/
│       ├── hubs/          # 功能模块（含 Lab 内嵌的 Software、Experiment）
│       ├── components/    # 通用 / 布局 / UI 组件（含 .glass 设计系统）
│       ├── stores/        # Zustand 应用、生成任务和主题状态
│       ├── services/      # 统一 API transport（api.ts 注入空间键/管理令牌并处理错误、超时与流）
│       ├── hooks/         # 少量跨 Hub hooks（大多内聚在各 Hub）
│       ├── types/         # TypeScript 类型定义
│       └── utils/         # 工具函数
├── backend/               # 独立 FastAPI 后端（默认端口 8000，Windows 后台单 worker）
│   ├── server/
│   │   ├── main.py        # 应用入口，挂载 /api 路由 + 静态托管前端
│   │   ├── core/          # 配置、日志、安全边界、健康检查与生命周期
│   │   ├── agents/        # Agent 服务、团队定义与后台 DAG 运行器
│   │   ├── development/   # 研发工作区与后台运行器
│   │   ├── rag/           # 文档切片、嵌入、索引、检索与后台任务
│   │   ├── services/      # 备份、设置等应用服务
│   │   ├── llm.py         # LLM 客户端（OpenAI 兼容，urllib，零额外依赖）
│   │   ├── db.py          # 引导 database.py + init_db()
│   │   ├── deps.py        # get_space_id 空间隔离依赖
│   │   └── routers/       # tasks / projects / notes / papers / chat / agent / settings ...
│   ├── resources/agents/  # Agent 角色、模板与内置团队 JSON
│   ├── skills/            # 开放格式的 Agent Skills，每个技能包可附本工作台的工具绑定
│   └── requirements.txt   # 后端依赖（不含 openai）
├── scripts/               # Python 后端脚本（业务逻辑，输出 JSON 供后端解析）
│   ├── database.py        # SQLite 兼容门面（保留既有导入路径）
│   ├── db/                # 连接内核、显式迁移与领域 repositories
│   ├── fetch_arxiv.py     # arXiv 抓取
│   └── ...
├── data/                  # 数据存储（SQLite / PDF / 导出，已 gitignore）
├── docs/                  # 架构与设计文档（见 docs/README.md 索引）
├── AGENTS.md              # 本文
├── CHANGELOG.md           # 版本与里程碑变更
├── README.md              # 面向人类用户的项目说明
└── start.bat / stop.bat / start.sh   # Windows 启停与 macOS / Linux 启动脚本
```

> **模块导入约定**：`backend` 与 `scripts` 都是 Python 包。新增代码使用包导入，使模块能从仓库根目录以 `python -m` 运行。
> - `backend/server/` 内按包层级使用相对导入，例如 `agents/runner.py` 引用同包服务时使用 `from . import service`，引用上层数据库门面时使用 `from .. import db`。
> - 引用顶层 `scripts/` 包：`from scripts import database` / `from scripts.chat_agent_stream import execute_tool` 等。
> - Agent 角色管线真身在 `backend/server/agents/service.py`，由
>   `backend/resources/agents/agent_roles.json` 驱动；旧根级模块已经退役。

---

## 技术栈

| 层级 | 技术 | 用途 |
|------|------|------|
| **前端** | React 18 + TypeScript + Vite 5 | UI 开发框架 / 构建 |
| | TailwindCSS + 源码内置 UI 组件 | 样式和通用组件，部分组件基于 Radix UI |
| | Zustand | 管理跨页面共享的应用、生成任务和主题状态 |
| | React Router v6 | 前端路由 |
| | Vite Proxy | `/api` 转发至 FastAPI 后端（:8000） |
| **后端** | FastAPI + uvicorn（多 worker） | 独立后端服务 |
| | LLM 客户端 (llm.py) | OpenAI 兼容接口，urllib 实现，零新增依赖 |
| | aiosqlite + SQLite (WAL) | 本地数据持久化，持久层按操作打开连接 |
| | SSE 流式 | Chat 与 Agent 均使用 SSE；前端分别按各自事件语义解析 |
| **存储** | SQLite + 文件系统 | 本地数据；按 space-key 软隔离（表/路由/Hub 数量以 `docs/_meta.json` 为准） |

---

## 核心功能模块（Hubs）

| Hub | 功能 | 状态 |
|-----|------|------|
| **Dashboard** | 首页仪表盘、全局统计 | ✅ 已实现 |
| **Paper Hub** | 论文抓取、筛选、AI 总结、PDF 预览 | ✅ 已实现 |
| **Task Hub** | 任务管理、子任务、优先级、AI 建议 | ✅ 已实现 |
| **Software Hub** | 研发实验中的项目规划与隔离开发工作区 | ✅ 已实现（后台执行、测试、审查、显式应用） |
| **Knowledge Hub** | 研究笔记、Markdown、版本历史 | ✅ 已实现 |
| **Experiment Hub** | SwanLab 实验追踪、对比 | 外部同步依赖凭据与可选 SDK，目前有[集成限制](./docs/TECH-DEBT.md) |
| **Chat Hub** | 流式对话、技能调用、专家配置、会话附件与知识增强 | ✅ 已实现 |
| **Formula Hub** | 公式 OCR → LaTeX | ✅ 已实现 |
| **Citation Hub** | 引用检索与 BibTeX 生成 | ✅ 已实现 |
| **Settings Hub** | LLM/SwanLab 配置、数据备份迁移 | ✅ 已实现 |
| **Agent Runs** | 侧边栏跨任务状态总览、后台运行历史、工具审批、完成提醒 | ✅ 已实现 |
| **Expert Teams** | 可视化 DAG、角色模板、导入导出 | ✅ 已实现 |
| **Cron** | 定时命令、Agent 运行和 arXiv 抓取 | ✅ 已实现 |

---

## 环境要求

CI 在 Windows 上使用 Python 3.12 和 Node.js 22。开发时可按这一组合准备环境；前端需 npm，Git 工作区开发模式还需 Git。

---

## 快速开始

### 1. 安装依赖（手动开发）

```powershell
# 从仓库根目录运行。Windows 一键启动会自动安装运行依赖。
npm --prefix frontend ci
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
```

### 2. 配置 LLM

在「设置 → LLM API 配置」中填写 Base URL、API Key 和模型名。保存时更新 SQLite 全局配置和仓库根目录的 `.env`。当前 worker 立即生效，其他 worker 在最多 5 秒的缓存到期后读取新值。

首次配置也可参考 `backend/.env.example` 创建根目录 `.env`。已通过设置页保存的数据库配置优先。

### 3. 启动开发服务器

```powershell
# 一键启动（后端 + 前端）
.\start.bat

# 或手动分别启动：
# 终端 1: 启动 FastAPI 后端（多 worker）
.venv\Scripts\python.exe -m uvicorn backend.server.main:app --port 8000 --workers 4

# 终端 2: 启动前端开发服务器
cd frontend
npm run dev
```

### 4. 访问应用

打开浏览器访问: `http://localhost:5173`

---

## 开发规范

### 命名规范

- **组件文件**: PascalCase (e.g., `PaperHub.tsx`)
- **工具函数**: camelCase (e.g., `fetchArxivPapers`)
- **常量**: UPPER_SNAKE_CASE (e.g., `MAX_PAPER_COUNT`)
- **类型**: PascalCase (e.g., `TPaper`, `IProps`)
- **后端模块**: snake_case (e.g., `chat_agent_stream.py`)

### 代码组织

- 每个 Hub 独立目录，包含页面、组件、Hooks（hook 内聚在 Hub 内，跨 Hub 公共 hook 才放 `src/hooks/`）。
- 通用组件放在 `components/` 目录。
- 类型定义集中在 `types/` 目录。
- 跨页面共享状态使用 Zustand；页面局部状态优先内聚到所属 Hub。

### 后端铁律

- **禁止 `openai` SDK**：LLM 调用一律走 `backend/server/llm.py`（`urllib` 实现）。
- **数据库操作统一走持久层**：调用方继续从 `scripts.database` 使用兼容 API；新增 SQL 放入 `scripts/db/repos/<domain>.py`，不要散落到路由或业务脚本。
- **Schema 变更必须新增迁移**：在 `scripts/db/migrations/` 增加连续、单向的新版本；禁止修改已经执行的迁移或把新结构探测塞回 baseline。
- **空间隔离**：新增数据表/路由必须加 `space_id` 列并通过 `Depends(get_space_id)` 过滤；系统级接口可豁免空间头，
  但 settings/backup/skills/swanlab 等敏感全局能力必须通过 `Depends(require_admin)`：本机免令牌，远程要求 `X-Admin-Token`。
- **更新语义**：返回布尔值的单条更新或删除操作用 `rowcount > 0` 表示成功，按实体 ID 和空间筛选。返回记录或数量的仓储遵循各自契约。
- **新增工具 = 新模块**：工具用 `@register_tool` 装饰器写在 `backend/server/tools/<name>.py`（自动发现），不要在 Agent 主循环里硬编码工具分支。
- **技能包**：在 `backend/skills/<skill-name>/SKILL.md` 按 Agent Skills 规范填写与目录同名的 `name` 和触发用途 `description`。本地命令、参数和已有团队引用的工具 ID 放在可选的 `ai-research-os.json`。示例见[技能开发说明](./docs/AGENT-LLM.md#5-agent-skills)。
- **外部技能**：后端还会发现运行用户的 Codex、WorkBuddy、CodeBuddy 和共享技能目录，默认关闭。管理界面和团队配置应按唯一工具 ID 操作，这样同名的不同来源可以共存。宿主安装目录只读。
- **工具策略标注**：只读工具 `policy="safe"`；写库等有副作用 `policy="sensitive"`；删除/覆盖等不可逆 `policy="dangerous"`（非 strict 模式自动拦截）。

---

## 关键文件

| 文件 | 说明 |
|------|------|
| `docs/README.md` | 文档索引（架构/数据/API/Agent/前端/运维/技术债） |
| `frontend/src/services/api.ts` | 前端唯一 HTTP transport，统一空间键、管理令牌、连接状态与响应适配 |
| `backend/server/` | FastAPI 后端（路由、LLM 客户端、配置、空间隔离依赖） |
| `backend/server/agents/service.py` | 角色化 Multi-Agent 真身（由 `backend/resources/agents/agent_roles.json` 驱动） |
| `backend/server/tool_registry.py` | **工具注册表 + 审批策略内核**（`@register_tool` / safe-sensitive-dangerous / auto-manual-strict） |
| `backend/server/tools/` | **内置工具目录**（`pkgutil` 自动发现，新增工具零改动主循环） |
| `backend/server/context.py` | **共享上下文管理**（token 估算 / LLM 摘要 / `compact_messages`，Chat 与 Agent 共用） |
| `backend/server/agents/runner.py` | 后台非阻塞 runner（消费 `__approval_required` 审批等待 + `__replay` 落库） |
| `scripts/database.py` | SQLite 兼容门面（初始化与既有 API re-export） |
| `scripts/db/` | `core.py` 连接/事务；`migrations/` 显式版本；`repos/` 领域 SQL |
| `tests/backend/` | 分领域的 pytest 后端回归（`fast/core` markers） |
| `.github/workflows/ci.yml` | Pull Request 与 main 分支的前后端完整验证门禁 |
| `.env` / `backend/.env.example` | 根目录本地配置和随仓库分发的配置样例 |
| `start.bat` / `stop.bat` | Windows 一键启动与停止脚本 |

---

## 参考资源

- [文档索引](./docs/README.md)
- [FastAPI 官方文档](https://fastapi.tiangolo.com)
- [shadcn/ui 组件库](https://ui.shadcn.com)

---

## 备注

版本与规模见 [生成的项目元数据](./docs/_meta.json)，功能变更见 [CHANGELOG.md](./CHANGELOG.md)。
