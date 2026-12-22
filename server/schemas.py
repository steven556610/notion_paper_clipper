from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field, field_validator


class PaperMetadata(BaseModel):
    title: str = ""
    authors: list[str] = Field(default_factory=list)
    institutions: list[str] = Field(default_factory=list)
    date: str = ""
    year: int | None = None
    venue: str = ""
    doi: str = ""
    pmid: str = ""
    pmcid: str = ""
    arxiv_id: str = ""
    abstract: str = ""
    url: str = ""
    pdf_url: str | None = None
    repo_url: str | None = None
    repo_urls: list[str] = Field(default_factory=list)
    paper_type: str = ""  # Journal, Conference, Preprint, Article
    volume: str = ""
    issue: str = ""
    pages: str = ""
    citations: int | None = None
    bibtex: str = ""
    source_enriched: list[str] = Field(default_factory=list)


class PaperPayload(BaseModel):
    database_id: str
    database_name: str = ""
    title: str
    authors: list[str] = Field(default_factory=list)
    institutions: list[str] = Field(default_factory=list)
    date: str = ""
    year: int | None = None
    venue: str = ""
    doi: str = ""
    pmid: str = ""
    pmcid: str = ""
    arxiv_id: str = ""
    abstract: str = ""
    url: str
    pdf_url: str | None = None
    repo_url: str | None = None
    repo_urls: list[str] = Field(default_factory=list)
    paper_type: str = ""
    user_notes: str = ""
    user_tags: list[str] = Field(default_factory=list)
    use_llm: bool = True
    scan_pdf_for_repo: bool = True
    notify_line: bool = True
    notify_email: bool = False
    local_pdf_filename: str | None = None
    allow_duplicate: bool = False

    @field_validator("url", "pdf_url", "repo_url", mode="before")
    @classmethod
    def _validate_http_urls(cls, value: Any) -> Any:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        if not text.startswith(("http://", "https://")):
            raise ValueError("URL fields must start with http:// or https://")
        return text


class SummaryResult(BaseModel):
    tldr: str = ""
    problem: str = ""
    method: str = ""
    findings: str = ""
    limitations: str = ""
    suggested_tags: list[str] = Field(default_factory=list)
    markdown: str = ""
    model: str = ""


class DatabaseInfo(BaseModel):
    id: str
    name: str
    url: str = ""
    icon: str = ""
    properties: list[str] = Field(default_factory=list)
    is_literature: bool = False
    is_pinned: bool = False


class SavePaperResponse(BaseModel):
    job_id: str
    status: str
    title: str


class JobRecord(BaseModel):
    job_id: str
    status: str
    stage: str = ""
    title: str
    url: str
    database_id: str
    database_name: str = ""
    notion_page_id: str | None = None
    notion_url: str | None = None
    duplicate_detected: bool = False
    error: str | None = None
    created_at: str
    updated_at: str


class HealthResponse(BaseModel):
    status: str
    notion_configured: bool
    llm_reachable: bool
    llm_model: str
    available_llm_models: list[str] = Field(default_factory=list)
    defaults: dict[str, Any] = Field(default_factory=dict)
