from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any

import requests

from server.config import Settings
from server.schemas import DatabaseInfo, PaperMetadata, SummaryResult

NOTION_API_BASE = "https://api.notion.com/v1"
REQUEST_TIMEOUT = 30
MAX_RICH_TEXT_LEN = 1950
MAX_BLOCKS_PER_REQUEST = 100

NOISE_DB_NAMES = {"new database", "untitled database", "untitled"}
LITERATURE_NAME_HINTS = ("literature", "paper", "reading", "文獻", "論文")
LITERATURE_PROP_HINTS = {"html", "url", "journal", "venue", "doi", "repo", "keyword", "keywords", "authors"}

MONTH_MAP = {
    "jan": "01", "january": "01",
    "feb": "02", "february": "02",
    "mar": "03", "march": "03",
    "apr": "04", "april": "04",
    "may": "05",
    "jun": "06", "june": "06",
    "jul": "07", "july": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "oct": "10", "october": "10",
    "nov": "11", "november": "11",
    "dec": "12", "december": "12",
}


def normalize_iso_date(raw_date: str, year: int | None = None) -> str | None:
    """Normalize various scholarly date formats into Notion-compatible ISO YYYY-MM-DD."""
    text = (raw_date or "").strip()
    if text:
        # YYYY-MM-DD or YYYY/MM/DD
        m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"

        # YYYY-MM or YYYY/MM
        m = re.match(r"^(\d{4})[-/](\d{1,2})$", text)
        if m:
            y, mo = int(m.group(1)), int(m.group(2))
            if 1 <= mo <= 12:
                return f"{y:04d}-{mo:02d}-01"

        # YYYY-Mon-DD or YYYY Mon DD (PubMed style)
        m = re.match(r"^(\d{4})[-\s]([A-Za-z]+)(?:[-\s](\d{1,2}))?", text)
        if m:
            y = int(m.group(1))
            mo_str = MONTH_MAP.get(m.group(2).lower())
            d = int(m.group(3)) if m.group(3) else 1
            if mo_str and 1 <= d <= 31:
                return f"{y:04d}-{mo_str}-{d:02d}"

        # Bare YYYY
        m = re.match(r"^(\d{4})$", text)
        if m:
            return f"{int(m.group(1)):04d}-01-01"

    if year and 1900 <= year <= 2100:
        return f"{year:04d}-01-01"
    return None


def _chunk_text(text: str, max_len: int = MAX_RICH_TEXT_LEN) -> list[str]:
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + max_len])
        start += max_len
    return chunks


def _parse_inline_rich_text(text: str) -> list[dict[str, Any]]:
    """Convert basic Markdown inline formatting (**bold**, `code`) to Notion rich_text array."""
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    rich_text: list[dict[str, Any]] = []
    for tok in tokens:
        if not tok:
            continue
        annotations: dict[str, Any] = {}
        content = tok
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            content = tok[2:-2]
            annotations["bold"] = True
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            content = tok[1:-1]
            annotations["code"] = True

        for chunk in _chunk_text(content):
            item: dict[str, Any] = {"type": "text", "text": {"content": chunk}}
            if annotations:
                item["annotations"] = annotations
            rich_text.append(item)
    return rich_text or [{"type": "text", "text": {"content": ""}}]


