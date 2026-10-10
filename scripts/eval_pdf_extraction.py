"""Offline PDF extraction pilot. Run extraction in parser venv, evaluate in app venv.
Uses existing database repositories and an isolated index. No production writes.
"""
from __future__ import annotations
import argparse
import asyncio
from collections import Counter
import hashlib
import html
import importlib.metadata
import json
from pathlib import Path
import re
import statistics
import time
import unicodedata

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

def canonical(text):
    text = re.sub(r"<!--.*?-->|<[^>]+>", "", text, flags=re.S)
    return "".join(c.lower() for c in unicodedata.normalize("NFKC", text) if c.isalnum())

def join_line(a, b):
    if re.search(r"[A-Za-z]{3,}[-\u00ad]$", a) and re.match(r"[a-z]", b):
        stem = re.search(r"([A-Za-z]+)[-\u00ad]$", a).group(1).lower()
        if stem not in {"self","cross","non","text","image","fine","multi","auto","high","state"}:
            return a[:-1] + b
        return a + b
    if a and b and (re.match(r"[\u3400-\u9fff]", b) or re.search(r"[\u3400-\u9fff]$", a)):
        return a + b
    return a + " " + b

def paragraph_page(page):
    """Geometry prototype: column order and conservative joining, no OCR/math/table recognition."""
    import pymupdf
    data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    lines = []
    for block_no, block in enumerate(data["blocks"]):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line["spans"]
            text = "".join(s["text"] for s in spans).strip()
            if text:
                lines.append({"text":text, "box":line["bbox"], "block":block_no,
                              "size":statistics.median(s["size"] for s in spans)})
    width = page.rect.width
    long = [l for l in lines if l["box"][2]-l["box"][0] > width*.25 and len(canonical(l["text"])) > 30]
    left = [l for l in long if l["box"][0] < width*.42 and l["box"][2] < width*.60]
    right = [l for l in long if l["box"][0] > width*.43]
    two = len(left) >= 6 and len(right) >= 6
    # Preserve the native sequence for mathematical/table fragments. A global
    # y-sort scrambles fractions and spanning tables. Move only a clearly narrow
    # side-note column out of the single-column prose flow.
    if not two:
        starts = [l["box"][0] for l in long]
        body_left = statistics.median(starts) if starts else 0
        margin = [l for l in lines if l["box"][2] < body_left-5]
        lines = [l for l in lines if l not in margin] + margin
    output, previous = [], None
    for line in lines:
        text, box = line["text"], line["box"]
        prose = len(re.findall(r"[\u3400-\u9fff]",text)) >= 10 or len(re.findall(r"[A-Za-z]",text)) >= 25
        if re.match(r"^(?:\(?\d+[.)]|\uff08\d+\uff09|[A-Za-z][\w'′]*\s*=)",text):
            prose = False
        can_join = False
        if previous and output and prose and previous["prose"]:
            old = previous["box"]
            dy = box[1]-old[1]
            can_join = (abs(box[0]-old[0]) < 20 and .35*line["size"] < dy < 1.9*line["size"]
                        and abs(line["size"]-previous["size"]) < 1
                        and box[0]-old[0] <= line["size"]*1.4)
        if can_join:
            output[-1] = join_line(output[-1],text)
        else:
            output.append(text)
        previous = {**line,"prose":prose}
    return "\n\n".join(output)+"\n"

def extract(args):
    import pymupdf
    directory = Path(args.directory)
    docs = read(directory/"candidates.json")
    started = time.perf_counter()
    converter = None
    if args.method == "pymupdf4llm":
        import pymupdf4llm
        converter = pymupdf4llm
    import_ms = (time.perf_counter()-started)*1000
    output = []
    for doc in docs:
        for number in doc["pages"]:
            timings, text = [], ""
            for repeat in range(3):
                started = time.perf_counter()
                with pymupdf.open(doc["path"]) as pdf:
                    if args.method == "native":
                        text = pdf[number-1].get_text("text")
                    elif args.method == "paragraph":
                        text = paragraph_page(pdf[number-1])
                    else:
                        text = converter.to_markdown(pdf,pages=[number-1],page_chunks=True,
                            use_ocr=False,header=False,footer=False,write_images=False,show_progress=False)[0]["text"]
                timings.append((time.perf_counter()-started)*1000)
            output.append({"doc":doc["id"],"page":number,"text":text,"image":f'{doc["id"]}-p{number}.png',
                           "timingsMs":timings,"medianMs":statistics.median(timings)})
            print(args.method,doc["id"],number,round(statistics.median(timings),1),flush=True)
    write(directory/f"{args.method}.raw.json",{"method":args.method,"pymupdf":pymupdf.VersionBind,
        "parser":importlib.metadata.version("pymupdf4llm") if converter else None,
        "parserImportMs":import_ms,"pages":output,"ocrEnabled":False,
        "timingScope":"Open original PDF and extract one selected page, three calls in same process; median; first call retained."})

