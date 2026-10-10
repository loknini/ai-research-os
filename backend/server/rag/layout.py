"""Geometry based PDF region analysis. Original text and offsets stay immutable."""
from __future__ import annotations

from collections import Counter, defaultdict
import re
import unicodedata

VERSION = "layout-v1"
_CAPTION = re.compile(r"^(?:图|圖|Figure|Fig\.?)\s*[A-Za-z]?\d+(?:\s*[.\-]\s*\d+)*(?=\s|[:：、.]|[^\x00-\x7f]|$)", re.I)
_FORMULA = re.compile(r"[=∑∫√Σ]|\b\w+\s*[<>]")


def union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _long(text):
    return len(re.findall(r"[\u3400-\u9fff]", text)) >= 10 or len(re.findall(r"[A-Za-z]", text)) >= 25


def _caption_line(line, size):
    match = _CAPTION.match(line["text"])
    if not match:
        return False
    tail = line["text"][match.end():].lstrip()
    explicit = tail.startswith((":", "：")) or (line["text"].startswith(("图", "圖"))
        and len(line["text"]) < 100 and not re.search(r"[。！？]", line["text"]))
    return explicit or not size or line.get("size", 0) < size - .25 or not _long(line["text"])


def _body_size(lines):
    sizes = Counter()
    for line in lines:
        if line.get("size", 0) > 0 and _long(line["text"]) and not _CAPTION.match(line["text"]):
            sizes[round(line["size"] * 2) / 2] += len(line["text"])
    return sizes.most_common(1)[0][0] if sizes else 0


def visual_boxes(page, lines):
    """Read geometry only, without decoding/copying embedded image bytes."""
    if not any(_CAPTION.match(line["text"]) for line in lines):
        return []
    width, height = page.cropbox.width, page.cropbox.height
    boxes = []
    try:
        for info in page.get_image_info():
            box = list(info["bbox"])
            if ((box[2] - box[0]) * (box[3] - box[1]) < .7 * width * height
                    and box[2] - box[0] > 8 and box[3] - box[1] > 8):
                boxes.append(box)
    except (AttributeError, RuntimeError, ValueError):
        pass
    # Captions limit the extra vector extraction to candidate figure pages.
    try:
        for drawing in page.get_drawings():
            box = list(drawing["rect"])
            if (8 < box[2] - box[0] < .95 * width and 8 < box[3] - box[1] < .8 * height):
                boxes.append(box)
    except (AttributeError, RuntimeError, ValueError):
        pass
    return boxes


def _columns(lines, size, width):
    candidates = [l for l in lines if l.get("bbox") and not l.get("heading")
                  and abs(l.get("size", 0) - size) < 1 and _long(l["text"])
                  and l["bbox"][2] - l["bbox"][0] >= width * .18
                  and not _CAPTION.match(l["text"])] if size else []
    # Full-width captions/prose must not bridge two otherwise distinct columns.
    narrow = [l for l in candidates if l["bbox"][2] - l["bbox"][0] < width * .6]
    if (len(narrow) >= 4 and max(l["bbox"][0] for l in narrow) - min(l["bbox"][0] for l in narrow) > width * .25):
        left = min(l["bbox"][0] for l in narrow)
        if sum(l["bbox"][0] < left + width * .15 for l in narrow) >= 2 and sum(l["bbox"][0] > left + width * .25 for l in narrow) >= 2:
            candidates = narrow
    groups = []
    for line in sorted(candidates, key=lambda l: l["bbox"][0]):
        if not groups or line["bbox"][0] - groups[-1][0]["bbox"][0] > 2.75 * size:
            groups.append([])
        groups[-1].append(line)
    if not groups:
        return []
    largest = max(sum(len(l["text"]) for l in g) for g in groups)
    groups = [g for g in groups if sum(len(l["text"]) for l in g) >= largest * .12]
    columns = [union([l["bbox"] for l in g]) for g in groups]
    # Indents and spanning prose are not independent columns.
    merged = []
    for box in columns:
        if merged and box[0] < merged[-1][2] - size:
            merged[-1] = union([merged[-1], box])
        else:
            merged.append(box)
    return merged


