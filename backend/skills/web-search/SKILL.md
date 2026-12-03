---
name: web-search
description: 按关键词搜索公开网页或读取指定网页正文。适用于查找近期资讯、技术文档和需要附来源链接的公开事实。
---

# 检索公开网页

在技能目录运行 `python -X utf8 scripts/web_search.py`。脚本只使用 Python 标准库，需要网络连接。将一个 UTF-8 JSON 对象传给标准输入，从标准输出读取结果。

- 按关键词检索时传入 `{"query":"Python 3.12 release notes","max_results":5}`。默认返回 5 条，最多 10 条。引用 `results` 中对应的标题和 `url`，`published` 可能为空。
- 读取指定页面时传入 `{"url":"https://docs.python.org/3.12/whatsnew/3.12.html"}`。指定 `url` 时优先抓取该页。使用返回的 `content` 和最终 `url` 核实来源，`links` 含最多 20 个出站链接。

默认先用 DuckDuckGo。可以用 `WEB_SEARCH_PROVIDER` 指定首选来源。配置 `BOCHA_API_KEY` 后也可用 Bocha，Wikipedia 作为百科来源兜底。时间过滤 `freshness` 的取值为 `day`、`week`、`month`、`year`，仅 Bocha 支持。

检查 `success`。结果中的 `uncertainty` 记录正文过少等证据缺口，`warnings` 说明来源降级、截断或被忽略的参数，`attempts` 可用于诊断失败。引用受限时，在回答中交代对应的覆盖范围。
