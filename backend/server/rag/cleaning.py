"""Conservative document cleaning; preserve page/character coordinates."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

CLEANING_VERSION = "clean-v1"
_PROMO = re.compile(
    r"^(?:配套视频教程\s*[:：]|欢迎.{0,30}(?:选购|购买).{0,30}纸质版|"
    r"(?:扫码|扫描二维码).{0,20}(?:关注|购买|领取)|"
    r"(?:关注公众号|购买纸质版|欢迎购买)\s*[:：])"
)
_DECORATION = re.compile(r"^[\s→←↔_]+$")
_URL = re.compile(r"^https?://\S+$", re.I)


def _lines(text: str):
    offset = 0
    result = []
    for line in text.splitlines(keepends=True):
        result.append((offset, offset + len(line), line.rstrip("\r\n")))
        offset += len(line)
    return result


def _protected_lines(text: str) -> set[int]:
    """Leave fenced, indented and inline code unchanged."""
    protected = set()
    fence = None
    for index, (_, _, line) in enumerate(_lines(text)):
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence:
            protected.add(index)
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
        elif marker:
            fence = marker[1]
            protected.add(index)
        elif line.startswith(("    ", "\t")) or "`" in line:
            protected.add(index)
    return protected


def _marked_lines(text: str) -> dict[int, str]:
    lines = _lines(text)
    protected = _protected_lines(text)
    marked = {}
    for index, (_, _, line) in enumerate(lines):
        value = line.strip()
        if index not in protected and len(value) <= 300 and _PROMO.search(value):
            marked[index] = "推广/配套教程提示"
            # Only absorb adjacent decoration and a URL attached to this prompt.
            for neighbor in (index - 1, index + 1, index + 2):
                if 0 <= neighbor < len(lines) and neighbor not in protected:
                    adjacent = lines[neighbor][2].strip()
                    if adjacent and _DECORATION.fullmatch(adjacent):
                        marked[neighbor] = "推广提示装饰"
                    elif neighbor == index + 1 and _URL.fullmatch(adjacent):
                        marked[neighbor] = "推广提示链接"
    return marked


def clean_text(text: str) -> dict[str, Any]:
    """Clean known promotional lines in a chunk, retaining ordinary URLs/code."""
    marked = _marked_lines(text)
    lines = _lines(text)
    removed = [{"text": lines[i][2], "reason": reason}
               for i, reason in sorted(marked.items())]
    if not removed:
        return {"content": text, "removedLines": []}
    parts, ranges, position = [], [], 0
    for i, (start, _, line) in enumerate(lines):
        if i in marked:
            continue
        if parts:
            position += 1  # Normalized separator, not an original text range.
        parts.append(line)
        ranges.append((start, start + len(line), position, position + len(line)))
        position += len(line)
    content = "\n".join(parts)
    left, right = len(content) - len(content.lstrip()), len(content.rstrip())
    retained = []
    for old_start, _, start, end in ranges:
        lo, hi = max(left, start), min(right, end)
        if hi > lo:
            retained.append((old_start + lo - start, old_start + hi - start,
                             lo - left, hi - left))
    return {"content": content.strip(), "removedLines": removed, "retainedRanges": retained}


def clean_pages(page_texts: list[tuple[int, str]], *, clean_margins: bool = True) -> dict[str, Any]:
    """Mask confirmed repeated page margins and promotions without shifting offsets."""
    edges = []
    frequency = Counter()
    for _, text in page_texts:
        if not clean_margins:
            edges.append({})
            continue
        lines = _lines(text)
        nonblank = [i for i, (_, _, line) in enumerate(lines) if line.strip()]
        candidates = {}
        protected = _protected_lines(text)
        for i in nonblank[:2] + nonblank[-2:]:
            value = lines[i][2].strip()
            # Short marginal labels only; exclude sentences, equations and headings.
            if (i not in protected and 0 < len(value) <= 80 and not re.search(r"[。！？.!?=∑∫]", value)
                    and not re.match(r"^(?:#|第.{1,12}[章节]|\d+[.、]\s*\S)", value)):
                candidates[i] = re.sub(r"\d+", "#", value)
        frequency.update(set(candidates.values()))
        edges.append(candidates)
    minimum = max(3, math.ceil(len(page_texts) * 0.6))
    repeated = {key for key, count in frequency.items() if count >= minimum}
    output, removed = [], []
    kept_labels = set()
    for (page, text), candidates in zip(page_texts, edges):
        lines = _lines(text)
        marked = _marked_lines(text)
        for i, key in candidates.items():
            if key in repeated:
                # Keep the first non-numeric label in case it is a chapter title.
                if key not in kept_labels and re.search(r"[^#\s\-–—]", key):
                    kept_labels.add(key)
                else:
                    marked.setdefault(i, "多页重复页边文本")
        chars = list(text)
        for i, reason in sorted(marked.items()):
            start, end, line = lines[i]
            removed.append({"page": page, "charStart": start, "charEnd": end,
                            "text": line, "reason": reason})
            for at in range(start, end):
                if chars[at] not in "\r\n":
                    chars[at] = " "
        output.append((page, "".join(chars)))
    return {"pages": output, "removedCount": len(removed), "removedLines": removed[:100],
            "version": CLEANING_VERSION}
