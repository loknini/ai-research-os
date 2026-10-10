from __future__ import annotations

from collections import Counter
from types import SimpleNamespace

import pytest

from backend.server.rag import layout, provenance, service


def make_record(page, entries, visuals=()):
    raw, lines = "", []
    for i, (text, box, size) in enumerate(entries):
        start = len(raw)
        raw += text + "\n"
        lines.append({"text": text, "rawStart": start, "rawEnd": start + len(text),
                      "bbox": box, "size": size, "block": i, "blockWidth": box[2] - box[0] if box else 0,
                      "dir": (1, 0)})
    return {"page": page, "raw": raw, "lines": lines, "visualBoxes": list(visuals),
            "pageWidth": 500, "pageHeight": 600, "pageLabel": str(page + 20), "rotation": 0}


def figure_records(terminal=False):
    first = make_record(1, [
        ("Chapter 2", [330, 10, 430, 20], 9),
        ("21", [40, 10, 52, 20], 9),
        ("2 Model evaluation", [100, 80, 400, 100], 18),
        ("Learning algorithms cannot completely eliminate overfitting", [60, 500, 440, 512], 12),
        ("because they must run within polynomial time" + ("." if terminal else ""), [60, 520, 440, 532], 12),
    ])
    second = make_record(2, [
        ("22", [40, 10, 52, 20], 9),
        ("Chapter 2", [330, 10, 430, 20], 9),
        ("N", [220, 140, 230, 150], 10),
        ("E", [220, 152, 230, 162], 10),
        ("W", [220, 164, 230, 174], 10),
        ("Overfitted classification:", [280, 125, 430, 135], 10),
        ("not a leaf", [280, 145, 400, 155], 10),
        ("Underfitted classification:", [280, 185, 430, 195], 10),
        ("is a leaf", [280, 205, 400, 215], 10),
        ("Figure 2.1", [170, 250, 230, 260], 10),
        ("Overfitting and underfitting", [240, 250, 400, 260], 10),
        ("and complete the computation without seeing new test samples.", [60, 300, 440, 312], 12),
        ("The next paragraph explains evaluation with independent data.", [60, 330, 440, 342], 12),
        ("f = x", [160, 360, 230, 372], 12),
    ], [[90, 120, 200, 225], [250, 120, 430, 225]])
    return [first, second]


def reconstruct(records, clean=True):
    return provenance.reconstruct_pdf(records, [(r["page"], r["raw"]) for r in records],
                                      [[1, "2 Model evaluation", 1]], clean_margins=clean)


def assert_fidelity(data, records, chunks):
    raw = {r["page"]: r["raw"] for r in records}
    mapping = data["provenance"]["sourceMap"]
    keys = [(s["page"], s["charStart"], s["charEnd"]) for s in mapping]
    assert len(keys) == len(set(keys)), "Every original line belongs to exactly one region"
    for s in mapping:
        assert data["full_text"][s["start"]:s["end"]] == raw[s["page"]][s["charStart"]:s["charEnd"]]
    for r in records:
        text = "".join(data["full_text"][s["start"]:s["end"]] for s in mapping if s["page"] == r["page"])
        text += "".join(e["text"] for e in data["provenance"]["excludedRegions"] if e["page"] == r["page"])
        assert Counter(c for c in text if not c.isspace()) == Counter(c for c in r["raw"] if not c.isspace())
    for chunk in chunks:
        for s in chunk["provenance"]["sourceSpans"]:
            assert chunk["content"][s["textStart"]:s["textEnd"]] == raw[s["page"]][s["charStart"]:s["charEnd"]]


