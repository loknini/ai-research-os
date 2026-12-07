# 文档索引

> 项目版本、业务表、挂载的 Router 模块和前端 Hub 数量由[生成脚本](../scripts/gen_docs_meta.py)从代码统计，见[架构元数据](./_meta.json)。各 HTTP 端点可在后端的 `/docs` 查看。

```mermaid
flowchart TB
  SPA["React SPA (Vite :5173) + X-Space-Key"] --> API["FastAPI :8000 /api/*"]
  API --> DB[("SQLite WAL + 文件系统")]
  API --> LLM["OpenAI 兼容 LLM (urllib)"]
  API --> EXT["arXiv / Crossref / SwanLab / SimpleTex"]
```

## 读哪里

| 想做什么 | 看哪里 |
|---|---|
| 架构、分层、生命周期、决策 | [ARCHITECTURE.md](./ARCHITECTURE.md) |
| 后端目录职责、依赖方向、兼容策略 | [BACKEND-STRUCTURE.md](./BACKEND-STRUCTURE.md) |
| 表结构、隔离、迁移 | [DATA-MODEL.md](./DATA-MODEL.md) |
| 路由、SSE、curl | [API.md](./API.md)（以 `/docs` OpenAPI 为准） |
| LLM、Agent、上下文、Skills | [AGENT-LLM.md](./AGENT-LLM.md) |
| 前端、路由、状态、设计 | [FRONTEND.md](./FRONTEND.md) |
| 启动、配置、备份、排障 | [OPERATIONS.md](./OPERATIONS.md) |
| 技术债 | [TECH-DEBT.md](./TECH-DEBT.md) |

## 参与开发

从 `main` 新建分支，按改动使用 `feat/`、`fix/` 或 `docs/` 前缀。提交说明沿用 Conventional Commits，例如 `fix(chat): 修复消息重复发送`。目录、命名和数据库迁移约定见[协作指南](../AGENTS.md)。

提交前运行前端验证、Python 语法检查和后端核心回归。发起 Pull Request 时说明动机、改动和验证方式，至少一位维护者审阅通过后合并。提交 Bug 报告时请附复现步骤、环境和相关日志。[验证命令与 CI 门禁](./OPERATIONS.md#7-验收脚本)

## 约定

- 空间头 `X-Space-Key`（`trim+lower`），处理器级 `Depends(get_space_id)`，非中间件。
- LLM 调用一律走 `backend/server/llm.py`，禁止 `openai` SDK。
- `_meta.json` 中的 `spaceTables` 统计历史空间回填清单。实际具有 `space_id` 的表及全局表见[数据模型](./DATA-MODEL.md)。
