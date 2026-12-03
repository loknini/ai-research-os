# 技术债清单

> 已核销的 T1–T16 及审计纠正记录保存在[变更日志](../CHANGELOG.md)。

## GitHub 合并门禁需在仓库设置核实

- **现状**：`.github/workflows/ci.yml` 在 Pull Request 与 `main` push 时执行文档元数据检查、前端 `npm run verify` 和后端完整 pytest，并上传 JUnit 报告。
- 本地工作流可以验证哪些检查会运行。要确认失败的检查是否阻止合并，需在 GitHub 查看覆盖 `main` 的分支保护或 ruleset，核对是否要求 `Frontend and backend verification` 通过。
- **验收**：创建一个故意使测试失败的临时 Pull Request，确认合并按钮被禁用；测试恢复后，检查通过且允许合并。

## T17. 历史隔离 case 与 RAG 黄金集仍可继续产品化

- **优先级**：低。
- **现状**：Chat 工具循环和 LLM 状态已经迁为原生 pytest；其余复杂的 SQLite、多进程和 RAG
  回归仍保留在 `tests/backend/_cases/`，由共享 fixture 隔离执行。RAG 黄金集 CLI 已改用 argparse，
  但语料仍由本机业务数据合成，没有可提交、经人工评审且脱敏的独立基准集。
- **影响**：不影响 CI 门禁和回归正确性，但历史 case 的报告粒度较粗，RAG 检索质量也暂时不适合在
  公共 CI 中作为稳定阈值门禁。
- **建议**：按修改频率逐域原生化剩余 case；另行建立版本化、脱敏、人工评审的 RAG 固定语料后，
  再把 `eval_rag_golden gate` 加入 CI。
- **验收**：`_cases/` 归零或仅保留确需进程隔离的场景；固定黄金集具备来源、评审和版本记录，
  在无用户数据库、无外部 LLM 的环境中可重复通过。

## SwanLab 脚本入口

从仓库根目录运行 `python -m scripts.swanlab_api check_status` 会得到 `ModuleNotFoundError: No module named 'swanlab_integration'`。后端以同样的包模块方式启动脚本，脚本却按顶层模块导入同目录的实现，因此读取缓存和状态时也会失败。修复后应在未配置 SwanLab Key 时从相同入口取得结构化状态，再验证需要凭据的远程操作。[SwanLab 脚本](../scripts/swanlab_api.py) · [子进程启动方式](../backend/server/helpers.py)