@pytest.mark.parametrize("paper", [False, True])
def test_figure_separated_from_cross_page_body_with_exact_provenance(paper):
    records = figure_records()
    data = reconstruct(records)
    if paper:
        chunks = service.chunk_document(data["full_text"], data["page_boundaries"], chunk_size=2000,
                                        overlap=150, prefix="[Paper] ", provenance=data["provenance"])
    else:
        chunks = service.chunk_local_document(data["full_text"], data["page_boundaries"], provenance=data["provenance"])
    figures = [c for c in chunks if c["provenance"]["chunkType"] == "figure"]
    bodies = [c for c in chunks if c["provenance"]["chunkType"] == "body"]
    assert len(figures) == 1
    figure = figures[0]
    assert figure["page_start"] == figure["page_end"] == 2
    assert figure["provenance"]["sectionPath"] == ["2 Model evaluation"]
    assert figure["provenance"]["caption"] == "Figure 2.1 Overfitting and underfitting"
    assert "NEW" in figure["content"]
    assert "Overfitted classification:" in figure["content"] and "Underfitted classification:" in figure["content"]
    assert figure["provenance"]["textWarnings"] == ["isolated-figure-glyphs"]
    assert figure["provenance"]["regionBoxes"][0]["bbox"] == [90, 120, 430, 260]
    assert any("polynomial time and complete" in c["content"] and c["page_start"] == 1 and c["page_end"] == 2 for c in bodies)
    assert not any("classification:" in c["content"] or "Chapter 2" in c["content"] for c in bodies)
    assert any("f = x" in c["content"] for c in bodies)
    assert_fidelity(data, records, chunks)


def test_terminal_sentence_creates_hard_page_boundary():
    records = figure_records(terminal=True)
    data = reconstruct(records)
    chunks = service.chunk_local_document(data["full_text"], data["page_boundaries"], provenance=data["provenance"])
    assert all(c["page_start"] == c["page_end"] for c in chunks)
    assert_fidelity(data, records, chunks)


def test_disable_cleaning_keeps_original_headers():
    records = figure_records()
    data = reconstruct(records, clean=False)
    assert "Chapter 2" in data["full_text"]
    assert data["provenance"]["excludedRegions"] == []
    assert_fidelity(data, records, [])


def test_two_columns_are_read_column_by_column_not_row_by_row():
    record = make_record(1, [
        ("Right first line explains the second method.", [280, 100, 460, 112], 12),
        ("Left first line explains the initial method.", [40, 100, 220, 112], 12),
        ("Right second line provides more useful evidence.", [280, 116, 460, 128], 12),
        ("Left second line provides more useful evidence.", [40, 116, 220, 128], 12),
    ])
    data = provenance.reconstruct_pdf([record], [(1, record["raw"])], [])
    text = data["full_text"]
    assert text.index("Left first") < text.index("Left second") < text.index("Right first") < text.index("Right second")
    assert_fidelity(data, [record], [])


def test_full_width_caption_does_not_bridge_columns_and_wraps_stay_with_figure():
    r = make_record(1, [
        ("Figure 1: A sufficiently long full-width pipeline caption", [40, 220, 460, 232], 12),
        ("continues on another full-width line describing the complete method.", [40, 234, 460, 246], 12),
        ("Right first line describes the second method.", [280, 300, 460, 312], 12),
        ("Left first line describes the initial method.", [40, 300, 220, 312], 12),
        ("Right second line offers supporting evidence.", [280, 316, 460, 328], 12),
        ("Left second line offers supporting evidence.", [40, 316, 220, 328], 12),
        ("Fig. 1 shows this process in the initial method.", [40, 340, 220, 352], 12),
    ], [[40, 80, 460, 210]])
    d = provenance.reconstruct_pdf([r], [(1, r["raw"])], [])
    region = d["provenance"]["layoutRegions"][0]
    figure = d["full_text"][region["start"]:region["end"]]
    body = d["full_text"][:region["start"]]
    assert "continues on another full-width" in figure
    assert body.index("Left first") < body.index("Left second") < body.index("Right first") < body.index("Right second")
    assert "Fig. 1 shows this process" in body
    assert_fidelity(d, [r], [])


def test_caption_label_does_not_take_same_row_text_from_neighbor_column():
    r = make_record(1, [
        ("Figure 1: The left-column figure caption.", [40, 160, 220, 172], 10),
        ("A neighboring body paragraph stays in the right column.", [240, 160, 440, 172], 12),
        ("The left-column paragraph resumes here.", [40, 200, 220, 212], 12),
        ("The left-column paragraph offers further evidence.", [40, 216, 220, 228], 12),
        ("The right-column paragraph offers further evidence.", [240, 200, 440, 212], 12),
    ], [[40, 60, 220, 145]])
    d = provenance.reconstruct_pdf([r], [(1, r["raw"])], [])
    region = d["provenance"]["layoutRegions"][0]
    assert "neighboring body" not in d["full_text"][region["start"]:region["end"]]
    assert_fidelity(d, [r], [])


