from __future__ import annotations

import html as html_lib
import io
import re
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup, Tag

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MAX_PDF_BYTES = 25 * 1024 * 1024  # 25 MB safety cap

REPO_URL_RE = re.compile(
    r"https?://(?:www\.)?"
    r"(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|huggingface\.co)"
    r"/[^\s\"'<>)\]\},;]+",
    re.IGNORECASE,
)

BLOCKED_OWNERS = {
    "features", "pricing", "about", "login", "signup", "join", "sponsors",
    "topics", "explore", "marketplace", "enterprise", "security", "contact",
    "orgs", "settings", "notifications", "site", "collections", "events",
    "trending", "readme", "customer-stories", "solutions", "team", "edu",
    "docs", "blog", "papers", "search", "new", "organizations",
    # Publisher / aggregator accounts
    "nature", "springernature", "springer", "elsevier", "wiley",
    "arxiv", "openreview", "ncbi", "nih", "pubmed", "biorxiv", "medrxiv",
    "ieee", "acm", "crossref", "ourresearch",
}

BLOCKED_REPOS = {
    "issues", "pulls", "actions", "projects", "wiki", "security", "insights",
    "releases", "stargazers", "forks", "followers", "following", "repositories",
}

CODE_AVAIL_RE = re.compile(
    r"\b(code\s+availability|data\s+and\s+code|code\s+and\s+data|software\s+availability|code\s+&\s+data)\b",
    re.IGNORECASE,
)
REFERENCES_RE = re.compile(r"\b(references|bibliography|works\s+cited)\b", re.IGNORECASE)
OFFICIAL_CUE_RE = re.compile(
    r"\b(our\s+code|code\s+is\s+available|code\s+available|source\s+code|official\s+(?:code|repo|implementation)|"
    r"implementation\s+is\s+available|publicly\s+available\s+at|available\s+at\s+github|github\s+repository|codebase)\b",
    re.IGNORECASE,
)

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "to", "with", "and", "by", "from",
    "via", "using", "based", "towards", "toward", "end", "model", "models",
    "learning", "deep", "neural", "network", "networks", "research", "study",
    "analysis", "method", "approach", "framework", "system", "data",
}


def normalize_repo_url(raw_url: str) -> tuple[str, int] | None:
    """Validate & normalize a code repository URL, returning (clean_url, platform_score) or None."""
    if not raw_url:
        return None
    cleaned = html_lib.unescape(raw_url).strip()
    # Strip trailing punctuation or HTML entity remnants
    cleaned = re.split(r"[\s<>\"'\)\]\},;]", cleaned)[0].rstrip(".,:;/)")
    if not cleaned.startswith(("http://", "https://")):
        return None

    parsed = urlparse(cleaned)
    host = parsed.netloc.lower().removeprefix("www.")
    parts = [p for p in parsed.path.split("/") if p]

    if host in {"github.com", "gitlab.com", "bitbucket.org", "codeberg.org"}:
        if len(parts) < 2:
            return None
        owner, repo = parts[0], parts[1].removesuffix(".git")
        if owner.lower() in BLOCKED_OWNERS or repo.lower() in BLOCKED_REPOS:
            return None
        if not re.match(r"^[A-Za-z0-9_.-]+$", owner) or not re.match(r"^[A-Za-z0-9_.-]+$", repo):
            return None
        platform_score = 15 if host == "github.com" else (14 if host == "gitlab.com" else 12)
        return f"https://{host}/{owner}/{repo}", platform_score

    if host == "huggingface.co":
        if len(parts) < 2:
            return None
        # Support huggingface.co/<owner>/<repo> AND huggingface.co/(spaces|datasets|models)/<owner>/<repo>
        if parts[0].lower() in {"spaces", "datasets", "models"}:
            if len(parts) < 3:
                return None
            kind, owner, repo = parts[0].lower(), parts[1], parts[2]
            if owner.lower() in BLOCKED_OWNERS:
                return None
            return f"https://huggingface.co/{kind}/{owner}/{repo}", 6
        owner, repo = parts[0], parts[1]
        if owner.lower() in BLOCKED_OWNERS:
            return None
        return f"https://huggingface.co/{owner}/{repo}", 6

    return None


def _title_tokens(title: str) -> set[str]:
    tokens = set()
    for tok in re.findall(r"[A-Za-z0-9]+", (title or "").lower()):
        if len(tok) >= 3 and tok not in STOPWORDS:
            tokens.add(tok)
    return tokens


def _title_overlap_bonus(repo_url: str, title_toks: set[str]) -> int:
    if not title_toks:
        return 0
    path = urlparse(repo_url).path.lower()
    repo_tokens = set(re.findall(r"[a-z0-9]+", path))
    overlap = repo_tokens & title_toks
    return min(20, len(overlap) * 10)


