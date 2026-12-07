# 部署与运维

> 本页命令从仓库根目录执行，项目版本见[元数据](./_meta.json)。

---

## 1. 环境要求

| 工具 | 版本 | 必需 |
|---|---|---|
| Python | CI 使用 3.12 | 是 |
| Node.js | 推荐 22.3 或更高的 Node 22（CI 使用 Node 22）；PDF.js 也支持 20.16 起的 Node 20 | 构建或运行开发前端时需要 |
| Git | 任意 | 使用 Git 项目或新建受管理研发项目时需要；普通目录副本模式可不用 |

后端直接依赖共 12 个包（`backend/requirements.txt`）：

```
fastapi>=0.110      uvicorn[standard]>=0.29   pydantic>=2.6
pydantic-settings>=2.2   python-dotenv>=1.0   requests>=2.31
python-multipart>=0.0.9  aiosqlite>=0.20       jsonschema>=4.22,<5
PyMuPDF>=1.24           faiss-cpu==1.15.0     numpy>=1.25,<3
```

`requests` 给公式服务用；`python-multipart` 给备份上传用；
`jsonschema` 校验结构化输出；`PyMuPDF` 解析 PDF；`faiss-cpu` 与 NumPy 提供本地精确向量检索。
**没有 openai SDK**。FAISS 是必需原生依赖，启动检查实际执行 add/search。
本机实测 Python 3.12.3 / Windows x64，faiss-cpu 1.15.0 / NumPy 2.5.3；
其它平台需有适用 wheel。索引运行不需要 GPU。

### 研发工作区安全边界

研发运行写入 `data/dev_workspaces/<space>/<run>/`。Git 项目需要干净的工作区，普通目录应用变更前会核对源文件哈希。操作者显式应用变更并决定是否 push。执行器只接受白名单中的验证命令，通过参数数组启动子进程。项目中的测试和 npm 脚本继承宿主进程的文件与网络权限，依赖需事先安装。运行不可信项目时应使用单独的虚拟机或容器。

---

## 2. 启动

### 2.1 一键脚本（推荐）

#### 本机首次启动