def markdown_to_notion_blocks(markdown: str) -> list[dict[str, Any]]:
    """Convert structured Markdown summary into native Notion blocks."""
    blocks: list[dict[str, Any]] = []
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line or line == "---":
            continue

        if line.startswith("### "):
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_3",
                    "heading_3": {"rich_text": _parse_inline_rich_text(line[4:].strip())},
                }
            )
        elif line.startswith("## "):
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_3",
                    "heading_3": {"rich_text": _parse_inline_rich_text(line[3:].strip())},
                }
            )
        elif line.startswith("# "):
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_2",
                    "heading_2": {"rich_text": _parse_inline_rich_text(line[2:].strip())},
                }
            )
        elif re.match(r"^[-*•]\s+", line):
            content = re.sub(r"^[-*•]\s+", "", line)
            blocks.append(
                {
                    "object": "block",
                    "type": "bulleted_list_item",
                    "bulleted_list_item": {"rich_text": _parse_inline_rich_text(content)},
                }
            )
        elif re.match(r"^\d+\.\s+", line):
            content = re.sub(r"^\d+\.\s+", "", line)
            blocks.append(
                {
                    "object": "block",
                    "type": "numbered_list_item",
                    "numbered_list_item": {"rich_text": _parse_inline_rich_text(content)},
                }
            )
        else:
            for chunk in _chunk_text(line):
                blocks.append(
                    {
                        "object": "block",
                        "type": "paragraph",
                        "paragraph": {"rich_text": _parse_inline_rich_text(chunk)},
                    }
                )
    return blocks