def _rank_candidates(scores: dict[str, int], ref_only: set[str]) -> list[str]:
    if not scores:
        return []
    # If we have any non-reference candidates with positive score, drop reference-only links
    non_ref = {u: s for u, s in scores.items() if u not in ref_only and s > 0}
    pool = non_ref if non_ref else {u: s for u, s in scores.items() if s > 0}
    return [u for u, _ in sorted(pool.items(), key=lambda kv: (-kv[1], kv[0]))]


def _classify_element_section(el: Tag) -> tuple[int, bool]:
    """Inspect ancestor/heading context of an HTML tag. Returns (context_bonus, is_reference)."""
    cur: Tag | None = el
    depth = 0
    while cur is not None and depth < 12:
        attrs_text = " ".join(
            [
                cur.get("id") or "",
                cur.get("data-title") or "",
                " ".join(cur.get("class") or []) if isinstance(cur.get("class"), list) else str(cur.get("class") or ""),
                cur.get("aria-label") or "",
            ]
        )
        if CODE_AVAIL_RE.search(attrs_text):
            return 55, False
        if REFERENCES_RE.search(attrs_text) or "bib" in (cur.get("id") or "").lower():
            return -45, True
        if "abstract" in attrs_text.lower():
            return 40, False

        # Check immediate section heading if inside <section> or <article>
        if cur.name in {"section", "div"}:
            heading = cur.find(["h1", "h2", "h3", "h4"], recursive=False)
            if heading:
                h_txt = heading.get_text(" ", strip=True)
                if CODE_AVAIL_RE.search(h_txt):
                    return 55, False
                if REFERENCES_RE.search(h_txt):
                    return -45, True
                if "abstract" in h_txt.lower():
                    return 40, False

        cur = cur.parent if isinstance(cur.parent, Tag) else None
        depth += 1
    return 0, False


def extract_repos_from_text(
    text: str,
    *,
    title: str = "",
    context_bonus: int = 0,
    is_reference: bool = False,
) -> dict[str, tuple[int, bool]]:
    """Extract and score repo URLs from plain text."""
    results: dict[str, tuple[int, bool]] = {}
    if not text:
        return results
    title_toks = _title_tokens(title)

    for m in REPO_URL_RE.finditer(text):
        norm = normalize_repo_url(m.group(0))
        if not norm:
            continue
        url, platform_score = norm
        start = max(0, m.start() - 160)
        end = min(len(text), m.end() + 100)
        window = text[start:end]

        score = platform_score + context_bonus + _title_overlap_bonus(url, title_toks)
        if OFFICIAL_CUE_RE.search(window):
            score += 25
        if CODE_AVAIL_RE.search(window):
            score += 35

        prev = results.get(url)
        if prev is None or score > prev[0]:
            results[url] = (score, is_reference and (prev[1] if prev else True))
    return results


def extract_repos_from_html(html: str, *, title: str = "", abstract: str = "") -> list[str]:
    """Scan an article HTML document for official code repositories, ranked by semantic context."""
    if not html and not abstract:
        return []

    title_toks = _title_tokens(title)
    scores: dict[str, int] = {}
    ref_only: set[str] = set()

    def _record(url: str, score: int, is_ref: bool) -> None:
        if url not in scores:
            scores[url] = score
            if is_ref:
                ref_only.add(url)
        else:
            if score > scores[url]:
                scores[url] = score
            if not is_ref and url in ref_only:
                ref_only.discard(url)

    # 1. Abstract text first (high trust)
    for url, (sc, is_ref) in extract_repos_from_text(abstract, title=title, context_bonus=40).items():
        _record(url, sc, is_ref)

    if html:
        soup = BeautifulSoup(html, "lxml")

        # 2. Anchor tags with DOM section classification
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not REPO_URL_RE.match(href):
                continue
            norm = normalize_repo_url(href)
            if not norm:
                continue
            url, platform_score = norm
            ctx_bonus, is_ref = _classify_element_section(a)
            parent_text = a.parent.get_text(" ", strip=True)[:300] if a.parent else ""
            cue_bonus = 25 if OFFICIAL_CUE_RE.search(parent_text) else 0
            total = platform_score + ctx_bonus + cue_bonus + _title_overlap_bonus(url, title_toks)
            _record(url, total, is_ref)

        # 3. Text-only repo URLs inside Code availability / Abstract / body paragraphs
        for sec in soup.find_all(["section", "div", "p", "blockquote"]):
            if sec.name == "div" and len(sec.find_all("div")) > 5:
                continue
            txt = sec.get_text(" ", strip=True)
            if "github.com" not in txt.lower() and "gitlab.com" not in txt.lower() and "huggingface.co" not in txt.lower():
                continue
            ctx_bonus, is_ref = _classify_element_section(sec)
            for url, (sc, _) in extract_repos_from_text(txt, title=title, context_bonus=ctx_bonus, is_reference=is_ref).items():
                _record(url, sc, is_ref)

    return _rank_candidates(scores, ref_only)