def test_caption_without_visual_evidence_preserves_ambiguous_surrounding_text():
    records = figure_records()
    records[1]["visualBoxes"] = []
    data = reconstruct(records)
    figures = data["provenance"]["layoutRegions"]
    assert len(figures) == 1 and figures[0]["layoutStatus"] == "uncertain"
    text = data["full_text"][figures[0]["start"]:figures[0]["end"]]
    assert "Figure 2.1" in text and "classification:" not in text
    assert_fidelity(data, records, [])


def test_background_scan_is_not_treated_as_a_figure():
    page = SimpleNamespace(cropbox=SimpleNamespace(width=500, height=600),
                           get_image_info=lambda: [{"bbox": [0, 0, 500, 600]}, {"bbox": [90, 120, 200, 225]}],
                           get_drawings=lambda: [])
    assert layout.visual_boxes(page, [{"text": "Figure 2.1"}]) == [[90, 120, 200, 225]]
    page.get_image_info = lambda: pytest.fail("Non-caption pages must skip image geometry")
    assert layout.visual_boxes(page, [{"text": "ordinary text"}]) == []


def test_aside_is_separate_and_unknown_geometry_is_preserved():
    r = make_record(1, [
        ("A sufficiently long paragraph establishes the body column.", [150, 100, 450, 112], 12),
        ("A second long paragraph establishes the body column.", [150, 130, 450, 142], 12),
        ("Small margin note.", [20, 100, 110, 110], 9),
        ("unlocated formula glyph", None, 0),
    ])
    d = provenance.reconstruct_pdf([r], [(1, r["raw"])], [])
    chunks = service.chunk_local_document(d["full_text"], d["page_boundaries"], provenance=d["provenance"])
    assert any(c["provenance"]["chunkType"] == "aside" and "Small margin" in c["content"] for c in chunks)
    assert any("unlocated formula" in c["content"] and c["provenance"]["layoutStatus"] == "uncertain" for c in chunks)
    assert_fidelity(d, [r], chunks)


def test_outline_title_is_preserved_even_when_in_the_top_margin():
    records = figure_records()
    title = records[0]["lines"][2]
    title.update(bbox=[100, 15, 400, 35], size=9)
    d = reconstruct(records)
    assert "2 Model evaluation" in d["full_text"]
    assert not any(e["text"] == "2 Model evaluation" for e in d["provenance"]["excludedRegions"])


def test_real_pdf_vector_figure_and_native_out_of_order_objects(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "layout.pdf"
    with fitz.open() as pdf:
        for page_no in range(4):
            page = pdf.new_page(width=500, height=600)
            # First native object is in the middle of the page, not a header.
            page.insert_text((60, 450), "Repeated body label", fontsize=12)
            page.insert_text((330, 20), "Chapter 2", fontsize=9)
            page.insert_text((40, 20), str(page_no + 21), fontsize=9)
            if page_no == 0:
                page.insert_text((60, 100), "2 Model evaluation", fontsize=18)
                page.insert_text((60, 520), "Learning algorithms must run within polynomial time", fontsize=12)
            elif page_no == 1:
                # Insert body first; object order differs from visual order.
                page.insert_text((60, 330), "and complete the computation on unseen test samples.", fontsize=12)
                page.draw_rect(fitz.Rect(80, 90, 430, 230))
                page.insert_text((250, 130), "Overfitted classification:", fontsize=9)
                page.insert_text((250, 150), "not a leaf", fontsize=9)
                page.insert_text((160, 270), "Figure 2.1 Overfitting and underfitting", fontsize=9)
            else:
                page.insert_text((60, 300), "This paragraph contains additional research evidence.", fontsize=12)
        pdf.set_toc([[1, "2 Model evaluation", 1]])
        pdf.save(path)
    d = service.extract_document(path)
    assert d["full_text"].count("Repeated body label") == 4
    assert "Chapter 2" not in d["full_text"]
    chunks = service.chunk_local_document(d["full_text"], d["page_boundaries"], provenance=d["provenance"])
    assert any(c["provenance"]["chunkType"] == "figure" and "not a leaf" in c["content"] for c in chunks)
    assert any("polynomial time and complete" in c["content"] for c in chunks)
    with fitz.open(path) as pdf:
        raws = {p.number + 1: p.get_text("text") for p in pdf}
    for c in chunks:
        for s in c["provenance"]["sourceSpans"]:
            assert c["content"][s["textStart"]:s["textEnd"]] == raws[s["page"]][s["charStart"]:s["charEnd"]]