def build_dynamic_properties(
    props_schema: dict[str, Any],
    paper: PaperMetadata,
    summary: SummaryResult | None = None,
    user_tags: list[str] | None = None,
) -> dict[str, Any]:
    """Dynamically map paper metadata onto an arbitrary Notion database schema without 400 errors."""
    properties: dict[str, Any] = {}
    used_keys: set[str] = set()

    # 1. Required title property (every Notion database has exactly one)
    title_key = next((k for k, v in props_schema.items() if v.get("type") == "title"), None)
    if not title_key:
        raise ValueError("Target Notion database has no title property.")
    properties[title_key] = {"title": [{"text": {"content": paper.title[:MAX_RICH_TEXT_LEN]}}]}
    used_keys.add(title_key)

    def _find_prop(prop_type: str, aliases: set[str]) -> str | None:
        # Exact lowercase match first
        for k, v in props_schema.items():
            if k in used_keys or v.get("type") != prop_type:
                continue
            if k.strip().lower() in aliases:
                return k
        # Substring match fallback
        for k, v in props_schema.items():
            if k in used_keys or v.get("type") != prop_type:
                continue
            kl = k.strip().lower()
            if any(alias in kl for alias in aliases):
                return k
        return None

    # 2. URL
    if paper.url and paper.url.startswith(("http://", "https://")):
        url_key = _find_prop("url", {"url", "html", "link", "paper url", "article url", "source", "連結", "網址", "原文連結"})
        if url_key:
            properties[url_key] = {"url": paper.url}
            used_keys.add(url_key)

    # 3. Code / GitHub Repository URL
    if paper.repo_url and paper.repo_url.startswith(("http://", "https://")):
        repo_aliases = {"repo", "repository", "code", "github", "code url", "repo url", "程式碼", "程式碼連結"}
        repo_url_key = _find_prop("url", repo_aliases)
        if repo_url_key:
            properties[repo_url_key] = {"url": paper.repo_url}
            used_keys.add(repo_url_key)
        else:
            repo_text_key = _find_prop("rich_text", repo_aliases)
            if repo_text_key:
                all_repos = ", ".join(paper.repo_urls or [paper.repo_url])[:MAX_RICH_TEXT_LEN]
                properties[repo_text_key] = {"rich_text": [{"text": {"content": all_repos}}]}
                used_keys.add(repo_text_key)

    # 4. PDF URL (if DB has a dedicated PDF column)
    if paper.pdf_url and paper.pdf_url.startswith(("http://", "https://")):
        pdf_url_key = _find_prop("url", {"pdf", "pdf url", "pdf link", "pdf 連結"})
        if pdf_url_key:
            properties[pdf_url_key] = {"url": paper.pdf_url}
            used_keys.add(pdf_url_key)
        else:
            pdf_text_key = _find_prop("rich_text", {"pdf", "pdf url", "pdf link"})
            if pdf_text_key:
                properties[pdf_text_key] = {"rich_text": [{"text": {"content": paper.pdf_url[:MAX_RICH_TEXT_LEN]}}]}
                used_keys.add(pdf_text_key)

    # 4. Authors
    if paper.authors:
        authors_str = ", ".join(paper.authors)[:MAX_RICH_TEXT_LEN]
        authors_key = _find_prop("rich_text", {"authors", "author", "作者"})
        if authors_key:
            properties[authors_key] = {"rich_text": [{"text": {"content": authors_str}}]}
            used_keys.add(authors_key)

    # 5b. Institutions / Affiliations (Companies / Universities / Labs)
    if paper.institutions:
        inst_aliases = {
            "institution",
            "institutions",
            "affiliation",
            "affiliations",
            "organization",
            "org",
            "lab",
            "company",
            "機構",
            "單位",
            "學校",
            "公司",
        }
        clean_insts = [i.replace(",", "").strip()[:80] for i in paper.institutions if i.strip()][:8]
        inst_ms_key = _find_prop("multi_select", inst_aliases)
        if inst_ms_key and clean_insts:
            properties[inst_ms_key] = {"multi_select": [{"name": i} for i in clean_insts]}
            used_keys.add(inst_ms_key)
        else:
            inst_sel_key = _find_prop("select", inst_aliases)
            if inst_sel_key and clean_insts:
                properties[inst_sel_key] = {"select": {"name": clean_insts[0]}}
                used_keys.add(inst_sel_key)
            else:
                inst_rt_key = _find_prop("rich_text", inst_aliases)
                if inst_rt_key and clean_insts:
                    properties[inst_rt_key] = {"rich_text": [{"text": {"content": ", ".join(clean_insts)[:MAX_RICH_TEXT_LEN]}}]}
                    used_keys.add(inst_rt_key)

    # 6. Venue / Journal / Conference
    if paper.venue:
        venue_aliases = {
            "venue",
            "journal",
            "conference",
            "journal / conference",
            "journal/conference",
            "publication",
            "source",
            "期刊",
            "會議",
            "出處",
            "期刊/會議",
        }
        venue_rt_key = _find_prop("rich_text", venue_aliases)
        if venue_rt_key:
            properties[venue_rt_key] = {"rich_text": [{"text": {"content": paper.venue[:MAX_RICH_TEXT_LEN]}}]}
            used_keys.add(venue_rt_key)
        else:
            venue_sel_key = _find_prop("select", venue_aliases)
            if venue_sel_key:
                clean_venue = paper.venue.replace(",", " ")[:100].strip()
                if clean_venue:
                    properties[venue_sel_key] = {"select": {"name": clean_venue}}
                    used_keys.add(venue_sel_key)

    # 6. DOI
    if paper.doi:
        doi_key = _find_prop("rich_text", {"doi"})
        if doi_key:
            properties[doi_key] = {"rich_text": [{"text": {"content": paper.doi[:MAX_RICH_TEXT_LEN]}}]}
            used_keys.add(doi_key)
        else:
            doi_url_key = _find_prop("url", {"doi"})
            if doi_url_key:
                properties[doi_url_key] = {"url": f"https://doi.org/{paper.doi}"}
                used_keys.add(doi_url_key)

    # 7. Year
    if paper.year:
        year_num_key = _find_prop("number", {"year", "pub year", "publication year", "年份", "發表年份"})
        if year_num_key:
            properties[year_num_key] = {"number": int(paper.year)}
            used_keys.add(year_num_key)
        else:
            year_txt_key = _find_prop("rich_text", {"year", "年份"})
            if year_txt_key:
                properties[year_txt_key] = {"rich_text": [{"text": {"content": str(paper.year)}}]}
                used_keys.add(year_txt_key)

    # 8. Citations
    if paper.citations is not None:
        cit_key = _find_prop("number", {"citations", "cited by", "citation count", "引用數"})
        if cit_key:
            properties[cit_key] = {"number": int(paper.citations)}
            used_keys.add(cit_key)

    # 9. Publication Date (or Clipped Date)
    iso_date = normalize_iso_date(paper.date, paper.year)
    if iso_date:
        date_key = _find_prop("date", {"published", "publication date", "pub date", "date", "發表日期", "日期"})
        if date_key:
            properties[date_key] = {"date": {"start": iso_date}}
            used_keys.add(date_key)

    # 10. Tags (user_tags + LLM suggested_tags)
    combined_tags: list[str] = []
    for t in (user_tags or []) + (summary.suggested_tags if summary else []):
        clean_t = t.replace(",", "").strip()[:80]
        if clean_t and clean_t not in combined_tags:
            combined_tags.append(clean_t)
    if combined_tags:
        tags_key = _find_prop("multi_select", {"tags", "tag", "keyword", "keywords", "topics", "category", "標籤", "關鍵字", "分類", "主題"})
        if tags_key:
            properties[tags_key] = {"multi_select": [{"name": t} for t in combined_tags[:10]]}
            used_keys.add(tags_key)

    # 11. Paper Type (Journal / Conference / Preprint)
    if paper.paper_type:
        type_key = _find_prop("select", {"type", "paper type", "category", "類型", "文獻類型"})
        if type_key:
            properties[type_key] = {"select": {"name": paper.paper_type.replace(",", "")[:80]}}
            used_keys.add(type_key)

    # 12. Status (only set if the select property already defines a matching unread option)
    status_key = _find_prop("select", {"status", "reading status", "狀態", "閱讀狀態"})
    if status_key:
        existing_options = [o.get("name", "") for o in (props_schema[status_key].get("select") or {}).get("options", [])]
        preferred = ["to read", "unread", "inbox", "new", "未讀", "待讀", "待閱讀"]
        matched_opt = next((opt for opt in existing_options if opt.lower() in preferred), None)
        if matched_opt:
            properties[status_key] = {"select": {"name": matched_opt}}
            used_keys.add(status_key)

    # 13. Abstract property (if DB has a dedicated abstract column)
    if paper.abstract:
        abs_key = _find_prop("rich_text", {"abstract", "原文摘要"})
        if abs_key:
            properties[abs_key] = {"rich_text": [{"text": {"content": paper.abstract[:MAX_RICH_TEXT_LEN]}}]}
            used_keys.add(abs_key)

    # 14. Summary / TL;DR property
    if summary and summary.tldr:
        sum_key = _find_prop("rich_text", {"tldr", "summary", "ai summary", "摘要", "重點", "一句話重點"})
        if sum_key:
            properties[sum_key] = {"rich_text": [{"text": {"content": summary.tldr[:MAX_RICH_TEXT_LEN]}}]}
            used_keys.add(sum_key)

    return properties


