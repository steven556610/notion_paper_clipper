from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import requests

from server.config import Settings
from server.schemas import PaperMetadata, PaperPayload, SummaryResult
from server.services.html_parser import USER_AGENT
from server.services.llm_summarizer import summarize_paper
from server.services.metadata_enricher import enrich_metadata
from server.services.notifier import notify_paper_saved
from server.services.notion_writer import NotionWriter
from server.services.url_safety import safe_fetch_public_bytes

StageCallback = Callable[[str, str], None]


def sanitize_filename(title: str, year: int | None = None) -> str:
    safe = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "paper")
    safe = re.sub(r"\s+", "_", safe).strip("._ ")
    safe = safe[:90] or "paper"
    prefix = f"{year}_" if year else ""
    return f"{prefix}{safe}.pdf"


def download_pdf_to_folder(pdf_url: str, target_dir: Path, filename: str, timeout: int = 45) -> Path | None:
    """Download an open-access public PDF to ~/Downloads/Papers with SSRF protection."""
    if not pdf_url or not pdf_url.startswith(("http://", "https://")):
        return None
    target_dir.mkdir(parents=True, exist_ok=True)
    # Prevent path traversal even if filename was supplied directly
    safe_name = Path(filename).name
    dest = target_dir / safe_name
    try:
        pdf_bytes = safe_fetch_public_bytes(
            pdf_url,
            max_bytes=50 * 1024 * 1024,
            timeout=timeout,
            accept="application/pdf,*/*",
            require_pdf_header=True,
        )
        if not pdf_bytes:
            return None
        dest.write_bytes(pdf_bytes)
        return dest
    except Exception as exc:
        print(f"[Warn] PDF download failed ({pdf_url}): {exc}")
        return None


def payload_to_metadata(payload: PaperPayload) -> PaperMetadata:
    return PaperMetadata(
        title=payload.title,
        authors=list(payload.authors),
        institutions=list(payload.institutions),
        date=payload.date,
        year=payload.year,
        venue=payload.venue,
        doi=payload.doi,
        pmid=payload.pmid,
        pmcid=payload.pmcid,
        arxiv_id=payload.arxiv_id,
        abstract=payload.abstract,
        url=payload.url,
        pdf_url=payload.pdf_url,
        repo_url=payload.repo_url,
        repo_urls=list(payload.repo_urls),
        paper_type=payload.paper_type,
    )


def run_clip_pipeline(
    *,
    settings: Settings,
    writer: NotionWriter,
    database_id: str,
    paper: PaperMetadata,
    user_notes: str = "",
    user_tags: list[str] | None = None,
    use_llm: bool = True,
    scan_pdf_for_repo: bool = True,
    local_pdf_path: str | None = None,
    notify_line: bool = True,
    notify_email: bool = False,
    local_pdf_filename: str | None = None,
    allow_duplicate: bool = False,
    dry_run: bool = False,
    on_stage: StageCallback | None = None,
) -> dict[str, Any]:
    """End-to-end paper clipping pipeline shared by FastAPI Bridge and /paperclip CLI."""

    def _emit(status: str, stage: str) -> None:
        if on_stage:
            on_stage(status, stage)

    # 1. Metadata enrichment (Crossref / arXiv / PubMed / OpenAlex + optional PDF repo scan + BibTeX)
    _emit("running", "補齊文獻 Metadata、程式碼連結與 BibTeX...")
    paper = enrich_metadata(
        paper,
        scan_pdf_for_repo=scan_pdf_for_repo,
        local_pdf_path=local_pdf_path,
    )

    # 2. Optional LM Studio summary (Metadata + Abstract ONLY, never PDF full text)
    summary: SummaryResult | None = None
    llm_warning: str | None = None
    if use_llm:
        _emit("running", f"呼叫 LM Studio ({settings.llm_model}) 產生結構化摘要...")
        try:
            summary = summarize_paper(paper, settings=settings, user_notes=user_notes)
        except Exception as exc:
            # Degrade gracefully so the paper is still saved to Notion even if LM Studio is offline
            llm_warning = str(exc)
            print(f"[Warn] LM Studio summary failed, saving paper without AI summary: {exc}")

    if dry_run:
        return {
            "dry_run": True,
            "paper": paper,
            "summary": summary,
            "llm_warning": llm_warning,
            "page_id": None,
            "url": None,
            "database_name": "",
            "duplicate": False,
            "notifications": {"line": False, "email": False},
        }

    # 3. Write to Notion target database
    _emit("running", "寫入 Notion Database...")
    notion_res = writer.create_paper_page(
        database_id=database_id,
        paper=paper,
        summary=summary,
        user_notes=user_notes,
        user_tags=user_tags,
        local_pdf_filename=local_pdf_filename,
        allow_duplicate=allow_duplicate,
    )

    # 4. Notifications (LINE Messaging API default ON, Email default OFF)
    notif_res = {"line": False, "email": False}
    if not notion_res["duplicate"] and (notify_line or notify_email):
        _emit("running", "發送完成通知...")
        notif_res = notify_paper_saved(
            settings,
            title=paper.title,
            database_name=notion_res["database_name"],
            notion_url=notion_res["url"],
            venue=paper.venue,
            year=paper.year,
            tldr=summary.tldr if summary else "",
            notify_line=notify_line,
            notify_email=notify_email,
        )

    return {
        "dry_run": False,
        "paper": paper,
        "summary": summary,
        "llm_warning": llm_warning,
        "page_id": notion_res["page_id"],
        "url": notion_res["url"],
        "database_name": notion_res["database_name"],
        "duplicate": notion_res["duplicate"],
        "notifications": notif_res,
    }
