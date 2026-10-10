"""Conservative PDF paragraph reconstruction with explicit source mappings.

Offsets in sourceSpans refer to the original page's get_text("text"), while
textStart/textEnd refer to the stored chunk. Bounding boxes use unrotated PDF
coordinates (points); synthetic paragraph separators have no source position.
"""
from __future__ import annotations

from bisect import bisect_left
import re
import statistics
import unicodedata
from typing import Any

from .layout import VERSION as LAYOUT_VERSION, analyze_layout, continues_page, union, visual_boxes

VERSION = "paragraph-source-v3"


def _key(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text) if not c.isspace())


def _prose(line: dict, *, continuation: bool = False) -> bool:
    text = line["text"]
    dx, dy = line.get("dir", (1, 0))
    # OCR text can have a tiny rotation even when the page reads horizontally.
    if line.get("heading") or dx < .999 or abs(dy) > .025:
        return False
    if re.match(r"^(?:\(?\d+[.)]\s|[•●▪*-]\s|第.{1,12}[章节]|\d+(?:\.\d+)+\s)", text):
        return False
    cjk_count = len(re.findall(r"[\u3400-\u9fff]", text))
    if re.search(r"\S[ \t]{2,}\S", text):
        return False
    # Chinese prose often embeds inequalities; keep standalone formulas separate.
    if cjk_count < 10 and re.search(r"[=∑∫√Σ|]|\b\w+\s*[=<>]", text):
        return False
    latin_count = len(re.findall(r"[A-Za-z]", text))
    if cjk_count >= 10 or latin_count >= 25:
        return True
    # Short final lines are common; require terminal punctuation so a short,
    # same-size heading such as "References" is not mistaken for a continuation.
    return (continuation and bool(re.search(r"[.。！？!?;；:：)）]$", text))
            and (cjk_count >= 1 or latin_count >= 4))


def _joins(previous: dict, line: dict) -> bool:
    if previous.get("column", 0) != line.get("column", 0):
        return False
    if (not previous["bbox"] or not line["bbox"]
            or not _prose(previous) or not _prose(line, continuation=True)):
        return False
    old, box, size = previous["bbox"], line["bbox"], line["size"]
    if size <= 0 or abs(size - previous["size"]) >= 1:
        return False
    cross_block = previous["block"] != line["block"]
    if cross_block and not (previous.get("flowRight") and line.get("flowRight")):
        return False
    # The first Chinese line commonly has a two-character indent. Returning
    # to the body margin continues it; a new positive indent starts a paragraph.
    delta = box[0] - old[0]
    aligned = abs(delta) < size * 1.25 or -2.5 * size <= delta <= 0
    if not (aligned
            and .35 * size < box[1] - old[1] < 1.9 * size
            and old[2] - old[0] >= previous["blockWidth"] * .8):
        return False
    # Keep established joins inside a native block. A wide figure caption
    # elsewhere on the page must not redefine the width of an ordinary column.
    if not cross_block:
        return True
    right = max(previous["flowRight"], line["flowRight"])
    width = right - min(old[0], box[0])
    return old[2] >= right - max(2 * size, .15 * width)


def _separator(previous: str, text: str) -> str:
    # Keep visible hyphens: removing them ambiguously changes compound words.
    if previous.endswith(("-", "\u00ad")) or re.search(r"[\u3400-\u9fff]$", previous) or re.match(r"[\u3400-\u9fff]", text):
        return ""
    return " "