def build_page_blocks(
    paper: PaperMetadata,
    summary: SummaryResult | None = None,
    user_notes: str = "",
    local_pdf_filename: str | None = None,
) -> list[dict[str, Any]]:
    """Build full Notion page children blocks so all paper details are preserved regardless of DB schema."""
    meta_lines = [
        f"Authors: {', '.join(paper.authors) if paper.authors else 'N/A'}",
    ]
    if paper.institutions:
        meta_lines.append(f"Institutions: {', '.join(paper.institutions)}")
    meta_lines.extend(
        [
            f"Venue: {paper.venue or 'N/A'} ({paper.date or paper.year or 'N/A'})",
            f"Type: {paper.paper_type or 'Article'}",
        ]
    )
    if paper.doi:
        meta_lines.append(f"DOI: https://doi.org/{paper.doi}")
    if paper.arxiv_id:
        meta_lines.append(f"arXiv: {paper.arxiv_id}")
    if paper.pmid:
        meta_lines.append(f"PMID: {paper.pmid}")
    if paper.pmcid:
        meta_lines.append(f"PMCID: {paper.pmcid}")
    if paper.citations is not None:
        meta_lines.append(f"Citations: {paper.citations}")
    if paper.url:
        meta_lines.append(f"URL: {paper.url}")
    if paper.pdf_url:
        meta_lines.append(f"PDF: {paper.pdf_url}")
    if paper.repo_url:
        all_repos = paper.repo_urls if paper.repo_urls else [paper.repo_url]
        meta_lines.append(f"Repo: {', '.join(all_repos)}")
    if local_pdf_filename:
        meta_lines.append(f"Local PDF: {local_pdf_filename}")
    if paper.source_enriched:
        meta_lines.append(f"Enriched via: {', '.join(paper.source_enriched)}")
    meta_lines.append(f"Clipped at: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    meta_text = "\n".join(meta_lines)[:MAX_RICH_TEXT_LEN]
    blocks: list[dict[str, Any]] = [
        {
            "object": "block",
            "type": "callout",
            "callout": {
                "icon": {"type": "emoji", "emoji": "📄"},
                "rich_text": [{"type": "text", "text": {"content": meta_text}}],
            },
        }
    ]

    if user_notes.strip():
        blocks.append(
            {
                "object": "block",
                "type": "heading_2",
                "heading_2": {"rich_text": [{"type": "text", "text": {"content": "閱讀備註"}}]},
            }
        )
        for chunk in _chunk_text(user_notes.strip()):
            blocks.append(
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"type": "text", "text": {"content": chunk}}]},
                }
            )

    if summary and summary.markdown.strip():
        blocks.append(
            {
                "object": "block",
                "type": "heading_2",
                "heading_2": {
                    "rich_text": [{"type": "text", "text": {"content": f"AI 結構化筆記 ({summary.model or 'LM Studio'})"}}]
                },
            }
        )
        blocks.extend(markdown_to_notion_blocks(summary.markdown))

    # Original Abstract in a toggle block
    abstract_text = paper.abstract.strip() or "（未取得原始摘要）"
    abstract_children = [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": chunk}}]},
        }
        for chunk in _chunk_text(abstract_text)
    ]
    blocks.append(
        {
            "object": "block",
            "type": "toggle",
            "toggle": {
                "rich_text": [{"type": "text", "text": {"content": "Original Abstract"}}],
                "children": abstract_children[:MAX_BLOCKS_PER_REQUEST],
            },
        }
    )

    # BibTeX in a toggle block with code block
    if paper.bibtex.strip():
        blocks.append(
            {
                "object": "block",
                "type": "toggle",
                "toggle": {
                    "rich_text": [{"type": "text", "text": {"content": "BibTeX"}}],
                    "children": [
                        {
                            "object": "block",
                            "type": "code",
                            "code": {
                                "language": "bibtex",
                                "rich_text": [{"type": "text", "text": {"content": paper.bibtex[:MAX_RICH_TEXT_LEN]}}],
                            },
                        }
                    ],
                },
            }
        )

    return blocks