def _extract_pdf_page_uris(page) -> list[str]:
    uris: list[str] = []
    annots = page.get("/Annots")
    if not annots:
        return uris
    try:
        annot_list = annots.get_object() if hasattr(annots, "get_object") else annots
        for annot_ref in annot_list:
            annot = annot_ref.get_object() if hasattr(annot_ref, "get_object") else annot_ref
            if not isinstance(annot, dict):
                continue
            action = annot.get("/A")
            if action is None:
                continue
            action_obj = action.get_object() if hasattr(action, "get_object") else action
            if isinstance(action_obj, dict) and action_obj.get("/URI"):
                uris.append(str(action_obj["/URI"]))
    except Exception:
        pass
    return uris


def scan_pdf_bytes_for_repos(pdf_bytes: bytes, *, title: str = "") -> list[str]:
    """Scan raw PDF bytes with pypdf ONLY to extract code repository URLs (never sent to LLM)."""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        return []
    try:
        from pypdf import PdfReader
    except ImportError:
        return []

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception:
        return []

    total_pages = len(reader.pages)
    if total_pages == 0:
        return []

    title_toks = _title_tokens(title)
    scores: dict[str, int] = {}
    ref_only: set[str] = set()

    def _record(url: str, score: int, is_ref: bool) -> None:
        if url not in scores:
            scores[url] = score
            if is_ref:
                ref_only.add(url)
        else:
            if score > scores[url]:
                scores[url] = score
            if not is_ref and url in ref_only:
                ref_only.discard(url)

    # Scan first 3 pages, last 4 pages, and up to 15 pages total for speed
    page_indices = list(range(total_pages))
    if total_pages > 16:
        selected = sorted(set(list(range(min(4, total_pages))) + list(range(max(0, total_pages - 5), total_pages))))
    else:
        selected = page_indices

    in_references = False
    for idx in selected:
        page = reader.pages[idx]
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""

        # Track whether we have entered the References section (unless Code availability appears on same page)
        has_code_avail = bool(CODE_AVAIL_RE.search(text))
        if has_code_avail:
            in_references = False
        elif idx >= 2 and re.search(r"(?:^|\n)\s*(?:References|Bibliography)\s*(?:\n|$)", text, re.IGNORECASE):
            in_references = True

        # Page position bonus: page 1-2 footnotes/abstract and Code availability sections rank highest
        if has_code_avail:
            page_bonus = 50
            page_is_ref = False
        elif idx == 0:
            page_bonus = 40
            page_is_ref = False
        elif idx == 1:
            page_bonus = 25
            page_is_ref = False
        elif in_references:
            page_bonus = -40
            page_is_ref = True
        else:
            page_bonus = 10
            page_is_ref = False

        # 1. Hyperlink annotations (/URI) — catches clickable links even when text only says "here"
        for uri in _extract_pdf_page_uris(page):
            norm = normalize_repo_url(uri)
            if not norm:
                continue
            url, platform_score = norm
            score = platform_score + page_bonus + 10 + _title_overlap_bonus(url, title_toks)
            _record(url, score, page_is_ref)

        # 2. Plain text URLs on page
        # Split around References heading if both body and references are on the same page
        ref_split = re.split(r"(?:^|\n)\s*(?:References|Bibliography)\s*(?:\n|$)", text, maxsplit=1, flags=re.IGNORECASE)
        body_part = ref_split[0]
        ref_part = ref_split[1] if len(ref_split) > 1 else ""

        for url, (sc, is_ref) in extract_repos_from_text(
            body_part, title=title, context_bonus=page_bonus, is_reference=page_is_ref
        ).items():
            _record(url, sc, is_ref)

        if ref_part:
            ref_bonus = 45 if CODE_AVAIL_RE.search(ref_part) else -40
            ref_flag = not bool(CODE_AVAIL_RE.search(ref_part))
            for url, (sc, is_ref) in extract_repos_from_text(
                ref_part, title=title, context_bonus=ref_bonus, is_reference=ref_flag
            ).items():
                _record(url, sc, is_ref)

    return _rank_candidates(scores, ref_only)


def scan_pdf_for_repos(pdf_source: str | Path, *, title: str = "", timeout: int = 30) -> list[str]:
    """Scan a local PDF file or open-access PDF URL for code repository URLs (never sent to LLM)."""
    if not pdf_source:
        return []
    src_str = str(pdf_source).strip()

    # Local PDF file
    local = Path(src_str).expanduser()
    if local.exists() and local.is_file():
        try:
            return scan_pdf_bytes_for_repos(local.read_bytes(), title=title)
        except Exception:
            return []

    # Open-access HTTP/HTTPS PDF URL
    if src_str.startswith(("http://", "https://")):
        try:
            resp = requests.get(
                src_str,
                headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*"},
                timeout=timeout,
                stream=True,
                allow_redirects=True,
            )
            if resp.status_code != 200:
                return []
            buf = bytearray()
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                if not buf and not chunk.startswith(b"%PDF"):
                    return []
                buf.extend(chunk)
                if len(buf) > MAX_PDF_BYTES:
                    return []
            return scan_pdf_bytes_for_repos(bytes(buf), title=title)
        except Exception:
            return []

    return []
