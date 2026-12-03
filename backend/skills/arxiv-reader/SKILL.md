---
name: arxiv-reader
description: 根据 arXiv ID、论文链接或关键词查找论文，返回作者、摘要、版本和 PDF 链接。适用于核对题录、定位论文和准备精读材料。
---

# 查找 arXiv 论文

在技能目录运行 `python -X utf8 scripts/fetch_arxiv.py`。脚本只使用 Python 标准库，需要访问 arXiv API。从标准输入传入一个 UTF-8 JSON 对象，从标准输出读取结果。

- 已知论文时传入 `{"arxiv_id":"1706.03762v2"}`。也可以提供 arXiv 摘要页或 PDF 链接。
- 按主题或标题查找时传入 `{"query":"attention is all you need","max_results":3}`。默认返回 3 篇，最多 20 篇。同时提供两种条件时优先按 ID 查询。

检查 `success` 和 `count` 后，从 `papers` 取出标题、作者、`versioned_id`、`published`、`summary`、`url` 或 `pdf_url`。引用时附上论文链接，比较不同修订稿时保留版本号。摘要可用于筛选相关论文。核实实验数值、表格或原文引句时，打开对应版本的全文。
