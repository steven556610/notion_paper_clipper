#!/usr/bin/env python3
"""CLI tool for clipping a journal/conference article URL or local HTML file into a Notion Database."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure project root is on sys.path when invoked as `python script/paperclip.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server.config import load_settings
from server.services.html_parser import fetch_and_parse_source
from server.services.job_store import JobStore
from server.services.notion_writer import NotionWriter, build_dynamic_properties
from server.services.pipeline import (
    download_pdf_to_folder,
    run_clip_pipeline,
    sanitize_filename,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clip an academic article (URL, local HTML file, DOI, or arXiv ID) into a Notion Database.",
    )
    parser.add_argument("source", nargs="?", help="Article URL, local .html file path, DOI, or arXiv ID")
    parser.add_argument("database", nargs="?", help="Target Notion Database name or UUID")
    parser.add_argument("--list-databases", action="store_true", help="List all Notion databases shared with your integration")
    parser.add_argument("--download-pdf", action="store_true", help="Download PDF to ~/Downloads/Papers if open-access pdf_url is found")
    parser.add_argument("--pdf-file", default=None, help="Optional local PDF path to scan for GitHub/code repo links (never sent to LLM)")
    parser.add_argument("--no-pdf-repo-scan", action="store_true", help="Disable fallback scanning of open-access PDF for code repo URLs")
    parser.add_argument("--no-llm", action="store_true", help="Skip LM Studio summarization")
    parser.add_argument("--line", dest="notify_line", action="store_true", default=None, help="Enable LINE Messaging API notification (default: on)")
    parser.add_argument("--no-line", dest="notify_line", action="store_false", help="Disable LINE Messaging API notification")
    parser.add_argument("--email", dest="notify_email", action="store_true", default=None, help="Enable Email notification (default: off)")
    parser.add_argument("--no-email", dest="notify_email", action="store_false", help="Disable Email notification")
    parser.add_argument("--notes", default="", help="Optional personal reading notes")
    parser.add_argument("--tags", default="", help="Optional comma-separated custom tags")
    parser.add_argument("--allow-duplicate", action="store_true", help="Create a new Notion page even if URL/DOI already exists")
    parser.add_argument("--dry-run", action="store_true", help="Parse, enrich, and summarize without writing to Notion or sending notifications")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Print final result as JSON")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    settings = load_settings()
    writer = NotionWriter(settings)

    if args.list_databases:
        dbs = writer.list_databases(refresh=True)
        if args.as_json:
            print(json.dumps([d.model_dump() for d in dbs], ensure_ascii=False, indent=2))
            return 0
        if not dbs:
            print("找不到任何已授權的 Notion Database，請確認 Integration 已連接到目標 Table。")
            return 1
        print(f"找到 {len(dbs)} 個可用的 Notion Databases：")
        for db in dbs:
            prefix = f"{db.icon} " if db.icon else ""
            props_preview = ", ".join(db.properties[:8]) + (" ..." if len(db.properties) > 8 else "")
            print(f"- {prefix}{db.name}  (ID: {db.id})")
            print(f"    欄位: {props_preview}")
        return 0

    if not args.source or not args.database:
        print("用法：python script/paperclip.py <URL或HTML檔案路徑> <Notion Database名稱或ID>", file=sys.stderr)
        print("或執行：python script/paperclip.py --list-databases", file=sys.stderr)
        return 2

    notify_line = settings.default_notify_line if args.notify_line is None else args.notify_line
    notify_email = settings.default_notify_email if args.notify_email is None else args.notify_email
    user_tags = [t.strip() for t in args.tags.replace("，", ",").split(",") if t.strip()]

    print(f"[1/4] 正在擷取文獻來源: {args.source}")
    paper = fetch_and_parse_source(args.source)
    print(f"      標題: {paper.title}")

    print(f"[2/4] 正在比對目標 Notion Database: {args.database}")
    db_info = writer.resolve_database(args.database)
    print(f"      已匹配: {db_info.name} ({db_info.id})")

    local_pdf_filename: str | None = None
    if args.download_pdf and paper.pdf_url:
        fname = sanitize_filename(paper.title, paper.year)
        saved_path = download_pdf_to_folder(paper.pdf_url, settings.papers_download_dir, fname)
        if saved_path:
            local_pdf_filename = str(saved_path)
            print(f"[*] PDF 已下載至: {saved_path}")
        else:
            print(f"[Warn] 無法自動下載 PDF（可能需要登入權限）: {paper.pdf_url}")

    job_store = JobStore(settings.db_path)
    job = None
    if not args.dry_run:
        job = job_store.create_job(
            title=paper.title,
            url=paper.url,
            database_id=db_info.id,
            database_name=db_info.name,
        )

    def _on_stage(status: str, stage: str) -> None:
        print(f"[*] {stage}")
        if job:
            job_store.update_job(job.job_id, status=status, stage=stage)

    try:
        result = run_clip_pipeline(
            settings=settings,
            writer=writer,
            database_id=db_info.id,
            paper=paper,
            user_notes=args.notes,
            user_tags=user_tags,
            use_llm=not args.no_llm,
            scan_pdf_for_repo=not args.no_pdf_repo_scan,
            local_pdf_path=args.pdf_file or local_pdf_filename,
            notify_line=notify_line,
            notify_email=notify_email,
            local_pdf_filename=local_pdf_filename,
            allow_duplicate=args.allow_duplicate,
            dry_run=args.dry_run,
            on_stage=_on_stage,
        )
    except Exception as exc:
        if job:
            job_store.update_job(job.job_id, status="failed", stage="處理失敗", error=str(exc))
        print(f"[Error] 處理失敗: {exc}", file=sys.stderr)
        return 1

    enriched = result["paper"]
    summary = result["summary"]

    if args.dry_run:
        db_raw = writer.retrieve_database(db_info.id)
        mapped_props = build_dynamic_properties(
            props_schema=db_raw.get("properties") or {},
            paper=enriched,
            summary=summary,
            user_tags=user_tags,
        )
        out = {
            "dry_run": True,
            "database": {"id": db_info.id, "name": db_info.name},
            "paper": enriched.model_dump(),
            "mapped_notion_properties": list(mapped_props.keys()),
            "summary_markdown": summary.markdown if summary else "",
            "llm_warning": result.get("llm_warning"),
        }
        if args.as_json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print("\n=== DRY RUN 預覽 ===")
            print(f"Database : {db_info.name}")
            print(f"Title    : {enriched.title}")
            print(f"Authors  : {', '.join(enriched.authors) or 'N/A'}")
            print(f"Instit.  : {', '.join(enriched.institutions) or 'N/A'}")
            print(f"Venue    : {enriched.venue or 'N/A'} ({enriched.year or enriched.date or 'N/A'})")
            print(f"DOI      : {enriched.doi or 'N/A'} | arXiv: {enriched.arxiv_id or 'N/A'} | PMID: {enriched.pmid or 'N/A'}")
            print(f"PDF URL  : {enriched.pdf_url or 'N/A'}")
            print(f"Repo URL : {enriched.repo_url or 'N/A'}")
            if len(enriched.repo_urls) > 1:
                print(f"All Repos: {', '.join(enriched.repo_urls)}")
            print(f"對應欄位 : {', '.join(mapped_props.keys())}")
            if summary:
                print("\n--- AI 摘要預覽 ---")
                print(summary.markdown)
            elif result.get("llm_warning"):
                print(f"\n[Warn] LLM 未產生摘要: {result['llm_warning']}")
        return 0

    if job:
        stage_msg = "已存在相同文獻（未重複建立）" if result["duplicate"] else "已完成並寫入 Notion"
        job_store.update_job(
            job.job_id,
            status="done",
            stage=stage_msg,
            title=enriched.title,
            database_name=result["database_name"],
            notion_page_id=result["page_id"],
            notion_url=result["url"],
            duplicate_detected=result["duplicate"],
            error=result.get("llm_warning"),
        )

    out = {
        "status": "duplicate" if result["duplicate"] else "created",
        "title": enriched.title,
        "authors": enriched.authors,
        "institutions": enriched.institutions,
        "venue": enriched.venue,
        "year": enriched.year,
        "doi": enriched.doi,
        "repo_url": enriched.repo_url,
        "repo_urls": enriched.repo_urls,
        "database_name": result["database_name"],
        "notion_page_id": result["page_id"],
        "notion_url": result["url"],
        "local_pdf": local_pdf_filename,
        "notifications": result["notifications"],
        "llm_warning": result.get("llm_warning"),
    }

    if args.as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        status_label = "已存在相同文獻（未重複建立）" if result["duplicate"] else "已建立 Notion 頁面"
        print(f"\n[OK] {status_label}")
        print(f"  Database : {result['database_name']}")
        print(f"  Title    : {enriched.title}")
        print(f"  Venue    : {enriched.venue or 'N/A'} ({enriched.year or enriched.date or 'N/A'})")
        if enriched.institutions:
            print(f"  Instit.  : {', '.join(enriched.institutions)}")
        if enriched.repo_url:
            print(f"  Repo     : {enriched.repo_url}")
        print(f"  Notion   : {result['url']}")
        if local_pdf_filename:
            print(f"  PDF      : {local_pdf_filename}")
        print(f"  通知狀態 : LINE={result['notifications']['line']} | Email={result['notifications']['email']}")
        if result.get("llm_warning"):
            print(f"  [Warn] LLM 摘要降級跳過: {result['llm_warning']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
