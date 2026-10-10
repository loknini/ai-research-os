"""Validate PDF layout/source fidelity on a frozen page sample, without indexing.

python -m scripts.eval_pdf_provenance --directory data/evals/pdf-newlines/2026-10-09 \
    --add-pages ml:39,40 --output logs/pdf-layout-validation.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import time

from backend.server.rag import provenance, service
from backend.server.rag.cleaning import clean_pages


def samples(directory, additions=()):
    docs = json.loads((directory / "candidates.json").read_text(encoding="utf-8"))
    for value in additions:
        key, numbers = value.split(":", 1)
        doc = next(d for d in docs if d["id"] == key)
        doc["pages"] = sorted(set(doc["pages"] + [int(n) for n in numbers.split(",")]))
    return docs


def validate_document(doc):
    import pymupdf
    started = time.perf_counter()
    with pymupdf.open(doc["path"]) as pdf:
        records = [provenance.read_pdf_page(pdf[n - 1]) for n in doc["pages"]]
        cleaned = clean_pages([(r["page"], r["raw"]) for r in records], clean_margins=False)["pages"]
        data = provenance.reconstruct_pdf(records, cleaned, pdf.get_toc())
    chunks = service.chunk_local_document(data["full_text"], data["page_boundaries"], provenance=data["provenance"])
    elapsed = (time.perf_counter() - started) * 1000
    original_pages = {r["page"]: r["raw"] for r in records}
    chunk_mapping_exact = all(
        c["content"][s["textStart"]:s["textEnd"]] == original_pages[s["page"]][s["charStart"]:s["charEnd"]]
        for c in chunks for s in c["provenance"]["sourceSpans"])
    rows = []
    nonspace = lambda text: Counter(c for c in text if not c.isspace())
    for record, (number, original) in zip(records, cleaned):
        spans = [s for s in data["provenance"]["sourceMap"] if s["page"] == number]
        emitted = "".join(data["full_text"][s["start"]:s["end"]] for s in spans)
        excluded = [e for e in data["provenance"]["excludedRegions"] if e["page"] == number]
        # Exclusions already masked by ordinary cleaning are not counted twice.
        accounted = emitted + "".join(original[e["charStart"]:e["charEnd"]] for e in excluded)
        keys = [(s["charStart"], s["charEnd"]) for s in spans]
        rows.append({
            "doc": doc["id"], "page": number,
            "nonWhitespaceAccounted": nonspace(original) == nonspace(accounted),
            "sourceMappingExact": all(data["full_text"][s["start"]:s["end"]] == record["raw"][s["charStart"]:s["charEnd"]] for s in spans),
            "sourceLinesUnique": len(keys) == len(set(keys)),
            "chunkSourceMappingExact": chunk_mapping_exact,
            "readingOrderChanged": "".join(c for c in original if not c.isspace()) != "".join(c for c in accounted if not c.isspace()),
            "beforeLines": sum(bool(l.strip()) for l in original.splitlines()),
            "afterLines": sum(bool(l.strip()) for start, end in ([(s, e) for p, s, e in data["page_boundaries"] if p == number] + [(r["start"], r["end"]) for r in data["provenance"]["layoutRegions"] if r["regionBoxes"][0]["page"] == number]) for l in data["full_text"][start:end].splitlines()),
            "sourceSpans": len(spans), "bboxSpans": sum(s["bbox"] is not None for s in spans),
            "excludedMargins": excluded,
            "regions": [{k: r[k] for k in ("chunkType", "caption", "layoutStatus") if k in r}
                        for r in data["provenance"]["layoutRegions"] if r["regionBoxes"][0]["page"] == number],
            "documentParseAndChunkMs": round(elapsed, 2),
        })
    return rows, data, chunks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--add-pages", action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rows = []
    for doc in samples(args.directory, args.add_pages):
        result, _, _ = validate_document(doc)
        rows.extend(result)
        for row in result:
            # Windows consoles may use GBK; PDFs also contain Latin ligatures
            # and other unsupported glyphs. The saved report remains UTF-8.
            print(json.dumps(row, ensure_ascii=True))
    result = {"version": provenance.VERSION, "layoutVersion": provenance.LAYOUT_VERSION,
              "scope": "Frozen pages: all cleaned text must be emitted or explicitly excluded; reading order may change.",
              "pages": rows}
    output = args.output or args.directory / "provenance-validation.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if not all(r["nonWhitespaceAccounted"] and r["sourceMappingExact"] and r["sourceLinesUnique"] and r["chunkSourceMappingExact"] for r in rows):
        raise SystemExit("PDF layout/source validation failed")
    print("Validated", len(rows), "pages")


if __name__ == "__main__":
    main()