async def evaluate(args):
    import torch
    from scripts import database
    from backend.server.rag import service
    from backend.server.rag.cleaning import clean_pages
    from backend.server.rag.local_embed import (
        LocalEmbedder, model_content_fingerprint, local_embedding_options,
        effective_local_query_instruction,
    )
    directory = Path(args.directory).resolve()
    manifest, doc_list = read(directory/"manifest.json"), read(directory/"candidates.json")
    spec = service._current_embedding_spec()
    if not spec or spec["provider"] != "local":
        raise RuntimeError("Requires existing local embedding configuration.")
    model_path = Path(args.model).resolve()
    if not (model_path/"config.json").is_file():
        raise RuntimeError("Model missing; downloads are disabled.")
    options = {"cleaningEnabled":True,"rerankMode":"rules","rerankCandidates":30,"rerankModel":"",
               "minCosine":.35,"minKeywordCoverage":.25,"minRerankScore":.5}
    service.effective_quality_settings = lambda:dict(options)
    spec = dict(spec)
    recipe = local_embedding_options(str(model_path))
    spec["model"] = str(model_path)
    spec["load_revision"] = ""
    spec["revision"] = model_content_fingerprint(str(model_path)) + (
        ":pipeline:" + recipe["pipeline_revision"] if recipe["pipeline_revision"] else "")
    instruction = args.query_instruction
    if instruction is None:
        instruction = recipe["query_instruction"] or "Given a research question, retrieve relevant passages that answer it"
    spec["query_instruction"] = effective_local_query_instruction(recipe, instruction)
    service._current_embedding_spec = lambda:dict(spec)
    database.configure_paths(data_dir=directory/"index",db_path=directory/"index"/"pilot.sqlite")
    await database.init_db()
    assert database.DB_PATH.resolve() == (directory/"index"/"pilot.sqlite").resolve()
    methods, chunks_by_method, pages_by_method, all_texts = {}, {}, {}, []
    for method in ("native","paragraph","pymupdf4llm"):
        methods[method] = read(directory/f"{method}.raw.json")
        pages, chunks = methods[method]["pages"], []
        for doc in doc_list:
            selected = [p for p in pages if p["doc"] == doc["id"]]
            cleaned = clean_pages([(p["page"],p["text"]) for p in selected])
            clean_by_page = dict(cleaned["pages"])
            for page in selected:
                page["rawText"], page["text"] = page["text"],clean_by_page[page["page"]]
                page["removedLines"] = [r for r in cleaned["removedLines"] if r["page"] == page["page"]]
                page["nonemptyLines"] = len([l for l in page["text"].splitlines() if l.strip()])
                for index, chunk in enumerate(service.chunk_local_document(page["text"],
                        [(page["page"],0,len(page["text"]))])):
                    chunks.append({**chunk,"id":f'{method}:{doc["id"]}:{page["page"]}:{index}',
                        "source_id":method,"doc_id":f'{method}:{doc["id"]}',"chunk_index":len(chunks),
                        "hash":hashlib.sha256(chunk["content"].encode()).hexdigest()})
                    all_texts.append(chunk["content"])
        pages_by_method[method],chunks_by_method[method] = pages,chunks
    unique = list(dict.fromkeys(all_texts))
    # LocalEmbedder sets its own thread limit while importing the engine.
    import os
    os.environ["RAG_CPU_THREADS"] = str(args.threads)
    started = time.perf_counter()
    embedder = LocalEmbedder()
    if not embedder.load(str(model_path)):
        raise RuntimeError(embedder.last_error)
    load_ms = (time.perf_counter()-started)*1000
    cache_path = directory/"embedding-cache.json"
    cache_key = hashlib.sha256(json.dumps([spec,args.threads],sort_keys=True).encode()).hexdigest()
    cache = read(cache_path) if cache_path.exists() else {"key":cache_key,"vectors":{}}
    if cache.get("key") != cache_key:
        cache = {"key":cache_key,"vectors":{}}
    vector_map = cache["vectors"]
    missing = [t for t in unique if hashlib.sha256(t.encode()).hexdigest() not in vector_map]
    embedding_ms = 0.
    for index in range(0,len(missing),4):
        batch = missing[index:index+4]
        started = time.perf_counter()
        vectors = embedder.embed(batch)
        embedding_ms += (time.perf_counter()-started)*1000
        if not vectors:
            raise RuntimeError(embedder.last_error)
        for text, vector in zip(batch,vectors):
            vector_map[hashlib.sha256(text.encode()).hexdigest()] = vector
        write(cache_path,cache)
        print("embedded",min(index+4,len(missing)),"/",len(missing),flush=True)
    query_vectors,query_ms = {}, []
    for gold in manifest["gold"]:
        started = time.perf_counter()
        vectors = embedder.embed([gold["question"]],is_query=True,instruction=spec["query_instruction"])
        query_ms.append((time.perf_counter()-started)*1000)
        if not vectors:
            raise RuntimeError(embedder.last_error)
        query_vectors[gold["question"]] = vectors
    async def cached_query(texts,*,is_query=False,spec=None):
        if not is_query or len(texts) != 1:
            raise RuntimeError("Only frozen queries are allowed.")
        return query_vectors[texts[0]]
    service._embed_texts = cached_query
    async def no_vec(*args,**kwargs):
        return None
    service._faiss_dense_candidates = no_vec
    dims = len(next(iter(vector_map.values())))
    profile = service._embedding_profile(spec,dims)
    if not await database.upsert_rag_embedding_profile(profile):
        raise RuntimeError("Profile insert failed.")
    retrieval = {}
    for method,chunks in chunks_by_method.items():
        await database.ensure_rag_source(method,"pilot",method,target_paths=[],recursive=False,file_types=["pdf"])
        for doc in doc_list:
            did = f'{method}:{doc["id"]}'
            if await database.get_rag_document(did,"pilot"):
                await database.delete_rag_document(did,"pilot")
            if not await database.create_rag_document(did,"pilot",method,doc["path"],Path(doc["path"]).name,"pdf"):
                raise RuntimeError(f"Document insert failed: {did}")
        for chunk in chunks:
            chunk["embedding"],chunk["embedding_profile_id"] = vector_map[chunk["hash"]],profile["id"]
        if await database.insert_rag_chunks(chunks,"pilot") != len(chunks):
            raise RuntimeError("Chunk insert failed.")
        runs = []
        for index,gold in enumerate(manifest["gold"]):
            detail,started = {},time.perf_counter()
            hits,mode,use_vector,backend = await service.retrieve("pilot",gold["question"],
                top_k=5,source_ids=[method],diagnostics=detail)
            elapsed = (time.perf_counter()-started)*1000
            if mode != "vector" or not use_vector or backend != "brute":
                raise RuntimeError(f"Unexpected retrieval fallback: {detail}")
            def relevant(hit):
                return hit["docId"] == f'{method}:{gold["doc"]}' and hit["pageStart"] <= gold["page"] <= hit["pageEnd"]
            rank = next((i for i,h in enumerate(hits,1) if relevant(h)),None)
            evidence = canonical(" ".join(h["content"] for h in hits[:3] if relevant(h)))
            units = [canonical(t) in evidence for t in gold["answerUnits"]]
            runs.append({"question":gold["question"],"goldDoc":gold["doc"],"goldPage":gold["page"],
                "firstRelevantRank":rank,"pageHit1":rank == 1,"pageHit3":rank is not None and rank <= 3,
                "reciprocalRank5":1/rank if rank else 0,"answerUnits":gold["answerUnits"],
                "unitsPresentAt3":units,"unitCoverageAt3":sum(units)/len(units),"allUnitsAt3":all(units),
                "queryEmbeddingMs":query_ms[index],"retrievalExcludingEmbeddingMs":elapsed,
                "diagnostics":detail,"hits":hits})
            print("retrieved",method,index+1,"rank",rank,"units",units,flush=True)
        retrieval[method] = runs
        for chunk in chunks:
            chunk.pop("embedding",None)
    baseline = {(p["doc"],p["page"]):p for p in pages_by_method["native"]}
    summary = {}
    for method,pages in pages_by_method.items():
        body_checks,order_checks = [], []
        for p in pages:
            gold = next(g for g in manifest["gold"] if g["doc"] == p["doc"] and g["page"] == p["page"])
            norm,reference = canonical(p["text"]),canonical(baseline[p["doc"],p["page"]]["text"])
            p["textLayerCharCoverage"] = sum((Counter(norm)&Counter(reference)).values())/max(1,len(reference))
            p["bodyChecks"] = [{"text":s,"present":canonical(s) in norm} for s in gold["body"]]
            body_checks.extend(c["present"] for c in p["bodyChecks"])
            pos = [norm.find(canonical(a)) for a in gold["order"]]
            p["orderCheck"] = {"anchors":gold["order"],"positions":pos,
                              "pass":all(i >= 0 for i in pos) and pos[0] < pos[1]}
            order_checks.append(p["orderCheck"]["pass"])
        runs = retrieval[method]
        summary[method] = {"pages":len(pages),"chunks":len(chunks_by_method[method]),
            "medianPageParseMs":statistics.median(p["medianMs"] for p in pages),
            "sumPageMedianMs":sum(p["medianMs"] for p in pages),
            "sumFirstCallMs":sum(p["timingsMs"][0] for p in pages),
            "parserImportMs":methods[method]["parserImportMs"],
            "nonemptyLines":sum(p["nonemptyLines"] for p in pages),
            "meanTextLayerCharCoverage":statistics.mean(p["textLayerCharCoverage"] for p in pages),
            "bodyCheckCount":len(body_checks),"bodyChecksPassed":sum(body_checks),
            "orderCheckCount":len(order_checks),"orderChecksPassed":sum(order_checks),
            "pageHit1":sum(r["pageHit1"] for r in runs)/len(runs),
            "pageHit3":sum(r["pageHit3"] for r in runs)/len(runs),
            "mrr5":statistics.mean(r["reciprocalRank5"] for r in runs),
            "meanAnswerUnitCoverage3":statistics.mean(r["unitCoverageAt3"] for r in runs),
            "allAnswerUnits3":sum(r["allUnitsAt3"] for r in runs)/len(runs),
            "medianRetrievalExcludingEmbeddingMs":statistics.median(r["retrievalExcludingEmbeddingMs"] for r in runs)}
    result = {"protocol":manifest["protocol"],"gold":manifest["gold"],"documents":doc_list,
        "model":{"name":spec["model"],"revision":spec["revision"],"queryInstruction":spec["query_instruction"],
                 "dims":dims,"torchThreads":args.threads,"device":str(embedder._device),"loadMs":load_ms,
                 "newChunkEmbeddingMs":embedding_ms,"newChunksEmbedded":len(missing),"uniqueChunks":len(unique),
                 "medianQueryEmbeddingMs":statistics.median(query_ms)},
        "qualityOptions":options,"summary":summary,"pages":pages_by_method,
        "retrieval":retrieval,"chunks":chunks_by_method,
        "retrievalBackend":"Existing service.retrieve/repositories: FTS5 trigram, exact cosine fallback, RRF, rules. Query vectors shared.",
        "timingLimitations":"Parsing excludes cleaning/chunking/embedding; retrieval excludes shared query embedding; dedup batch embedding order is not per-method throughput."}
    score_results(result)
    write(directory/"results.json",result)
    report(directory,result)
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)

