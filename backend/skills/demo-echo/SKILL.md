---
name: demo-echo
description: 回显测试文本和当前空间标识，用于检查技能脚本的 JSON 输入输出及工作台的空间参数传递。
---

# 验证技能脚本调用

在技能目录运行 `python -X utf8 scripts/echo.py`，将 `{"text":"hello"}` 作为 UTF-8 JSON 写入标准输入。

确认标准输出中的 `success` 为 `true`，`echo` 与输入文本一致。工作台会传入环境变量 `X_SPACE_KEY`，脚本将其原样放在 `space` 字段。独立运行且未设置该变量时，`space` 为 `__default__`。