def _rows(lines):
    rows = []
    for line in sorted(lines, key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2):
        middle = (line["bbox"][1] + line["bbox"][3]) / 2
        if not rows or abs(middle - rows[-1][0]) > max(1, line.get("size", 0) * .4):
            rows.append((middle, []))
        rows[-1][1].append(line)
    return [line for _, row in rows for line in sorted(row, key=lambda l: l["bbox"][0])]


def _order(lines, columns):
    if any(not l.get("bbox") for l in lines) or len(columns) < 2:
        return _rows(lines) if lines and all(l.get("bbox") for l in lines) else lines
    # Wide headings separate vertical bands; each band is read column by column.
    spanning = [l for l in lines if sum(
        max(0, min(l["bbox"][2], c[2]) - max(l["bbox"][0], c[0])) > (c[2] - c[0]) * .25
        for c in columns) > 1]
    out, remaining = [], [l for l in lines if l not in spanning]
    for anchor in _rows(spanning) + [None]:
        band = [l for l in remaining if anchor is None or l["bbox"][1] < anchor["bbox"][1]]
        remaining = [l for l in remaining if l not in band]
        for col in range(len(columns)):
            out.extend(_rows([l for l in band if l["column"] == col]))
        if anchor is not None:
            out.append(anchor)
    return out


def _margin_key(line):
    value = unicodedata.normalize("NFKC", line["text"])
    return re.sub(r"\d+", "#", re.sub(r"\s+", "", value))


def _margin_candidates(record, size):
    height = record["pageHeight"]
    for line in record["lines"]:
        box = line.get("bbox")
        if (not box or not height or len(line["text"]) > 90 or line.get("heading")
                or (size and line.get("size", 0) > size + .5)
                or re.search(r"[。！？!?=∑∫]", line["text"])):
            continue
        middle = (box[1] + box[3]) / 2 / height
        if middle < .075 or middle > .94:
            yield line, "header" if middle < .075 else "footer", middle