def score_results(result):
    """Normalize formatting, validate gold anchors, and keep invalid checks visible."""
    baseline = {(p["doc"], p["page"]): p for p in result["pages"]["native"]}
    invalid = []
    for method, pages in result["pages"].items():
        body_pass, order_pass = [], []
        for p in pages:
            gold = next(g for g in result["gold"] if (g["doc"], g["page"]) == (p["doc"], p["page"]))
            norm = canonical(p["text"])
            reference = canonical(baseline[p["doc"], p["page"]]["text"])
            p["textLayerCharCoverage"] = sum((Counter(norm) & Counter(reference)).values()) / max(1, len(reference))
            checks = []
            for text in gold["body"]:
                eligible = canonical(text) in reference
                check = {"text": text, "eligible": eligible, "present": canonical(text) in norm}
                checks.append(check)
                if eligible:
                    body_pass.append(check["present"])
                elif method == "native":
                    invalid.append({"kind": "body", "doc": p["doc"], "page": p["page"], "text": text,
                                    "reason": "Frozen probe absent from reference text layer; excluded, not edited."})
            p["bodyChecks"] = checks
            anchors = [canonical(a) for a in gold["order"]]
            eligible = all(reference.count(a) == 1 for a in anchors)
            positions = [norm.find(a) for a in anchors]
            check = {"anchors": gold["order"], "positions": positions, "eligible": eligible,
                     "pass": all(i >= 0 for i in positions) and positions[0] < positions[1]}
            p["orderCheck"] = check
            if eligible:
                order_pass.append(check["pass"])
            elif method == "native":
                invalid.append({"kind": "order", "doc": p["doc"], "page": p["page"],
                                "anchors": gold["order"], "reason": "Absent or non-unique reference anchor; excluded."})
        runs = result["retrieval"][method]
        for run, gold in zip(runs, result["gold"]):
            relevant = [h for h in run["hits"][:3] if h["docId"] == f'{method}:{gold["doc"]}'
                        and h["pageStart"] <= gold["page"] <= h["pageEnd"]]
            evidence = canonical(" ".join(h["content"] for h in relevant))
            run["unitsPresentAt3"] = [canonical(t) in evidence for t in gold["answerUnits"]]
            run["unitCoverageAt3"] = sum(run["unitsPresentAt3"]) / len(gold["answerUnits"])
            run["allUnitsAt3"] = all(run["unitsPresentAt3"])
        result["summary"][method].update(
            bodyCheckCount=len(body_pass), bodyChecksPassed=sum(body_pass),
            orderCheckCount=len(order_pass), orderChecksPassed=sum(order_pass),
            meanTextLayerCharCoverage=statistics.mean(p["textLayerCharCoverage"] for p in pages),
            meanAnswerUnitCoverage3=statistics.mean(r["unitCoverageAt3"] for r in runs),
            allAnswerUnits3=sum(r["allUnitsAt3"] for r in runs) / len(runs))
    result["invalidFrozenChecks"] = invalid
    result["metricNormalization"] = "NFKC, remove HTML tags/comments and non-alphanumeric separators; validate body/order probes against native reference without editing frozen gold."
    return result


