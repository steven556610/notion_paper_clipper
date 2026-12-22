from __future__ import annotations

import hmac

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from server.config import Settings, load_settings
from server.schemas import (
    DatabaseInfo,
    HealthResponse,
    JobRecord,
    PaperPayload,
    SavePaperResponse,
)
from server.services.job_store import JobStore
from server.services.llm_summarizer import check_llm_connection
from server.services.notion_writer import NotionWriter
from server.services.pipeline import payload_to_metadata, run_clip_pipeline


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()
    job_store = JobStore(cfg.db_path)
    notion_writer = NotionWriter(cfg)

    app = FastAPI(
        title="Notion Paper Clipper Bridge",
        version="1.0.0",
        description="Local FastAPI Bridge connecting Chrome Extension, LM Studio, and Notion Databases.",
    )

    # Restrict CORS to Chrome extensions and local loopback origins
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(chrome-extension://.*|https?://(127\.0\.0\.1|localhost)(:\d+)?)$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Bridge-Token"],
    )

    allowed_hosts = {"127.0.0.1", "localhost", "testserver"}

    @app.middleware("http")
    async def verify_local_host_header(request: Request, call_next):
        """Block DNS rebinding attacks by rejecting unexpected Host headers."""
        raw_host = (request.headers.get("host") or "").strip().lower()
        hostname = raw_host.split(":")[0]
        if hostname not in allowed_hosts:
            return JSONResponse(status_code=403, content={"detail": "Forbidden Host header"})
        return await call_next(request)

    def verify_bridge_token(x_bridge_token: str | None = Header(default=None)) -> None:
        if cfg.bridge_api_key:
            provided = x_bridge_token or ""
            if not hmac.compare_digest(provided.encode("utf-8"), cfg.bridge_api_key.encode("utf-8")):
                raise HTTPException(status_code=401, detail="Invalid or missing X-Bridge-Token")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        llm_ok, models = check_llm_connection(cfg)
        return HealthResponse(
            status="ok",
            notion_configured=cfg.notion_configured,
            llm_reachable=llm_ok,
            llm_model=cfg.llm_model,
            available_llm_models=models,
            defaults={
                "notify_line": cfg.default_notify_line,
                "notify_email": cfg.default_notify_email,
            },
        )

    @app.get("/databases", response_model=list[DatabaseInfo], dependencies=[Depends(verify_bridge_token)])
    def list_databases(
        refresh: bool = Query(default=False),
        include_all: bool = Query(default=False),
    ) -> list[DatabaseInfo]:
        try:
            return notion_writer.list_databases(refresh=refresh, include_all=include_all)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Failed to query Notion databases: {exc}") from exc

    def _run_background_job(job_id: str, payload: PaperPayload) -> None:
        paper = payload_to_metadata(payload)

        def _on_stage(status: str, stage: str) -> None:
            job_store.update_job(job_id, status=status, stage=stage)

        try:
            result = run_clip_pipeline(
                settings=cfg,
                writer=notion_writer,
                database_id=payload.database_id,
                paper=paper,
                user_notes=payload.user_notes,
                user_tags=payload.user_tags,
                use_llm=payload.use_llm,
                scan_pdf_for_repo=payload.scan_pdf_for_repo,
                notify_line=payload.notify_line,
                notify_email=payload.notify_email,
                local_pdf_filename=payload.local_pdf_filename,
                allow_duplicate=payload.allow_duplicate,
                on_stage=_on_stage,
            )
            stage_msg = (
                "已存在相同文獻（未重複建立）"
                if result["duplicate"]
                else (
                    "已完成（LM Studio 未連線，已存純文獻資訊）"
                    if result.get("llm_warning")
                    else "已完成並寫入 Notion"
                )
            )
            job_store.update_job(
                job_id,
                status="done",
                stage=stage_msg,
                title=result["paper"].title,
                database_name=result["database_name"],
                notion_page_id=result["page_id"],
                notion_url=result["url"],
                duplicate_detected=result["duplicate"],
                error=result.get("llm_warning"),
            )
        except Exception as exc:
            job_store.update_job(
                job_id,
                status="failed",
                stage="處理失敗",
                error=str(exc),
            )

    @app.post("/save-paper", response_model=SavePaperResponse, dependencies=[Depends(verify_bridge_token)])
    def save_paper(payload: PaperPayload, background_tasks: BackgroundTasks) -> SavePaperResponse:
        if not cfg.notion_configured:
            raise HTTPException(status_code=400, detail="NOTION_API_KEY is not configured in .env")
        job = job_store.create_job(
            title=payload.title,
            url=payload.url,
            database_id=payload.database_id,
            database_name=payload.database_name,
        )
        background_tasks.add_task(_run_background_job, job.job_id, payload)
        return SavePaperResponse(job_id=job.job_id, status=job.status, title=job.title)

    @app.get("/jobs", response_model=list[JobRecord], dependencies=[Depends(verify_bridge_token)])
    def list_jobs(limit: int = Query(default=10, ge=1, le=50)) -> list[JobRecord]:
        return job_store.list_jobs(limit=limit)

    @app.get("/jobs/{job_id}", response_model=JobRecord, dependencies=[Depends(verify_bridge_token)])
    def get_job(job_id: str) -> JobRecord:
        job = job_store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    # Expose internals for unit testing
    app.state.settings = cfg
    app.state.job_store = job_store
    app.state.notion_writer = notion_writer
    return app


app = create_app()