def _figures(record, columns, size):
    lines = record["lines"]
    captions = [l for l in lines if l.get("bbox") and l["kind"] == "body" and _caption_line(l, size)]
    regions = []
    for caption in sorted(captions, key=lambda l: l["bbox"][1]):
        if caption["kind"] != "body":
            continue
        box = caption["bbox"]
        font = caption.get("size", 0) or size or 10
        center = (box[0] + box[2]) / 2
        column = min(columns, key=lambda c: abs((c[0] + c[2]) / 2 - center)) if columns else [0, 0, record["pageWidth"], record["pageHeight"]]
        if sum(max(0, min(box[2], c[2]) - max(box[0], c[0])) > (c[2] - c[0]) * .25 for c in columns) > 1:
            column = union(columns)
        caption_lines = [caption]
        # Split PDF objects on the same caption line, e.g. "图2.1" and its title.
        for line in lines:
            other = line.get("bbox")
            label_only = not caption["text"][_CAPTION.match(caption["text"]).end():].strip(" :：.、")
            if (label_only and line is not caption and line["kind"] == "body" and other
                    and abs(other[1] - box[1]) < .5 * font
                    and abs(line.get("size", 0) - font) < 1
                    and box[0] - 2 * font <= other[0] <= box[2] + 3 * font):
                caption_lines.append(line)
        # Multi-line small-font captions stay with their figure. Never take a
        # same-row paragraph from the other column, or normal-size body text.
        if size and (font < size - .25 or caption["text"][_CAPTION.match(caption["text"]).end():].lstrip().startswith((":", "："))):
            for line in sorted(lines, key=lambda l: l["bbox"][1] if l.get("bbox") else float("inf")):
                other = line.get("bbox")
                bottom = max(l["bbox"][3] for l in caption_lines)
                if (line not in caption_lines and line["kind"] == "body" and other
                        and 0 <= other[1] - bottom < font
                        and abs(line.get("size", 0) - font) < .25
                        and abs(other[0] - box[0]) < 1.5 * font
                        and other[2] <= column[2] + font
                        and not _CAPTION.match(line["text"])):
                    caption_lines.append(line)
        caption_box = union([l["bbox"] for l in caption_lines])
        # A long normal-size prose line acts as a barrier to region expansion.
        barriers = [l for l in lines if l.get("bbox") and l not in caption_lines
                    and l["kind"] == "body" and (_CAPTION.match(l["text"]) or
                    _long(l["text"]) and size and l.get("size", 0) >= size - .5)
                    and l["bbox"][0] < column[2] and l["bbox"][2] > column[0]]
        above = max((l["bbox"][3] for l in barriers if l["bbox"][3] < caption_box[1]), default=0)
        below = min((l["bbox"][1] for l in barriers if l["bbox"][1] > caption_box[3]), default=record["pageHeight"] * .94)
        above = max(above + font * .3, caption_box[1] - record["pageHeight"] * .4)
        below = min(below - font * .3, caption_box[3] + record["pageHeight"] * .4)
        visuals = [v for v in record.get("visualBoxes", []) if v[0] < column[2] and v[2] > column[0]]
        before = [v for v in visuals if above <= v[1] and v[3] <= caption_box[1] + font]
        after = [v for v in visuals if caption_box[3] - font <= v[1] and v[3] <= below]
        graphics = before or after
        selected = list(caption_lines)
        status = "confirmed" if graphics else "uncertain"
        if graphics:
            visual = union(graphics)
            lo, hi = min(visual[1], caption_box[1]) - font, max(visual[3], caption_box[3]) + font
            for line in lines:
                other = line.get("bbox")
                if (line not in selected and line["kind"] == "body" and other
                        and lo <= (other[1] + other[3]) / 2 <= hi
                        and column[0] - font <= other[0] and other[2] <= column[2] + font
                        and line not in barriers):
                    selected.append(line)
        region_id = f"figure:{record['page']}:{len(regions)}"
        for line in selected:
            line.update(kind="figure", regionId=region_id, layoutStatus=status)
        # Keep the caption first for retrieval, then read labels in local columns.
        labels = [l for l in selected if l not in caption_lines]
        vertical_groups = []
        for line in sorted((l for l in labels if len(l["text"]) == 1), key=lambda l: (l["bbox"][0], l["bbox"][1])):
            if (not vertical_groups or abs(line["bbox"][0] - vertical_groups[-1][-1]["bbox"][0]) >= font
                    or not 0 < line["bbox"][1] - vertical_groups[-1][-1]["bbox"][1] < 2 * font):
                vertical_groups.append([])
            vertical_groups[-1].append(line)
        vertical_groups = [g for g in vertical_groups if len(g) > 1]
        labels = [l for l in labels if not any(l in g for g in vertical_groups)]
        groups = []
        for line in sorted(labels, key=lambda l: l["bbox"][0]):
            if not groups or line["bbox"][0] - groups[-1][0]["bbox"][0] > 6 * font:
                groups.append([])
            groups[-1].append(line)
        groups = sorted(groups + vertical_groups, key=lambda g: min(l["bbox"][0] for l in g))
        ordered = _rows(caption_lines) + [l for g in groups for l in _rows(g)]
        regions.append({"regionId": region_id, "chunkType": "figure", "layoutStatus": status,
                        "caption": " ".join(l["text"] for l in _rows(caption_lines)),
                        "bbox": union([l["bbox"] for l in selected] + graphics), "lines": ordered})
    return regions