def report(directory,result):
    labels = {"native":"现有抽取","paragraph":"坐标段落重建（原型）","pymupdf4llm":"PyMuPDF4LLM 1.28.2"}
    document_rows = "".join(
        "<tr><td>" + html.escape(d["id"]) + "</td><td>" + html.escape(Path(d["path"]).name) +
        "</td><td>" + ", ".join(map(str, d["pages"])) + "</td></tr>" for d in result["documents"])
    rows = ""
    for m,s in result["summary"].items():
        cells = [s["chunks"],f'{s["medianPageParseMs"]:.1f}',f'{s["sumPageMedianMs"]:.1f}',
            s["nonemptyLines"],f'{s["meanTextLayerCharCoverage"]:.1%}',
            f'{s["bodyChecksPassed"]}/{s["bodyCheckCount"]}',f'{s["orderChecksPassed"]}/{s["orderCheckCount"]}',
            f'{s["pageHit1"]:.1%}',f'{s["pageHit3"]:.1%}',f'{s["mrr5"]:.3f}',
            f'{s["meanAnswerUnitCoverage3"]:.1%}',f'{s["allAnswerUnits3"]:.1%}']
        rows += "<tr><td>"+labels[m]+"</td>"+"".join(f"<td>{v}</td>" for v in cells)+"</tr>"
    pages_html,queries_html = "", ""
    for i,g in enumerate(result["gold"]):
        key = f'{g["doc"]}-p{g["page"]}'
        panels,hits_panels = "", ""
        for m in labels:
            p = next(p for p in result["pages"][m] if p["doc"] == g["doc"] and p["page"] == g["page"])
            panels += f'<article><h3>{labels[m]}</h3><p>{p["medianMs"]:.1f} ms · {p["nonemptyLines"]} 非空行 · 字符覆盖{p["textLayerCharCoverage"]:.1%}</p><pre>{html.escape(p["text"])}</pre></article>'
            r = result["retrieval"][m][i]
            hits = "".join(f'<details><summary>#{h["rank"]} {html.escape(h["docId"])} p{h["pageStart"]} · cosine {h["cosineScore"]} · rerank {h["rerankScore"]}</summary><pre>{html.escape(h["content"])}</pre></details>' for h in r["hits"])
            hits_panels += f'<article><h3>{labels[m]}</h3><p>答案页排名{r["firstRelevantRank"]} · 参考片段覆盖{r["unitCoverageAt3"]:.0%}</p>{hits}</article>'
        pages_html += f'<details id="{key}"><summary>{key} · {html.escape(g["question"])}</summary><a href="{key}.png"><img loading="lazy" src="{key}.png" alt="原始PDF页"></a><div class="panels">{panels}</div></details>'
        queries_html += f'<details><summary>Q{i+1} {html.escape(g["question"])}</summary><p>参考页{key} · {html.escape(" / ".join(g["answerUnits"]))}</p><div class="panels">{hits_panels}</div></details>'
    review = read(directory/"manual-review.json") if (directory/"manual-review.json").exists() else {"status":"人工核对待补充"}

    formula_rows = "".join("<tr><td>" + html.escape(f'{c["doc"]} p{c["page"]}: {c["target"]}') +
        "</td>" + "".join(f'<td>{html.escape(c[m])}</td>' for m in labels) +
        f'<td>{html.escape(c["note"])}</td></tr>' for c in review.get("formulaChecks", []))
    table_rows = "".join("<tr><td>" + html.escape(f'{c["doc"]} p{c["page"]}: {c["target"]}') +
        "</td>" + "".join(f'<td>{html.escape(c[m])}</td>' for m in labels) +
        f'<td>{html.escape(c["note"])}</td></tr>' for c in review.get("tableChecks", []))
    manual_html = '<p>usable：主要数学关系可读；partial：碎片保留但结构不可靠；missing：目标独立公式省略。usable_plain：顺序数据可推断；usable_structured：显式表格列；broken：行列关联不可靠。</p>'
    for title, body in [("独立公式", formula_rows), ("表格", table_rows)]:
        manual_html += '<h3>' + title + '</h3><div class="scroll"><table><tr><th>原页目标</th><th>现有</th><th>段落原型</th><th>PyMuPDF4LLM</th><th>人工记录</th></tr>' + body + '</table></div>'
    manual_html += "<p>" + html.escape(review.get("sourceTypeNote", "")) + "</p>"
    manual_html += '<details><summary>阅读顺序、配置追加核查与局限</summary><pre>' + html.escape(json.dumps(review, ensure_ascii=False, indent=2)) + '</pre></details>'
    manual_html += "<h3>检索案例人工核查</h3>"
    for c in review.get("retrievalCaseChecks", []):
        manual_html += "<p><b>Q" + str(c["question"]) + " " + html.escape(c["target"]) + "</b>: " + " / ".join(labels[m] + "：" + html.escape(c[m]) for m in labels) + "<br>" + html.escape(c["note"]) + "</p>"
    manual_html += "<h3>实验建议与边界</h3><pre>" + html.escape(json.dumps(review.get("conclusion", {}), ensure_ascii=False, indent=2)) + "</pre>"
    manual_html += '<p>预设检查项中无法在参考文字层找到、或锚点不唯一的项，公开排除而不改题：</p><pre>' + html.escape(json.dumps(result.get("invalidFrozenChecks", []), ensure_ascii=False, indent=2)) + '</pre>'
    template = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>16页PDF抽取与检索比较</title>