def read_pdf_page(page) -> dict[str, Any]:
    """Read once through a TextPage; retain native block/line reading order."""
    import pymupdf
    text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
    raw = text_page.extractText()
    data = text_page.extractDICT()
    label = page.get_label() or None
    lines, cursor = [], 0
    for block_no, block in enumerate(data["blocks"]):
        if block.get("type") != 0:
            continue
        block_lines = block.get("lines", [])
        width = max((l["bbox"][2] - l["bbox"][0] for l in block_lines), default=0)
        for entry in block_lines:
            spans = entry.get("spans", [])
            original = "".join(s["text"] for s in spans)
            text = original.strip()
            if not text:
                continue
            found = raw.find(original, cursor)
            if found < 0:
                found = raw.find(text, cursor)
                original = text
            start = found + len(original) - len(original.lstrip()) if found >= 0 else None
            end = start + len(text) if start is not None else None
            if found >= 0:
                cursor = found + len(original)
            lines.append({
                "text": text, "rawStart": start, "rawEnd": end,
                "bbox": [float(v) for v in entry["bbox"]], "block": block_no,
                "size": statistics.median(s["size"] for s in spans) if spans else 0,
                "blockWidth": width, "dir": tuple(entry.get("dir", (1, 0))),
            })
    # If the dictionaries cannot be aligned, preserve raw text rather than
    # silently dropping or duplicating content during reconstruction.
    if any(l["rawStart"] is None for l in lines) or _key(raw) != _key("".join(l["text"] for l in lines)):
        # Some PDFs expose combining/formula glyphs only in plain text. Keep
        # that text verbatim; use a box only for a line we can actually align.
        known, lines, offset = lines, [], 0
        for index, original in enumerate(raw.splitlines(keepends=True)):
            value = original.strip()
            start = offset + len(original) - len(original.lstrip())
            end = start + len(value)
            aligned = [l for l in known if l["rawStart"] is not None
                       and start <= l["rawStart"] and l["rawEnd"] <= end]
            if value:
                boxes = [l["bbox"] for l in aligned]
                box = ([min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None)
                lines.append({"text": value, "rawStart": start, "rawEnd": end,
                              "bbox": box, "block": -index - 1,
                              "size": statistics.median(l["size"] for l in aligned) if aligned else 0,
                              "blockWidth": box[2] - box[0] if box else 0,
                              "dir": aligned[0]["dir"] if aligned else (1, 0)})
            offset += len(original)
    # A PDF block is a drawing object, not necessarily a paragraph. Estimate
    # the right edge of each prose flow from nearby aligned lines of the same
    # size, without changing native order or granting geometry to raw fallbacks.
    prose = [line for line in lines if line["bbox"] and line["size"] > 0 and _prose(line)]
    for line in lines:
        if not (line["bbox"] and line["size"] > 0 and _prose(line, continuation=True)):
            continue
        box, size = line["bbox"], line["size"]
        line["flowRight"] = max((other["bbox"][2] for other in prose
            if abs(other["size"] - size) < 1
            and abs(other["bbox"][0] - box[0]) <= 2.5 * size), default=box[2])
    return {"page": page.number + 1, "raw": raw, "lines": lines, "pageLabel": label,
            "visualBoxes": visual_boxes(page, lines),
            "pageWidth": float(page.cropbox.width), "pageHeight": float(page.cropbox.height),
            "rotation": page.rotation}


def _same_heading_line(previous: dict, line: dict) -> bool:
    old, box, size = previous["bbox"], line["bbox"], line["size"]
    return bool(old and box and size > 0 and previous.get("heading") and line.get("heading")
                and previous["block"] == line["block"]
                and abs(previous["size"] - size) < 1
                and abs(old[1] - box[1]) < .4 * size
                and 0 <= box[0] - old[2] <= 2.5 * size)


def _outline_anchors(records: list[dict], outline: list) -> dict[int, list[dict]]:
    result: dict[int, list[dict]] = {}
    by_page = {r["page"]: r for r in records}
    for level, title, page_no, *_ in outline:
        if page_no not in by_page or not str(title).strip():
            continue
        record = by_page[page_no]
        key = _key(str(title))
        match = next((l for l in record["lines"] if _key(l["text"]) == key), None)
        if match is None:
            position = record["raw"].find(str(title))
        else:
            match["heading"] = True
            position = match["rawStart"]
            index = record["lines"].index(match)
            if index:
                prefix = record["lines"][index - 1]
                if (re.fullmatch(r"(?:\d+(?:\.\d+)*|第[一二三四五六七八九十百零〇0-9]+章)", _key(prefix["text"]))
                        and _same_heading_line({**prefix, "heading": True}, match)):
                    prefix["heading"] = True
                    position = prefix["rawStart"]
        result.setdefault(page_no, []).append({
            "rawStart": max(0, position), "level": max(1, int(level)),
            "title": str(title).strip(),
            "source": "pdf-outline" if position >= 0 else "pdf-outline-page",
        })
    return result


def _heading_level(text: str) -> int | None:
    if re.match(r"^第[一二三四五六七八九十百零〇0-9]{1,12}章\s*\S", text):
        return 1
    normalized = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", text)
    match = re.match(r"^(\d+(?:\.\d+)*)[.、]?\s+\S", normalized)
    if match:
        return match[1].count(".") + 1
    return None


def reconstruct_pdf(records: list[dict], cleaned_pages: list[tuple[int, str]], outline: list,
                    *, clean_margins: bool = True) -> dict:
    """Reconstruct the body stream, followed by independently mapped regions."""
    anchors = _outline_anchors(records, outline)
    records, excluded = analyze_layout(records, clean_margins=clean_margins)
    parts, bounds, source_map, headings = [], [], [], []
    chunk_boundaries, regions, context_points = [], [], []
    position = 0
    previous_page_line, previous_record = None, None
    for record, (page_no, cleaned) in zip(records, cleaned_pages):
        lines = record["bodyLines"]
        live_lines = [l for l in lines if cleaned[l["rawStart"]:l["rawEnd"]].strip()]
        page_anchors = list(anchors.get(page_no, []))
        body_size = statistics.median(l["size"] for l in lines if _prose(l)) if any(_prose(l) for l in lines) else 0
        for line in lines:
            level = _heading_level(line["text"])
            if (level and len(line["text"]) <= 100 and not _prose(line)
                    and not re.search(r"[=∑∫√]", line["text"])
                    and not any(a["rawStart"] == line["rawStart"] for a in page_anchors)
                    and (line["text"].startswith("第") or (body_size > 0 and line["size"] >= body_size + (.15 if level > 1 else 1)))):
                line["heading"] = True
                page_anchors.append({"rawStart": line["rawStart"], "level": level,
                                     "title": line["text"], "source": "heading"})
        continuation = bool(previous_record and live_lines and continues_page(
            previous_page_line, live_lines[0], previous_record, record))
        if parts and not continuation:
            parts.append("\n\n")
            position += 2
        page_start = position
        if not continuation:
            chunk_boundaries.append(page_start)
        # Resolve anchors before geometry changes native object order.
        targets = {}
        for anchor in page_anchors:
            match = next((l for l in live_lines if l["rawStart"] <= anchor["rawStart"] < l["rawEnd"]), None)
            if match is None and anchor["source"] == "pdf-outline-page" and live_lines:
                match = live_lines[0]
            if match:
                targets.setdefault(match["rawStart"], []).append(anchor)
        previous = previous_page_line if continuation else None
        for line in lines:
            start, end = line["rawStart"], line["rawEnd"]
            value = cleaned[start:end]
            if not value.strip():
                previous = None
                continue
            for anchor in targets.get(start, []):
                headings.append({**anchor, "start": position})
                context_points.append({**anchor, "page": page_no,
                                       "y": line["bbox"][1] if line.get("bbox") else 0})
                previous = None
            if position == page_start:
                separator = _separator(previous["text"], value) if previous else ""
            elif previous and _same_heading_line(previous, line):
                separator = " "
            else:
                separator = _separator(previous["text"], value) if previous and _joins(previous, line) else "\n"
            parts.append(separator)
            position += len(separator)
            mapped = {k: record[k] for k in ("page", "pageLabel", "pageWidth", "pageHeight", "rotation")}
            source_map.append({**mapped, "start": position, "end": position + len(value),
                               "charStart": start, "charEnd": end, "bbox": line["bbox"],
                               "regionId": line.get("regionId"), "regionType": "body",
                               "layoutStatus": line.get("layoutStatus", "uncertain")})
            parts.append(value)
            position += len(value)
            previous = {**line, "text": value}
        if not record["lines"]:
            # A failed geometry read still preserves cleaned original text.
            parts.append(cleaned)
            offset = 0
            for original in cleaned.splitlines(keepends=True):
                value = original.strip()
                start = offset + len(original) - len(original.lstrip())
                if value:
                    source_map.append({"page": page_no, "pageLabel": record["pageLabel"],
                                       "start": position + start, "end": position + start + len(value),
                                       "charStart": start, "charEnd": start + len(value), "bbox": None,
                                       "regionId": f"unknown:{page_no}", "regionType": "unknown",
                                       "layoutStatus": "uncertain"})
                offset += len(original)
            for anchor in page_anchors:
                headings.append({**anchor, "start": position + min(anchor["rawStart"], len(cleaned))})
            position += len(cleaned)
        bounds.append((page_no, page_start, position))
        previous_page_line = previous if live_lines else None
        previous_record = record
    # Non-body regions have hard boundaries; they never interrupt body prose.
    chunk_boundaries.append(position)
    for record, (_, cleaned) in zip(records, cleaned_pages):
        for region in record["regions"]:
            selected = [l for l in region["lines"] if cleaned[l["rawStart"]:l["rawEnd"]].strip()]
            if not selected:
                continue
            parts.append("\n\n")
            position += 2
            region_start = position
            chunk_boundaries.append(region_start)
            previous = None
            for line in selected:
                start, end = line["rawStart"], line["rawEnd"]
                value = cleaned[start:end]
                same_row = bool(previous and previous.get("bbox") and line.get("bbox")
                                and abs(previous["bbox"][1] - line["bbox"][1]) < max(1, line["size"] * .5))
                vertical = bool(previous and len(previous["text"]) == len(value) == 1
                                and abs(previous["bbox"][0] - line["bbox"][0]) < max(1, line["size"])
                                and 0 < line["bbox"][1] - previous["bbox"][1] < 2 * max(1, line["size"]))
                separator = "" if previous is None or vertical else " " if same_row else (
                    _separator(previous["text"], value) if _joins(previous, line) else "\n")
                parts.append(separator)
                position += len(separator)
                mapped = {k: record[k] for k in ("page", "pageLabel", "pageWidth", "pageHeight", "rotation")}
                source_map.append({**mapped, "start": position, "end": position + len(value),
                                   "charStart": start, "charEnd": end, "bbox": line["bbox"],
                                   "regionId": region["regionId"], "regionType": region["chunkType"],
                                   "layoutStatus": region["layoutStatus"]})
                parts.append(value)
                position += len(value)
                previous = {**line, "text": value}
            stack = []
            for heading in sorted(context_points, key=lambda h: (h["page"], h["y"])):
                if (heading["page"] > record["page"] or
                    heading["page"] == record["page"] and heading["y"] > region["bbox"][1]):
                    continue
                while stack and stack[-1]["level"] >= heading["level"]:
                    stack.pop()
                stack.append(heading)
            regions.append({**{k: v for k, v in region.items() if k not in ("lines", "bbox")},
                            "start": region_start, "end": position,
                            "regionBoxes": [{**mapped, "bbox": region["bbox"]}],
                            "sectionPath": [h["title"] for h in stack],
                            "sectionSource": stack[-1]["source"] if stack else None,
                            "textWarnings": ["isolated-figure-glyphs"] if region["chunkType"] == "figure" and any(len(l["text"]) == 1 for l in selected) else []})
            chunk_boundaries.append(position)
    return {"full_text": "".join(parts), "page_boundaries": bounds,
            "provenance": {"version": VERSION, "layoutVersion": LAYOUT_VERSION,
                           "sourceMap": source_map, "headings": headings,
                           "chunkBoundaries": sorted(set(chunk_boundaries)),
                           "layoutRegions": regions, "excludedRegions": excluded}}


def text_provenance(text: str, *, markdown: bool) -> dict:
    headings, fence = [], None
    offset = 0
    for line in text.splitlines(keepends=True):
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                fence = None
        elif marker:
            fence = marker[1]
        elif markdown:
            match = re.match(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$", line.rstrip("\r\n"))
            if match:
                headings.append({"start": offset, "level": len(match[1]), "title": match[2],
                                 "source": "markdown"})
        offset += len(line)
    return {"version": VERSION, "headings": headings,
            "sourceMap": [{"page": 1, "pageLabel": None, "bbox": None,
                           "start": 0, "end": len(text), "charStart": 0, "charEnd": len(text)}]}


def chunk_provenance(data: dict | None, start: int, end: int, *, prefix_length: int = 0) -> dict | None:
    if not data:
        return None
    stack, source = [], None
    for heading in data["headings"]:
        if heading["start"] > start:
            break
        while stack and stack[-1]["level"] >= heading["level"]:
            stack.pop()
        stack.append(heading)
        source = heading["source"]
    spans = []
    mapping = data["sourceMap"]
    # Source maps are ordered, so avoid scanning a whole book for every chunk.
    if "_sourceEnds" not in data:
        data["_sourceEnds"] = [m["end"] for m in mapping]
    index = bisect_left(data["_sourceEnds"], start + 1)
    for at in range(index, len(mapping)):
        item = mapping[at]
        if item["start"] >= end:
            break
        lo, hi = max(start, item["start"]), min(end, item["end"])
        if hi <= lo:
            continue
        spans.append({
            **{k: v for k, v in item.items() if k not in ("start", "end")},
            "charStart": item["charStart"] + lo - item["start"],
            "charEnd": item["charStart"] + hi - item["start"],
            "textStart": lo - start + prefix_length, "textEnd": hi - start + prefix_length,
        })
    result = {"version": data["version"], "sectionPath": [h["title"] for h in stack],
            "sectionSource": source, "offsetBasis": "original-page-text", "sourceSpans": spans}
    if "layoutVersion" in data:
        result["layoutVersion"] = data["layoutVersion"]
        regions = data["layoutRegions"]
        if "_regionEnds" not in data:
            data["_regionEnds"] = [r["end"] for r in regions]
        index = bisect_left(data["_regionEnds"], start + 1)
        region = regions[index] if index < len(regions) and regions[index]["start"] < end else None
        if region:
            result.update({k: v for k, v in region.items() if k not in ("start", "end")})
        else:
            boxes = {}
            for span in spans:
                if span.get("bbox"):
                    key = (span["page"], span.get("regionId"))
                    boxes.setdefault(key, []).append(span["bbox"])
            result.update(chunkType="body" if spans and all(s.get("regionType") == "body" for s in spans) else "unknown",
                          layoutStatus="confirmed" if spans and all(s.get("layoutStatus") == "confirmed" for s in spans) else "uncertain",
                          regionIds=list(dict.fromkeys(s.get("regionId") for s in spans if s.get("regionId"))),
                          regionBoxes=[{**{k: v for k, v in next(s for s in spans if s["page"] == page).items()
                                          if k in ("page", "pageLabel", "pageWidth", "pageHeight", "rotation")},
                                        "bbox": union(value)} for (page, _), value in boxes.items()])
        pages = {s["page"] for s in spans}
        result["excludedRegions"] = [r for r in data["excludedRegions"] if r["page"] in pages]
    return result


def remap_cleaned_provenance(metadata: dict | None, retained_ranges: list) -> dict | None:
    """Keep original-page offsets exact when retrieval removes legacy noise."""
    if not metadata or not metadata.get("sourceSpans"):
        return metadata
    spans = []
    for span in metadata["sourceSpans"]:
        for old_start, old_end, new_start, _ in retained_ranges:
            lo, hi = max(span["textStart"], old_start), min(span["textEnd"], old_end)
            if hi > lo:
                spans.append({**span,
                    "charStart": span["charStart"] + lo - span["textStart"],
                    "charEnd": span["charStart"] + hi - span["textStart"],
                    "textStart": new_start + lo - old_start,
                    "textEnd": new_start + hi - old_start})
    return {**metadata, "sourceSpans": sorted(spans, key=lambda s: s["textStart"])}


def source_label(hit: dict) -> str:
    provenance = hit.get("provenance") or {}
    sections = provenance.get("sectionPath") or []
    page = str(hit.get("pageStart") or 1)
    if hit.get("pageEnd") and hit["pageEnd"] != hit.get("pageStart"):
        page += "-" + str(hit["pageEnd"])
    parts = [hit.get("title") or hit.get("fileName") or ""]
    parts.extend(sections)
    parts.append(("PDF 第" if hit.get("fileType") == "pdf" else "文本第") + page + "页")
    labels = list(dict.fromkeys(s["pageLabel"] for s in provenance.get("sourceSpans", []) if s.get("pageLabel")))
    if labels:
        parts.append("PDF 页标签 " + "-".join(labels))
    return " > ".join(parts)