def analyze_layout(records, *, clean_margins=True):
    """Assign each line exactly once; ambiguous evidence never deletes text."""
    sizes = {r["page"]: _body_size(r["lines"]) for r in records}
    candidates = {r["page"]: list(_margin_candidates(r, sizes[r["page"]])) for r in records}
    repeated = defaultdict(list)
    for record in records:
        for line, kind, y in candidates[record["page"]]:
            repeated[(_margin_key(line), kind)].append((record["page"], y))
    result, excluded = [], []
    for original in records:
        record = {**original, "lines": [{**l, "kind": "body", "layoutStatus": "confirmed" if l.get("bbox") else "uncertain"} for l in original["lines"]]}
        size = sizes[record["page"]]
        if clean_margins:
            for line, kind, y in _margin_candidates(record, size):
                matches = {p for p, other in repeated[(_margin_key(line), kind)] if abs(p - record["page"]) <= 8 and abs(y - other) < .015}
                # A small chapter label opposite a page number is also strong evidence.
                paired = any(re.fullmatch(r"\d+", l["text"].strip()) and abs(other - y) < .015
                             for l, other_kind, other in candidates[record["page"]] if other_kind == kind)
                chapter = bool(re.match(r"^(?:第.{1,12}章|\d+(?:\s*\.\s*\d+)+\s*\S)", line["text"]))
                numeric = bool(re.fullmatch(r"\d+", line["text"].strip()))
                paired_label = numeric and any(not re.fullmatch(r"\d+", l["text"].strip()) and abs(other - y) < .015
                    and l.get("size", 0) < size for l, other_kind, other in candidates[record["page"]] if other_kind == kind)
                if len(matches) >= 2 or (paired and chapter and size and line["size"] < size) or paired_label:
                    line["kind"] = kind
                    excluded.append({"page": record["page"], "kind": kind, "text": line["text"],
                                     "charStart": line["rawStart"], "charEnd": line["rawEnd"], "bbox": line["bbox"],
                                     "reason": "repeated-position" if len(matches) >= 2 else "chapter-and-page-number"})
        columns = _columns([l for l in record["lines"] if l["kind"] == "body"], size, record["pageWidth"])
        regions = _figures(record, columns, size)
        # Small margin notes outside the established prose columns stay separate.
        asides = []
        for line in record["lines"]:
            if line["kind"] != "body":
                continue
            box = line.get("bbox")
            if box and columns:
                col = min(range(len(columns)), key=lambda i: abs((box[0] + box[2] - columns[i][0] - columns[i][2]) / 2))
                outside = box[2] < columns[0][0] - size or box[0] > columns[-1][2] + size
                if outside and line.get("size", 0) < size - .5 and not line.get("heading"):
                    line["kind"] = "aside"
                    asides.append(line)
                    continue
                line["column"] = col
                line["columnCount"] = len(columns)
                line["columnBox"] = columns[col]
                if line.get("size", 0) > 0:
                    line["flowRight"] = columns[col][2]
            else:
                line["column"] = 0
                line["columnCount"] = 1
            line["regionId"] = f"body:{record['page']}:{line['column']}"
        for side in ("left", "right"):
            group = [l for l in asides if (l["bbox"][2] < columns[0][0]) == (side == "left")]
            if group:
                region_id = f"aside:{record['page']}:{side}"
                for line in group:
                    line.update(regionId=region_id, layoutStatus="confirmed")
                regions.append({"regionId": region_id, "chunkType": "aside", "layoutStatus": "confirmed",
                                "bbox": union([l["bbox"] for l in group]), "lines": _rows(group)})
        record["bodyLines"] = _order([l for l in record["lines"] if l["kind"] == "body"], columns)
        record["regions"] = regions
        result.append(record)
    return result, excluded


def continues_page(previous, line, old_record, record):
    """Require layout and sentence evidence; uncertainty creates a chunk boundary."""
    if not previous or not line or previous.get("heading") or line.get("heading"):
        return False
    old, new = previous.get("bbox"), line.get("bbox")
    size = previous.get("size", 0)
    col, new_col = previous.get("columnBox"), line.get("columnBox")
    if not (old and new and col and new_col and size > 0 and _long(previous["text"])):
        return False
    if (record["page"] != old_record["page"] + 1 or abs(size - line.get("size", 0)) >= 1
            or previous["columnCount"] != line["columnCount"]
            or previous["column"] != previous["columnCount"] - 1 or line["column"] != 0
            or old[3] < old_record["pageHeight"] * .65
            or new[0] - new_col[0] > 1.25 * size
            or old[2] < col[2] - 2 * size
            or abs((col[2] - col[0]) - (new_col[2] - new_col[0])) > 4 * size
            or re.search(r"[。！？!?;；:.][\"'”’）)]*$", previous["text"])
            or re.match(r"^(?:第.{1,12}[章节]|\d+[.、]\s|[•●▪*-]\s)", line["text"])
            or _FORMULA.search(line["text"]) and not _long(line["text"])):
        return False
    return True