准备 Python 3.12 和 Node.js 22（含 npm）。下载并解压[项目源码](https://github.com/loknini/ai-research-os/archive/refs/heads/main.zip)，在解压后的项目目录打开终端。使用 Git 获取源码时可执行以下命令。

```bash
git clone https://github.com/loknini/ai-research-os.git
cd ai-research-os
```

| 系统 | 启动 | 停止 |
|---|---|---|
| Windows | `.\start.bat` | `.\stop.bat` |
| macOS / Linux | `bash start.sh` | 在启动终端按 `Ctrl+C` |

首次启动会下载依赖。服务就绪后在浏览器打开 [http://localhost:5173](http://localhost:5173)，输入至少 4 个字符的空间口令，例如 `my-lab`。Windows 默认在后台运行，若 5173 端口已被占用，请打开启动器显示的前端地址。

#### 其他启动参数

```powershell
# Windows
.\start.bat -SkipFrontend        # 仅后端
.\start.bat -SkipBackend         # 仅前端
.\start.bat --help               # 查看全部启动选项
.\start.bat -ApiPort 9000        # 自定义后端端口
.\start.bat -ApiWorkers 4        # 交互模式可指定；Windows 后台模式固定单 worker
.\start.bat -DataDir "$HOME\Sync\airos-data"   # 覆盖数据目录
.\start.bat -ShowTerminals         # 调试时为前后端分别打开可见终端
.\stop.bat -LogDir ".\logs-local" # 启动时使用了自定义日志目录的示例
```

Windows 后台模式会把进程和实际端口记在日志目录下的 `state/`。停止时使用与启动时相同的 `-LogDir` 即可。

```bash
# Linux / macOS
bash start.sh --data-dir ~/Sync/airos-data
```

脚本首次运行会在项目根创建 `.venv`；每次启动会按 `backend/requirements.txt` 内容指纹和直接依赖导入结果检查环境，requirements 变化或包缺失时自动补装。依赖始终安装在 `.venv`，**不污染系统全局 Python**（仅创建 venv 那一刻用全局解释器）。

### 2.2 手动启动

```bash
# 终端 1 — 后端
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.server.main:app --port 8000 --workers 4 --log-config backend/uvicorn-log-config.json

# 终端 2 — 前端
cd frontend && npm install && npm run dev
```

开发态访问 `http://localhost:5173`（`/api` 经 Vite 代理转 `:8000`）。

### 2.3 生产部署（后端托管静态前端）

```bash
cd frontend && npm run build      # 产出 frontend/dist
cd .. && python -m uvicorn backend.server.main:app --host 0.0.0.0 --port 8000 --workers 4 --log-config backend/uvicorn-log-config.json
```

`frontend/dist` 存在时 uvicorn 会自动挂载为 SPA（`StaticFiles(html=True)`），`/api/*` 路由优先。**无需 nginx**。

> ⚠️ **不要加 `--reload`**：与 `--workers` 互斥，且会导致 Agent 后台线程被反复杀死。

---

## 3. 配置

### 3.1 `.env` 加载顺序

先 `<项目根>/.env`，再 `<项目根>/backend/.env`，均为 `override=False`（先到先得）。样例见 `backend/.env.example`。

### 3.2 环境变量清单

| 变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_BASE_URL` | `""` | 填写服务商给出的 API 根地址，保留其版本前缀，如 `/v1` 或 `/api/paas/v4` |
| `LLM_API_KEY` | `""` | |
| `LLM_MODEL` | `""` | |
| `LLM_TEMPERATURE` | `0.7` | |
| `LLM_MAX_TOKENS` | `4000` | |
| `LLM_TIMEOUT` | `120` | 秒 |
| `LLM_HTTP_PATH` | `/chat/completions` | 与 base 拼接成最终 endpoint |
| `CONTEXT_TOKEN_LIMIT` | `512000` | 读取模型配置失败时的回退值。Chat 在模块初始化时按配置模型的 contextWindow 设置预算 |
| `AGENT_CONTEXT_TOKEN_LIMIT` | `24000` | Agent 角色内上下文阈值（实现位于 `backend/server/agents/service.py`） |
| `AGENT_CONTEXT_KEEP_LAST` | `6` | Agent 保留末尾消息数 |
| `DB_PATH` | 无 | 直接指定 DB 文件，优先级高于 `DATA_DIR`。相对路径以项目根为起点 |
| `DATA_DIR` | `<项目根>/data` | 数据目录。相对路径以项目根为起点，SwanLab 首次保存配置或缓存时在此创建 `.swanlab/` |
| `APP_HOST` | `0.0.0.0` | 供启动时生成管理接口的安全提示；设置 uvicorn 实际监听地址使用 `--host` |
| `APP_PORT` | `8000` | 实例登记的备用端口值；设置实际监听端口使用 `--port` |
| `ADMIN_TOKEN` | `""` | 远程系统管理令牌；本机免令牌，远程设置/备份/SwanLab/Skills 必须提供 |
| `CORS_ORIGINS` | `*` | 逗号分隔；为 `*` 时自动关闭 credentials |
| `LOG_DIR` | `<项目根>/logs` | 长期日志目录；相对路径以项目根解析 |
| `LOG_LEVEL` | `INFO` | 应用日志最低级别 |
| `LOG_RETENTION_DAYS` | `30` | 运行日志及归档的保留天数 |
| `LOG_MAX_FILES` | `500` | 日志文件总数上限；活跃 Worker 文件不会被删除 |

### 3.3 LLM 配置（三选一）

**方式 A — 界面配置（推荐）**：「设置 → LLM API 配置」填 Base URL / API Key，点「获取模型」拉列表选模型，保存。保存写入 SQLite 的 `global_config` 并更新根目录 `.env` 冷备。当前 Worker 立即刷新，其他 Worker 在 5 秒缓存过期后的下次读配置时更新。

**方式 B — 编辑根目录 `.env`**，重启后端读取。已在界面保存的 LLM 配置以数据库为准。

**方式 C — 环境变量**，启动前设置。数据库尚无对应配置时，启动环境和 `.env` 提供默认值。

预设参考（`backend/.env.example` 内已列）：

| 提供方 | Base URL | 备注 |
|---|---|---|
| 硅基流动 | `https://api.siliconflow.cn/v1` | OpenAI 兼容端点 |
| 智谱 BigModel | `https://open.bigmodel.cn/api/paas/v4` | 使用服务商的 v4 路径 |
| Ollama | `http://localhost:11434/v1` | 本机服务，key 可填 `ollama` |



### 3.4 Obsidian 服务端目录选择

Knowledge Hub 的“添加 Vault”浏览的是**后端所在机器**的目录，而不是浏览器所在电脑的目录。目录浏览、添加 Vault 和扫描属于文件系统管理能力：本机访问免管理令牌；从内网其它设备访问时，必须先在设置页输入 `ADMIN_TOKEN`。手动输入仍受支持，但必须填写后端机器上的绝对路径。

扫描结果保留 Vault 内的相对路径。前端默认将这些路径还原为可展开的目录树，也可切换到“最近修改”按文件修改时间倒序查看；搜索会匹配文件名、目录路径和标签，并自动展开匹配项的父目录。

### 3.5 数据目录「设一次忘掉」

在项目根创建 `.airos-data-dir` 文件，首行写数据目录绝对路径即可。优先级：

```
命令行 -DataDir  >  .airos-data-dir 文件  >  已有环境变量 DATA_DIR  >  <项目根>/data
```

---

## 4. 多人内网使用

1. 生产部署要从内网直接访问后端，请用 `python -m uvicorn backend.server.main:app --host 0.0.0.0 --port 8000`。开发部署可通过 Vite 在局域网提供前端并代理到本机后端。
2. 同事访问 `http://<你的内网IP>:8000`（生产态）或 `:5173`（开发态，Vite 已 `host: true`）。
3. 首屏 `SpaceGate` 要求每人填写自己的**空间口令**（≥ 4 字符），此后所有数据按空间隔离。
4. 需要协作时，用顶栏空间指示器的「分享」生成 `?space=xxx` 链接发给对方，对方打开即自动进入同一空间。
5. 如需从其它设备进入设置、备份、SwanLab 或 Skills，请在后端 `.env` 配置至少 32 字符的 `ADMIN_TOKEN`，
   然后在设置页“系统管理访问”输入；令牌只保存在该浏览器标签页。

**边界说明**：

- 空间是**数据视图隔离，不是安全边界**——知道口令即可访问。仅适用于可信内网。
- LLM 配置、SwanLab 配置、Skills、备份是**全局共享**的，修改会影响所有人，因此远程访问受 `ADMIN_TOKEN` 保护。
- 不要把服务暴露到公网。

---

## 5. 数据备份与多设备同步

默认情况下 SQLite、归档 PDF 和记忆文件均位于 `DATA_DIR`。配置 `DB_PATH` 后数据库可能位于该目录外。Obsidian Vault 和绑定的源代码项目由各自目录管理，另行备份。

### 5.1 方式一：数据目录指向同步盘（日常双设备首选）

后端通过 `DATA_DIR` 定位数据目录，目录不存在时自动建库建表，**无需改代码**：

```powershell
.\start.bat -DataDir "$HOME\Sync\airos-data"
```

```bash
bash start.sh --data-dir ~/Sync/airos-data
```

配合 **Syncthing**（开源、去中心化、不绑云账号）在两台机器间实时同步该目录，即可实现「单数据源」，从根上消灭「哪边才是最新」的问题。步骤：两台都装 Syncthing → 添加同一个同步文件夹并互加设备 ID → 启动时把 `DATA_DIR` 指过去。

> ⚠️ **铁律：同一时刻只能有一台机器在写这个库。** SQLite 不支持多进程跨机并发写，两台同时写有损坏风险。离开工位前关掉那台的服务。
>
> 若已冲突（出现 `.sync-conflict-<时间戳>` 副本）：先停掉两台的服务 → 对比副本与原文件保留想要的那份 → 删除冲突副本 → 再启动其中一台。

同理适用于 OneDrive / iCloud / 坚果云，但实时性与冲突处理不如 Syncthing。

### 5.2 方式二：备份包导出 / 导入（换机最稳妥）

界面「设置 → 数据备份与迁移」：

- **导出**：整个 `DATA_DIR` 打包 zip 下载；SQLite 通过 Online Backup API 生成 WAL 一致性快照，自动剔除缓存、实例心跳及 `-wal` / `-shm` sidecar，附 `manifest.json`。
- **导入**：选择 zip，后端先完整校验并暂存，再把当前数据快照到 `<DATA_DIR 同级>/.backup-<时间戳>`；
  文件使用原子替换，任一步失败都会自动回滚并返回错误；若 Worker 被强制终止，下次启动会在数据库初始化前根据
  `.airos-backup-import.json` 自动恢复，不再产生部分成功。

```bash
curl -X POST http://localhost:8000/api/backup/export -o airos-backup.zip
curl -X POST http://localhost:8000/api/backup/import -F "file=@airos-backup.zip"
```

远程调用需额外添加 `-H "X-Admin-Token: $ADMIN_TOKEN"`。同一部署的导入和导出通过跨进程文件锁互斥。

> 导入是**整库覆盖、不合并**，会替换所有空间的数据。适合换机，不适合日常来回同步。

### 5.3 方式三：直接拷贝

停掉服务后复制实际使用的 `DATA_DIR`，若数据库通过 `DB_PATH` 指向其他位置，还需复制该数据库。WAL 模式下注意一并拷贝 `-wal` / `-shm` 文件，或先正常关闭服务让 WAL checkpoint 完成。

---

## 6. 故障排查

| 症状 | 排查方向 |
|---|---|
| 前端一直显示「离线」 | `curl http://localhost:8000/api/healthz`；检查后端是否起了、端口是否被占；Vite 代理目标 `VITE_API_TARGET` 是否正确 |
| 空间接口返回 400 `HTTP_ERROR`，提示缺少或过短的 `X-Space-Key` | 从界面退出当前空间并填写至少 4 个字符的口令。直接调用 API 时检查请求头 |
| Chat / 总结报 LLM 错误 | `curl http://localhost:8000/api/llm/status`；用「设置 → 测试连接」看具体 401/403/404/429 诊断 |
| `web_search` 所有检索源超时 | 查看 `app.<PID>.log` 中的 `skill.attempt`。确认代理端口确实在监听且同时配置 HTTP/HTTPS 代理；国内网络建议配置 `BOCHA_API_KEY`，避免只依赖 DuckDuckGo/Wikipedia |
| LLM 返回 404 | **Base URL 与 path 拼接重复**。确认 Base URL 使用供应商的版本前缀，`LLM_HTTP_PATH` 只是 `/chat/completions` |
| 改了 LLM 配置不生效 | 确认设置保存成功并检查当前有效配置；其他 Worker 缓存最多 5 秒。手工改环境文件时留意数据库配置优先级 |
| `database is locked` | 检查是否两个进程/两台机器同时写同一个库；确认 WAL 生效（`PRAGMA journal_mode` 应为 wal） |
| Cron 任务没触发 | 检查 5 字段表达式或 daily/weekly/hourly；查看任务的 `enabled` / `nextRun` 与 `/api/cron/jobs/{id}/history`。多 Worker 使用旧 `next_run` 原子领取，某个 Worker 未领取通常表示另一个 Worker 已推进该次计划 |
| 手动 Cron 看似未改变计划时间 | 这是预期语义：立即执行会更新 `lastRun/runCount` 并写历史，但不推进原 `nextRun` |
| Agent run 卡在 running | 查 `agent_run_events` 最后一条事件；LLM 超时（默认 120s）会让阶段长时间无输出；可调 `POST /runs/{id}/cancel` |
| PDF 预览空白 | 检查同源 `/pdf.worker.min.mjs` 是否返回 200；在 `frontend/` 执行 `npm run postinstall` 复制匹配版本的 worker，生产部署随后重新构建 |
| 字体不对 | Google Fonts CDN 不可达，回退系统字体。离线需自托管 Manrope / Space Grotesk |
| 前端类型报错 | `cd frontend && npx tsc --noEmit` 看完整错误；本项目 `strict` + `noUnusedLocals` 全开 |

### 日志与探针

```bash
curl http://localhost:8000/api/healthz     # 版本 + DB 路径 + 是否存在
curl http://localhost:8000/api/llm/status  # LLM 配置与可达性（30s 缓存）
```

后端使用 Python 标准库 `logging` 保存长期日志，无需额外日志依赖。项目根目录
`logs/` 是唯一正式日志入口，`backend/logs/` 已永久废弃：

```text
logs/
├── launcher/                 # 启动器 stdout/stderr（Uvicorn 行含时间戳），10 MB 轮转、保留 5 份
│   ├── backend.log
│   ├── backend.err.log
│   ├── frontend.log
│   └── frontend.err.log
├── runtime/                  # 活跃 Worker 的独立 PID 日志
│   ├── app/app.<PID>.log
│   ├── access/access.<PID>.log
│   └── error/error.<PID>.log
├── archive/<日期>/<类别>/    # 已退出 Worker 的日志
└── state/                    # backend.pid / frontend.pid
```

- `<PID>` 隔离多 Worker 写入，避免 Windows 多进程竞争同一个轮转文件。
- `stop.bat` 和 `start.sh` 停止服务后会把已退出 Worker 的日志按日期归档。
- 启动时先迁移旧平铺日志，再按 `LOG_RETENTION_DAYS` 和 `LOG_MAX_FILES` 双重清理；活跃日志始终受保护。
- pytest 共享夹具为每个复杂回归创建临时 `DATA_DIR/LOG_DIR`，子进程结束后自动删除，不污染正式日志。
- FastAPI lifespan 在退出时会停止并等待 Cron、研发协调器、RAG dispatcher 与实例心跳，确保数据库工作线程不会在事件循环关闭后继续回调。
- 每个 HTTP 响应携带 `X-Request-ID`，相同 ID 会进入应用日志，便于串联排障。
- 工具日志只记录工具名、参数字段名、检索源、耗时和状态，不记录 API Key 或完整请求内容。
- `launcher/backend*.log` 通过 `backend/uvicorn-log-config.json` 为 Uvicorn 原始输出补充时间戳；正式排障仍优先使用 `runtime/` 日志及下方统一查看命令。
- 后台启动前端时会设置 `NO_COLOR=1`、`npm_config_color=false` 并移除 `FORCE_COLOR`，避免 Vite 的 ANSI 颜色控制码污染 `launcher/frontend*.log`；交互式 `-ShowTerminals` 模式仍保留终端颜色。

统一查看命令会自动发现多个 PID 文件，并按每行时间戳合并为同一条时间轴，无需人工寻找最新 Worker：

```powershell
# 最近 100 行应用日志
.\.venv\Scripts\python.exe -m scripts.log_view --kind app --lines 100

# 持续跟踪全部当前日志，并自动发现新 Worker
.\.venv\Scripts\python.exe -m scripts.log_view --kind all --follow

# 查询错误日志及历史归档
.\.venv\Scripts\python.exe -m scripts.log_view --kind error --include-archive --lines 200

# 手动执行归档与双重清理
.\.venv\Scripts\python.exe -m backend.server.core.log_maintenance prepare
```

---

## 7. 验收脚本

```powershell
# 首次安装开发测试依赖
python -m pip install -r backend/requirements-dev.txt

# 日常快速回归 / 提交前核心回归 / 完整回归
pytest -m fast
pytest -m core
pytest

# 查看套件，不执行；或按领域定位
python -m scripts.gen_docs_meta --check
pytest --collect-only
pytest tests/backend/chat
pytest tests/backend/rag/test_faiss.py

# Python 语法与完整后端测试
python -m compileall -q backend scripts tests
pytest -x

# 前端护栏
Push-Location frontend
npx tsc --noEmit
npm run lint
npm run build
Pop-Location
```

pytest 从 `tests/backend/` 收集分领域的回归测试。共享夹具为复杂回归启动独立 Python 子进程，避免 `DATA_DIR`、logging handler、模块缓存和环境变量跨测试泄漏，并把退出码为 0 的后台线程/事件循环异常判为失败。

前端历史上的 SSE、Markdown 表格和专家团队静态 QA 已迁入 `frontend/src/**/*.test.ts(x)`，由 Vitest 统一发现；`scripts/` 不再保留游离的 `qa_verify_*` 入口。

### 7.1 CI 门禁

`.github/workflows/ci.yml` 在 `main` push 和所有 Pull Request 上使用 Windows、Python 3.12 与 Node 22：

1. 安装 `backend/requirements-dev.txt` 与前端锁定依赖；
2. 执行 `npm run verify`；
3. 执行完整 `python -m pytest`；
4. 上传保留 14 天的 JUnit `pytest-report`。

工作流失败会返回非零状态。若要在 GitHub 服务端禁止绕过红灯合并，还需在仓库
`Settings → Rules → Rulesets` 中为 `main` 启用“Require status checks to pass”，并选择
`Frontend and backend verification`。这是仓库权限设置，无法仅通过工作流文件强制开启。


## 本地文档索引流水线

点击重新索引后，后台先枚举文件，再由一个独立 PDF 进程完成抽取、清洗、段落重建与切片。
协调器收到一篇文档后写入暂存代，随即按批嵌入；此时 PDF 进程可以继续处理后续文档。
预读最多两篇文档（包含正在抽取的一篇），队列满后停止继续读取。
本地嵌入维持每批 8 个切片，API 每批 16 个；推理在线程中执行，数据库写入仍由协调器顺序提交。
TXT/Markdown 在线程中抽取，不启动 PDF 子进程。

界面阶段“解析与嵌入并行”中的切片总数是**当前已发现的数量**，后续解析会继续增加；
进度采用单调的估算值，最终激活成功后才到 100%。未配置嵌入或初次推理失败时仍可生成关键词索引；
已经写入部分向量后遇到推理失败则保留断点并报失败。

取消、失败或服务正常停止时会结束预读和 PDF 子进程。正在执行的嵌入批次会先返回，
随后检查取消状态，取消后不再写入该批向量。已提交的文档和向量保留为不可见暂存代，支持后台任务断点恢复。
重建期间检索继续使用旧的活动代，完成后先准备 FAISS 快照，再统一切换活动代；
再次提交全新重建任务仍会清理旧暂存代，复用文件指纹、清洗后内容与相同 profile 的向量缓存。

PDF 正文重建规则为 `paragraph-source-v3`，版面规则为 `layout-v1`：允许同字号、同栏且行距连续的正文跨独立文本块连接，
兼容首行缩进与 OCR 微小倾斜，仍保留真正的段落、章节、列表、公式和表格分隔。
正文按栏位重排；局部重复页边文字与标题/页码配对用于识别页眉页脚，图题、图内文字和旁注独立成片。
跨页段落只有满足布局与句子连续性证据才连接，切片页码取自逐段来源，不能假定重建文本仍按物理页连续排列。
全页扫描图片不充当图示范围；缺少可验证局部图形证据的图题标为待确认，疑似错误字符保留并提示核对，不做全局替换。
检索预览保留存储正文中的换行，浏览器还会根据容器宽度自动折行；不以“零换行”判断切片质量。
旧版活动切片不会在显示时改写，升级后需要提交一次新的“重新索引”任务；新任务会重新抽取旧签名的文档，
相同文本与同一模型规格的向量缓存仍可复用。规则版本不一致的暂存断点会报失败，避免同一代混入两种正文重建结果。

## FAISS 迁移

新安装直接安装 backend/requirements.txt；正式环境不再安装 sqlite-vec。
升级已有 vec0 虚表的数据库时，必须先停止旧后端，再在**原虚拟环境仍安装旧扩展时**
完成一次旧派生表清理。否则 SQLite 无法 DROP vec0，会报 no such module: vec0。
不要修改 v1–v5 或 schema_migrations 校验和，不要删除 rag_chunks、embedding 或原文文件。

PowerShell（DATA_DIR / DB_PATH 自定义部署需使用实际数据库路径）：

```powershell
.\stop.bat
# 尚未卸载旧 sqlite-vec 的环境中；只删除可再生成的向量投影。
@'
import sqlite3
import sqlite_vec
from pathlib import Path
path = Path("data/ai_research_os.db").resolve()
assert path.is_file()
with sqlite3.connect(path) as conn:
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.execute("DROP TABLE IF EXISTS rag_vec")
    conn.enable_load_extension(False)
'@ | .venv\Scripts\python.exe -
.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.venv\Scripts\python.exe -m scripts.database
# v6 一次性建立 revision 日志/索引元信息；以下仅复用存量向量，不再跑 PDF/Embedding。
.venv\Scripts\python.exe -m scripts.build_faiss_index
.venv\Scripts\python.exe -m pip uninstall -y sqlite-vec
.venv\Scripts\python.exe -m pip check
.\start.bat
```

已经提前卸载旧扩展的用户，可在独立临时维护环境安装旧 sqlite-vec 完成 DROP，
正式运行环境保持仅依赖 FAISS。历史 baseline 中的 rag_vec_meta 定义保留用于迁移校验，
v6 会删除它；应用不再导入或加载 SQLite 向量扩展。

配置（重启生效）：

| 环境变量 | 默认 | 作用 |
|---|---:|---|
| RAG_FAISS_THREADS | 4 | 每个 FAISS 调用线程的 OpenMP 上限 |
| RAG_FAISS_SEARCH_CONCURRENCY | 2 | 每 worker 的 FAISS 执行线程数上限 |
| RAG_FAISS_CACHE_MB | 512 | 每 worker 常驻缓存预算，包含 ID 映射估算 |
| RAG_FAISS_DIR | DATA_DIR/rag/faiss | 派生索引文件目录 |
| RAG_CPU_THREADS | 4 | 本地 Embedding 的 CPU 线程上限 |

预算不是整个进程的内存硬限制：查询构建、增量复制与 Embedding 仍需临时内存；
单个源超预算时只临时构建并检索，不常驻，后续访问会重新加载。多 worker 的预算会叠加。
索引放本机磁盘；多个部署各用自己的 DATA_DIR/数据库，不共享一份索引目录。
旧快照和未发布目录保留至少 24 小时，后台空闲时清理不再被 DB 引用的目录。
DROP 不会自动缩小 SQLite 文件；不要为了缩文件在启动时执行大库 VACUUM。

本次环境和验收记录：
logs/faiss-migration-environment-2026-10-09.json（迁移前依赖），
data/evals/faiss-migration-2026-10-09/（安装验证、性能和数据核对）。