class NotionWriter:
    """Notion API wrapper with database listing cache, dynamic schema mapping, and chunked writes."""

    def __init__(self, settings: Settings, cache_ttl_seconds: int = 300):
        self.settings = settings
        self.cache_ttl_seconds = cache_ttl_seconds
        self._db_cache: list[DatabaseInfo] = []
        self._db_cache_at: float = 0.0

    @property
    def headers(self) -> dict[str, str]:
        if not self.settings.notion_configured:
            raise ValueError("NOTION_API_KEY is not configured in .env")
        return {
            "Authorization": f"Bearer {self.settings.notion_api_key}",
            "Content-Type": "application/json",
            "Notion-Version": self.settings.notion_version,
        }

    def _load_pinned_ids(self) -> set[str]:
        pinned_file = self.settings.project_root / "config" / "pinned_databases.json"
        if not pinned_file.exists():
            return set()
        try:
            data = json.loads(pinned_file.read_text(encoding="utf-8"))
            return {str(x).replace("-", "").lower() for x in (data.get("pinned_database_ids") or [])}
        except Exception:
            return set()

    @staticmethod
    def _is_literature_db(name: str, prop_names: list[str]) -> bool:
        nl = (name or "").strip().lower()
        if "daily reading" in nl or "progress log" in nl:
            return False
        if any(h in nl for h in LITERATURE_NAME_HINTS):
            return True
        lower_props = {p.strip().lower() for p in prop_names}
        return len(lower_props & LITERATURE_PROP_HINTS) >= 3

    def list_databases(self, refresh: bool = False, include_all: bool = False) -> list[DatabaseInfo]:
        now = time.time()
        if refresh or not self._db_cache or (now - self._db_cache_at) >= self.cache_ttl_seconds:
            pinned_ids = self._load_pinned_ids()
            databases: list[DatabaseInfo] = []
            start_cursor: str | None = None

            while True:
                payload: dict[str, Any] = {
                    "filter": {"value": "database", "property": "object"},
                    "page_size": 100,
                }
                if start_cursor:
                    payload["start_cursor"] = start_cursor

                resp = requests.post(
                    f"{NOTION_API_BASE}/search",
                    headers=self.headers,
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                )
                resp.raise_for_status()
                data = resp.json()

                for db in data.get("results", []):
                    if db.get("archived") or db.get("in_trash"):
                        continue
                    title_parts = db.get("title") or []
                    name = "".join(t.get("plain_text", "") for t in title_parts).strip() or "Untitled Database"
                    icon_obj = db.get("icon") or {}
                    icon = icon_obj.get("emoji", "") if icon_obj.get("type") == "emoji" else ""
                    props = list((db.get("properties") or {}).keys())
                    clean_id = db["id"].replace("-", "").lower()
                    is_pinned = clean_id in pinned_ids
                    is_lit = is_pinned or self._is_literature_db(name, props)
                    databases.append(
                        DatabaseInfo(
                            id=db["id"],
                            name=name,
                            url=db.get("url", ""),
                            icon=icon,
                            properties=props,
                            is_literature=is_lit,
                            is_pinned=is_pinned,
                        )
                    )

                if not data.get("has_more"):
                    break
                start_cursor = data.get("next_cursor")

            databases.sort(key=lambda d: (not d.is_pinned, not d.is_literature, d.name.lower()))
            self._db_cache = databases
            self._db_cache_at = now

        if include_all:
            return list(self._db_cache)
        return [
            d
            for d in self._db_cache
            if d.is_pinned or d.name.strip().lower() not in NOISE_DB_NAMES
        ]

    def resolve_database(self, name_or_id: str) -> DatabaseInfo:
        """Resolve a database by UUID or by name (exact case-insensitive, then substring)."""
        target = name_or_id.strip()
        dbs = self.list_databases(refresh=True)

        # Match UUID (with or without hyphens)
        clean_target = target.replace("-", "").lower()
        if re.fullmatch(r"[0-9a-f]{32}", clean_target):
            for db in dbs:
                if db.id.replace("-", "").lower() == clean_target:
                    return db
            # Even if not in search cache, allow direct retrieve
            raw = self.retrieve_database(target)
            title_parts = raw.get("title") or []
            name = "".join(t.get("plain_text", "") for t in title_parts).strip() or "Untitled Database"
            return DatabaseInfo(id=raw["id"], name=name, url=raw.get("url", ""), properties=list(raw.get("properties", {}).keys()))

        # Exact name match
        exact = [db for db in dbs if db.name.lower() == target.lower()]
        if len(exact) == 1:
            return exact[0]

        # Substring match
        partial = [db for db in dbs if target.lower() in db.name.lower()]
        if len(partial) == 1:
            return partial[0]

        available = ", ".join(f'"{d.name}"' for d in dbs) or "(無已授權的 Database)"
        if len(partial) > 1:
            matched = ", ".join(f'"{d.name}"' for d in partial)
            raise ValueError(f'資料庫名稱 "{name_or_id}" 符合多個結果：{matched}。請輸入更完整的名稱。')
        raise ValueError(f'找不到名為 "{name_or_id}" 的 Notion Database。目前可用：{available}')

    def retrieve_database(self, database_id: str) -> dict[str, Any]:
        resp = requests.get(
            f"{NOTION_API_BASE}/databases/{database_id}",
            headers=self.headers,
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    def find_duplicate_page(
        self,
        database_id: str,
        props_schema: dict[str, Any],
        paper: PaperMetadata,
    ) -> dict[str, str] | None:
        """Check if a page with the same URL or DOI already exists in the target database."""
        filters: list[dict[str, Any]] = []
        if paper.url and paper.url.startswith(("http://", "https://")):
            for k, v in props_schema.items():
                if v.get("type") == "url" and k.strip().lower() in {"url", "link", "paper url", "連結", "網址"}:
                    filters.append({"property": k, "url": {"equals": paper.url}})
                    break
        if paper.doi:
            for k, v in props_schema.items():
                if v.get("type") == "rich_text" and "doi" in k.strip().lower():
                    filters.append({"property": k, "rich_text": {"equals": paper.doi}})
                    break

        if not filters:
            return None

        query_filter = filters[0] if len(filters) == 1 else {"or": filters}
        try:
            resp = requests.post(
                f"{NOTION_API_BASE}/databases/{database_id}/query",
                headers=self.headers,
                json={"filter": query_filter, "page_size": 1},
                timeout=REQUEST_TIMEOUT,
            )
            if resp.status_code != 200:
                return None
            results = resp.json().get("results") or []
            if results:
                return {"id": results[0]["id"], "url": results[0].get("url", "")}
        except requests.RequestException:
            return None
        return None

    def create_paper_page(
        self,
        database_id: str,
        paper: PaperMetadata,
        summary: SummaryResult | None = None,
        user_notes: str = "",
        user_tags: list[str] | None = None,
        local_pdf_filename: str | None = None,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        """Inspect target DB schema and create a paper page with mapped properties and rich blocks."""
        db_info = self.retrieve_database(database_id)
        props_schema = db_info.get("properties") or {}
        title_parts = db_info.get("title") or []
        db_name = "".join(t.get("plain_text", "") for t in title_parts).strip() or "Untitled Database"

        if not allow_duplicate:
            existing = self.find_duplicate_page(database_id, props_schema, paper)
            if existing:
                return {
                    "page_id": existing["id"],
                    "url": existing["url"],
                    "database_name": db_name,
                    "duplicate": True,
                }

        properties = build_dynamic_properties(
            props_schema=props_schema,
            paper=paper,
            summary=summary,
            user_tags=user_tags,
        )
        blocks = build_page_blocks(
            paper=paper,
            summary=summary,
            user_notes=user_notes,
            local_pdf_filename=local_pdf_filename,
        )

        first_batch = blocks[:MAX_BLOCKS_PER_REQUEST]
        remaining = blocks[MAX_BLOCKS_PER_REQUEST:]

        resp = requests.post(
            f"{NOTION_API_BASE}/pages",
            headers=self.headers,
            json={
                "parent": {"database_id": database_id},
                "properties": properties,
                "children": first_batch,
            },
            timeout=REQUEST_TIMEOUT,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Notion page creation failed ({resp.status_code}): {resp.text}")

        created = resp.json()
        page_id = created["id"]
        page_url = created.get("url", "")

        # Append any overflow blocks in batches of 100
        for i in range(0, len(remaining), MAX_BLOCKS_PER_REQUEST):
            batch = remaining[i : i + MAX_BLOCKS_PER_REQUEST]
            append_resp = requests.patch(
                f"{NOTION_API_BASE}/blocks/{page_id}/children",
                headers=self.headers,
                json={"children": batch},
                timeout=REQUEST_TIMEOUT,
            )
            if append_resp.status_code != 200:
                print(f"[Warn] Failed to append extra Notion blocks ({append_resp.status_code}): {append_resp.text}")
                break

        return {
            "page_id": page_id,
            "url": page_url,
            "database_name": db_name,
            "duplicate": False,
        }