<style>body{font:15px/1.6 system-ui,sans-serif;margin:24px;color:#243041;background:#f7f8fa}h1{font-size:26px}table{border-collapse:collapse;background:white}td,th{padding:9px;border:1px solid #ddd}summary{cursor:pointer;padding:12px;font-weight:600}details{margin:12px 0;background:#fff;border:1px solid #dde2eb;border-radius:8px}article{min-width:0;padding:12px}.panels{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.6 ui-monospace,monospace;max-height:640px;overflow:auto}img{width:420px;max-width:90%;margin:12px}p{max-width:1100px}.scroll{overflow:auto}@media(max-width:1000px){.panels{grid-template-columns:1fr}}</style>
<h1>16页PDF抽取与检索比较</h1>
<p>两本中文书、两篇英文双栏论文，各4页。全部为文字层PDF。页码为PDF页码。使用独立数据库与指定的已有本地嵌入模型，未修改正式索引。</p>
<p>统一现有宣传清洗；350估算tokens/48重叠；不连续页独立切片；同16个问题、FTS5、精确余弦、RRF、规则精排和0.35/0.25门槛。问题与参考片段抽取前固定。PyMuPDF4LLM关闭OCR，不启用专门公式识别。</p>
<p>字符覆盖是相对现有文字层的字符多重集覆盖率，不是正文准确率。预设32个正文抽查片段和16对顺序锚点，无效项公开剔除，不代表所有段落。PageHit定位答案页；参考片段覆盖是精确匹配，不是答案正确率。只有16页候选语料，不代表全库。</p>
<h2>样本</h2><table><tr><th>ID</th><th>文档</th><th>PDF页码</th></tr>DOCS</table><h2>指标</h2><div class="scroll"><table><tr><th>方法</th><th>切片</th><th>单页中位ms</th><th>16页中位之和ms</th><th>非空行</th><th>字符覆盖</th><th>正文抽查</th><th>顺序锚点</th><th>PageHit@1</th><th>PageHit@3</th><th>MRR@5</th><th>参考片段覆盖@3</th><th>全部片段命中@3</th></tr>ROWS</table></div>
<h2>人工核对：公式、表格、阅读顺序</h2>REVIEW
<h2>原图与逐页文本</h2>PAGES
<h2>相同问题的完整Top5</h2>QUERIES
<h2>模型与时间</h2><pre>MODEL</pre>
<p>解析每页3次，含打开原PDF，中位数；导入与首次调用另记JSON。未计清洗/切片/Embedding。查询Embedding测一次共享，检索耗时不含它。切片Embedding按去重批次执行，不用于比较方法吞吐。</p>
<p><a href="environment.json">软件版本和硬件</a> · <a href="pymupdf4llm-no-layout-sanity.json">关闭布局的追加抽查</a> · <a href="results.json">结果JSON</a> · <a href="manifest.json">固定问题与检查项</a> · <a href="manual-review.json">人工核对JSON</a></p></html>"""
    template = template.replace("DOCS",document_rows).replace("ROWS",rows).replace("REVIEW",manual_html).replace("PAGES",pages_html).replace("QUERIES",queries_html).replace("MODEL",html.escape(json.dumps(result["model"],ensure_ascii=False,indent=2)))
    (directory/"report.html").write_text(template,encoding="utf-8")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["extract","evaluate","report","rescore"])
    parser.add_argument("--directory",required=True)
    parser.add_argument("--method",choices=["native","paragraph","pymupdf4llm"])
    parser.add_argument("--model",default="data/models/Qwen_Qwen3-Embedding-0.6B")
    parser.add_argument("--threads",type=int,default=8)
    parser.add_argument("--query-instruction", help="Override the selected model's default query instruction.")
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")
    if args.command == "extract":
        if not args.method:
            parser.error("--method required")
        extract(args)
    elif args.command == "evaluate":
        asyncio.run(evaluate(args))
    else:
        result = read(Path(args.directory)/"results.json")
        if args.command == "rescore":
            score_results(result)
            write(Path(args.directory)/"results.json",result)
        report(Path(args.directory),result)

if __name__ == "__main__":
    main()
