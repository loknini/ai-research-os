"""论文中心路由。

CRUD、arXiv 抓取与下载在进程内调用 ``scripts/database.py`` 和
``scripts/fetch_arxiv.py``。AI 摘要使用可配置的 ``llm.py`` 客户端；LLM 不可用时
降级为 ``summarize_paper.generate_fallback_summary``。所有数据处理器都解析并向
数据库层传递 ``space_id``，实现软隔离。
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .. import db
from ..core import config
from ..deps import get_space_id
from ..core.errors import APIError
from ..llm import llm_client
from ..schemas import BatchImportPapersRequest, FetchPapersRequest

router = APIRouter(prefix="/api/papers", tags=["papers"])
logger = logging.getLogger(__name__)


def _schedule_paper_index(space_id: str, paper_id: Optional[str] = None,
                          arxiv_id: Optional[str] = None) -> None:
    """论文入库/下载后后台索引（fail-open：失败只打日志，绝不阻断论文主流程）。"""
    try:
        import asyncio as _asyncio

        async def _run() -> None:
            try:
                from ..rag import runner as _rag_runner
                _pid = paper_id
                if not _pid and arxiv_id:
                    _p = await db.database.get_paper_by_arxiv(arxiv_id, space_id)
                    _pid = (_p or {}).get("id")
                if _pid:
                    await _rag_runner.submit_paper(_pid, space_id)
            except Exception as _e:  # noqa: BLE001
                logger.exception("papers.rag_index_failed error=%s", _e)

        try:
            _loop = _asyncio.get_running_loop()
            _loop.create_task(_run())
        except RuntimeError:
            # 非 async 上下文（理论上不会进）：同步跑一次也不阻断
            pass
    except Exception:
        pass


@router.get("")
async def list_papers(
    space_id: str = Depends(get_space_id),
    limit: int = 100,
    offset: int = 0,
):
    try:
        papers = await db.database.get_all_papers(space_id=space_id, limit=limit, offset=offset)
        return {"success": True, "papers": papers}
    except Exception as exc:
        raise APIError(str(exc), code="LIST_PAPERS_FAILED")


@router.post("/fetch")
async def fetch_papers(
    space_id: str = Depends(get_space_id),
    req: Optional[FetchPapersRequest] = None,
    max_results_q: Optional[int] = Query(None, alias="max", ge=1, le=100),
    keywords_q: Optional[str] = Query(None, alias="keywords"),
    dry_run_q: Optional[bool] = Query(None, alias="dry_run"),
):
    """从 arXiv 抓取论文并入库。

    兼容两种调用方式（query 参数优先于 body）：

    * 前端现状契约：``POST /api/papers/fetch?max=10&keywords=image+generation``（无 body）
    * body 契约：``POST /api/papers/fetch`` + JSON ``{"keywords": [...], "query": "...", "max_results": 10}``

    ``keywords`` query 参数支持逗号分隔多个关键词；单个值（含空格）整体视为一个
    短语关键词（arXiv 的 ``all:`` 字段支持短语匹配）。

    ``dry_run=true`` 时只检索不入库（供前端预览勾选后批量导入），并返回
    ``alreadyInLibrary``（本空间已存在的 arxivId 列表）。
    """
    try:
        from scripts import fetch_arxiv

        max_results = max_results_q if max_results_q is not None else (req.max_results if req else 10)

        keywords: list = []
        if keywords_q:
            keywords = [kw.strip() for kw in keywords_q.split(",") if kw.strip()]
        elif req is not None and req.keywords:
            keywords = list(req.keywords)

        search_query = (req.query if req else None) or "cat:cs.CV"
        dry_run = dry_run_q if dry_run_q is not None else (req.dry_run if req else False)
        raw = fetch_arxiv.fetch_papers(
            search_query=search_query, keywords=keywords, max_results=max_results
        )
        if dry_run:
            already = []
            for paper in raw:
                arxiv_id = paper.get("arxivId")
                if arxiv_id and await db.database.get_paper_by_arxiv(arxiv_id, space_id=space_id):
                    already.append(arxiv_id)
            return {
                "success": True,
                "papers": raw,
                "inserted": 0,
                "count": len(raw),
                "total": len(raw),
                "alreadyInLibrary": already,
            }
        inserted = 0
        for paper in raw:
            if await db.database.insert_paper(paper, space_id=space_id):
                inserted += 1
                _schedule_paper_index(space_id, arxiv_id=paper.get("arxivId"))
        return {
            "success": True,
            "papers": raw,
            "inserted": inserted,
            "count": len(raw),
            # 前端 papersApi.ts 读取 result.total，这里一并返回保持契约兼容。
            "total": len(raw),
        }
    except Exception as exc:
        raise APIError(str(exc), code="FETCH_FAILED")


@router.post("/batch")
async def batch_import_papers(req: BatchImportPapersRequest, space_id: str = Depends(get_space_id)):
    """批量导入论文（抓取预览后的勾选导入）。

    逐篇处理、失败跳过：已存在记“已存在”，缺字段记“字段缺失”，
    其它写入失败记“写入失败”。返回 ``{imported, skipped: [{arxivId, reason}]}``。
    """
    try:
        imported = 0
        skipped: list = []
        for paper in req.papers or []:
            arxiv_id = (paper.get("arxivId") or paper.get("arxiv_id") or "") if isinstance(paper, dict) else ""
            if not arxiv_id:
                skipped.append({"arxivId": "", "reason": "字段缺失"})
                continue
            if await db.database.get_paper_by_arxiv(arxiv_id, space_id=space_id):
                skipped.append({"arxivId": arxiv_id, "reason": "已存在"})
                continue
            if await db.database.insert_paper(paper, space_id=space_id):
                imported += 1
                _schedule_paper_index(space_id, arxiv_id=arxiv_id)
            else:
                skipped.append({"arxivId": arxiv_id, "reason": "写入失败"})
        return {"success": True, "imported": imported, "skipped": skipped}
    except Exception as exc:
        raise APIError(str(exc), code="BATCH_IMPORT_FAILED")


@router.get("/record")
async def get_paper(paper_id: str = Query(alias="paperId"), space_id: str = Depends(get_space_id)):
    paper = await db.database.get_paper_by_id(paper_id, space_id=space_id)
    if paper is None:
        raise APIError("论文不存在", code="NOT_FOUND", status_code=404)
    return {"success": True, "paper": paper}


@router.delete("/{paper_id}")
async def delete_paper(paper_id: str, space_id: str = Depends(get_space_id)):
    try:
        ok = await db.database.delete_paper(paper_id, space_id=space_id)
        if ok:
            # 级联清 RAG 切片（论文 doc_id=paper_id；PDF 块 doc_id=paper_id#pdf）
            try:
                await db.database.delete_rag_document(paper_id, space_id)
                await db.database.delete_rag_document(f"{paper_id}#pdf", space_id)
            except Exception as _e:  # noqa: BLE001 - RAG 清理失败不影响删除结果
                logger.exception("papers.rag_cleanup_failed error=%s", _e)
        return {"success": ok, "deleted": ok}
    except Exception as exc:
        raise APIError(str(exc), code="DELETE_FAILED")


@router.post("/{paper_id}/download")
async def download_pdf(paper_id: str, space_id: str = Depends(get_space_id)):
    try:
        from scripts import fetch_arxiv

        paper = await db.database.get_paper_by_id(paper_id, space_id=space_id)
        if not paper:
            return JSONResponse(
                status_code=404,
                content={"success": False, "error": "NOT_FOUND", "message": "Paper not found"},
            )
        arxiv_id = paper.get("arxivId")
        pdf_url = paper.get("pdfUrl")
        if not arxiv_id or not pdf_url:
            raise APIError("Paper missing arxivId or pdfUrl", code="INVALID_PAPER")
        # 按空间归档：data/papers/<space_id>/pdfs/
        local_path = fetch_arxiv.download_pdf(arxiv_id, pdf_url, config.DATA_DIR, space_id=space_id)
        if not local_path:
            raise APIError("PDF download failed", code="DOWNLOAD_FAILED")
        await db.database.update_paper(paper_id, {"localPath": local_path}, space_id=space_id)
        # PDF 落盘后补索引正文（摘要在入库时已索引，此处补 PDF 全文）
        _schedule_paper_index(space_id, paper_id=paper_id)
        return {"success": True, "localPath": local_path}
    except APIError:
        raise
    except Exception as exc:
        raise APIError(str(exc), code="DOWNLOAD_FAILED")


@router.get("/{arxiv_id}/pdf")
async def stream_pdf(arxiv_id: str, space_id: str = Depends(get_space_id)):
    """PDF 预览：流式返回二进制字节，供前端 react-pdf 渲染。

    修复（2026-08-25）：之前没有此路由，前端调 ``GET /api/papers/{arxivId}/pdf``
    返回 404 → react-pdf 永远停在 loading（``numPages=0``，工具栏一直显示 ``1 / 0``）。
    现在按空间软隔离 + 按需下载：localPath 不存在就调 ``fetch_arxiv.download_pdf``
    落盘，再用 ``FileResponse`` 返回 ``application/pdf`` 字节流。

    ``Content-Disposition: inline`` 告诉浏览器不要触发下载对话框，让
    ``<Document>`` 组件直接拿到 PDF 二进制做客户端渲染。
    """
    try:
        from pathlib import Path

        from scripts import fetch_arxiv

        paper = await db.database.get_paper_by_arxiv(arxiv_id, space_id=space_id)
        if not paper:
            return JSONResponse(
                status_code=404,
                content={
                    "success": False,
                    "error": "NOT_FOUND",
                    "message": f"Paper with arxiv id {arxiv_id} not found",
                },
            )

        local_path = paper.get("localPath")
        pdf_url = paper.get("pdfUrl")

        # 按需懒下载：首次预览或跨进程/跨 worker 时 localPath 为空
        if not local_path or not Path(local_path).exists():
            if not pdf_url:
                raise APIError("Paper missing localPath and pdfUrl", code="INVALID_PAPER")
            local_path = fetch_arxiv.download_pdf(
                arxiv_id, pdf_url, config.DATA_DIR, space_id=space_id
            )
            if not local_path:
                raise APIError("PDF download failed", code="DOWNLOAD_FAILED")
            # 回写 localPath，避免下次再下
            await db.database.update_paper(
                paper["id"], {"localPath": local_path}, space_id=space_id
            )

        if not Path(local_path).exists():
            raise APIError("PDF file missing on disk", code="FILE_MISSING")

        # ``inline`` 让浏览器不弹下载框，react-pdf 直接解析字节流
        return FileResponse(
            path=local_path,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{arxiv_id}.pdf"'},
        )
    except APIError:
        raise
    except Exception as exc:
        raise APIError(str(exc), code="PDF_STREAM_FAILED")


@router.post("/{paper_id}/summarize")
async def summarize_paper(paper_id: str, space_id: str = Depends(get_space_id)):
    try:
        from scripts.summarize_paper import build_summary_prompt, generate_fallback_summary

        paper = await db.database.get_paper_by_id(paper_id, space_id=space_id)
        if not paper:
            return JSONResponse(
                status_code=404,
                content={"success": False, "error": "NOT_FOUND", "message": "Paper not found"},
            )

        prompt = build_summary_prompt(paper)
        summary = llm_client.call_llm(
            [
                {
                    "role": "system",
                    "content": "你是一个专业的学术论文分析助手，擅长总结计算机视觉和机器学习领域的论文。请用中文提供详细、有洞察力的论文总结。",
                },
                {"role": "user", "content": prompt},
            ]
        )
        source = "llm"
        if not summary:
            summary = generate_fallback_summary(paper)
            source = "fallback"

        await db.database.update_paper(paper_id, {"summary": summary}, space_id=space_id)
        return {"success": True, "summary": summary, "paperId": paper_id, "source": source}
    except Exception as exc:
        raise APIError(str(exc), code="SUMMARIZE_FAILED")


class BibtexUpdate(BaseModel):
    bibtex: str


@router.post("/{paper_id}/bibtex")
async def save_bibtex(
    paper_id: str, req: BibtexUpdate, space_id: str = Depends(get_space_id)
):
    """保存论文的 BibTeX 引用（论文中心「生成 BibTeX」工具回写）。"""
    try:
        paper = await db.database.get_paper_by_id(paper_id, space_id=space_id)
        if not paper:
            return JSONResponse(
                status_code=404,
                content={"success": False, "error": "NOT_FOUND", "message": "Paper not found"},
            )
        ok = await db.database.update_paper(paper_id, {"bibtex": req.bibtex}, space_id=space_id)
        return {"success": ok, "paperId": paper_id}
    except Exception as exc:
        raise APIError(str(exc), code="BIBTEX_SAVE_FAILED")


__all__ = ["router"]
