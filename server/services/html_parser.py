from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from server.schemas import PaperMetadata
from server.services.institution_extractor import normalize_institutions
from server.services.repo_finder import extract_repos_from_html

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

ARXIV_ID_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf|html)/|arXiv:)([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/[0-9]{7}(?:v\d+)?)", re.I)
DOI_RE = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")
PUBMED_URL_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", re.I)
PMC_URL_RE = re.compile(r"pmc\.ncbi\.nlm\.nih\.gov/articles/(PMC\d+)|ncbi\.nlm\.nih\.gov/pmc/articles/(PMC\d+)", re.I)
YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def _clean_text(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def extract_year(date_str: str) -> int | None:
    if not date_str:
        return None
    m = YEAR_RE.search(date_str)
    return int(m.group(1)) if m else None


def normalize_doi(raw: str | None) -> str:
    if not raw:
        return ""
    val = raw.strip()
    val = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", val, flags=re.I)
    val = re.sub(r"^doi:\s*", "", val, flags=re.I)
    m = DOI_RE.search(val)
    if m:
        return m.group(1).rstrip(".,;)")
    return val.rstrip(".,;)")


def extract_arxiv_id(text: str | None) -> str:
    if not text:
        return ""
    m = ARXIV_ID_RE.search(text)
    if m:
        return m.group(1).removesuffix(".pdf")
    return ""


def _get_meta_values(soup: BeautifulSoup, names: list[str]) -> list[str]:
    target = {n.lower() for n in names}
    values: list[str] = []
    for tag in soup.find_all("meta"):
        key = (tag.get("name") or tag.get("property") or "").strip().lower()
        if key in target:
            content = _clean_text(tag.get("content"))
            if content and content not in values:
                values.append(content)
    return values


def _parse_json_ld(soup: BeautifulSoup) -> dict:
    scholarly_types = {"ScholarlyArticle", "Article", "MedicalScholarlyArticle", "Report"}
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        expanded: list[dict] = []
        for item in items:
            if isinstance(item, dict):
                if "@graph" in item and isinstance(item["@graph"], list):
                    expanded.extend(x for x in item["@graph"] if isinstance(x, dict))
                else:
                    expanded.append(item)
        for obj in expanded:
            t = obj.get("@type")
            types = set(t) if isinstance(t, list) else {t}
            if types & scholarly_types:
                return obj
    return {}


def parse_paper_html(html: str, url: str = "") -> PaperMetadata:
    """Extract scholarly article metadata from an HTML document."""
    soup = BeautifulSoup(html, "lxml")

    # Resolve canonical URL if none given
    if not url:
        canonical = soup.find("link", attrs={"rel": lambda r: r and "canonical" in r})
        if canonical and canonical.get("href"):
            url = canonical["href"].strip()
        else:
            og_urls = _get_meta_values(soup, ["og:url", "citation_abstract_html_url", "citation_fulltext_html_url"])
            if og_urls:
                url = og_urls[0]

    json_ld = _parse_json_ld(soup)

    # 1. Title
    title_candidates = _get_meta_values(soup, ["citation_title", "dc.title", "dcterms.title", "og:title", "twitter:title"])
    title = title_candidates[0] if title_candidates else ""
    if not title and isinstance(json_ld.get("headline") or json_ld.get("name"), str):
        title = _clean_text(json_ld.get("headline") or json_ld.get("name"))
    if not title:
        h1 = soup.find("h1")
        title = _clean_text(h1.get_text(" ", strip=True)) if h1 else ""
    if not title and soup.title:
        title = _clean_text(soup.title.get_text(" ", strip=True))

    # Clean common title prefixes/suffixes (e.g., arXiv "[2305.10601] ...")
    title = re.sub(r"^Title:\s*", "", title, flags=re.I)

    # 2. Authors
    authors = _get_meta_values(soup, ["citation_author", "dc.creator", "dcterms.creator"])
    if not authors:
        authors_raw = _get_meta_values(soup, ["citation_authors", "author"])
        for entry in authors_raw:
            parts = [p.strip() for p in re.split(r";|,(?=\s*[A-Z])", entry) if p.strip()]
            authors.extend(parts)
    if not authors and json_ld.get("author"):
        raw_authors = json_ld["author"]
        if not isinstance(raw_authors, list):
            raw_authors = [raw_authors]
        for a in raw_authors:
            if isinstance(a, dict) and a.get("name"):
                authors.append(_clean_text(str(a["name"])))
            elif isinstance(a, str):
                authors.append(_clean_text(a))
    # Deduplicate preserving order
    seen_authors: set[str] = set()
    clean_authors: list[str] = []
    for a in authors:
        if a and a not in seen_authors:
            seen_authors.add(a)
            clean_authors.append(a)

    # 2b. Author Institutions / Affiliations (Big Tech / Universities / Research Labs)
    raw_affiliations = _get_meta_values(soup, ["citation_author_institution", "citation_institution"])
    if json_ld.get("author"):
        raw_authors_ld = json_ld["author"]
        if not isinstance(raw_authors_ld, list):
            raw_authors_ld = [raw_authors_ld]
        for a in raw_authors_ld:
            if not isinstance(a, dict):
                continue
            affs = a.get("affiliation")
            if not affs:
                continue
            if not isinstance(affs, list):
                affs = [affs]
            for aff in affs:
                if isinstance(aff, dict) and aff.get("name"):
                    raw_affiliations.append(_clean_text(str(aff["name"])))
                elif isinstance(aff, str):
                    raw_affiliations.append(_clean_text(aff))
    if not raw_affiliations:
        for sel in [
            ".c-article-author-affiliation__address",
            ".affiliations li",
            ".author-affiliation",
            ".affiliation-list li",
        ]:
            for el in soup.select(sel):
                txt = _clean_text(el.get_text(" ", strip=True))
                if txt:
                    raw_affiliations.append(txt)
    institutions = normalize_institutions(raw_affiliations)

    # 3. Date & Year
    dates = _get_meta_values(
        soup,
        [
            "citation_publication_date",
            "citation_date",
            "citation_online_date",
            "dc.date",
            "dcterms.issued",
            "article:published_time",
        ],
    )
    date = dates[0] if dates else _clean_text(str(json_ld.get("datePublished", "")))
    year = extract_year(date)

    # 4. Venue & Paper Type
    journals = _get_meta_values(soup, ["citation_journal_title", "citation_journal_abbrev"])
    conferences = _get_meta_values(soup, ["citation_conference_title", "citation_inbook_title"])
    venue = journals[0] if journals else (conferences[0] if conferences else "")
    paper_type = ""
    if journals:
        paper_type = "Journal"
    elif conferences:
        paper_type = "Conference"

    # 5. Identifiers: DOI, PMID, PMCID, arXiv ID
    dois = _get_meta_values(soup, ["citation_doi", "dc.identifier", "prism.doi"])
    doi = ""
    for d in dois:
        if "10." in d:
            doi = normalize_doi(d)
            break
    if not doi and isinstance(json_ld.get("identifier"), str) and "10." in json_ld["identifier"]:
        doi = normalize_doi(json_ld["identifier"])

    pmids = _get_meta_values(soup, ["citation_pmid", "ncbi_uid"])
    pmid = pmids[0] if pmids else ""
    if not pmid and url:
        m = PUBMED_URL_RE.search(url)
        if m:
            pmid = m.group(1)

    pmcid = ""
    if url:
        m = PMC_URL_RE.search(url)
        if m:
            pmcid = m.group(1) or m.group(2) or ""

    arxiv_vals = _get_meta_values(soup, ["citation_arxiv_id"])
    arxiv_id = arxiv_vals[0] if arxiv_vals else extract_arxiv_id(url)
    if not arxiv_id:
        for val in _get_meta_values(soup, ["citation_pdf_url", "citation_abstract_html_url"]):
            found = extract_arxiv_id(val)
            if found:
                arxiv_id = found
                break

    # 6. Abstract
    abstracts = _get_meta_values(soup, ["citation_abstract", "dc.description", "dcterms.abstract"])
    abstract = abstracts[0] if abstracts else ""
    if not abstract and isinstance(json_ld.get("abstract"), str):
        abstract = _clean_text(json_ld["abstract"])

    # 7. PDF URL
    pdfs = _get_meta_values(soup, ["citation_pdf_url"])
    pdf_url: str | None = pdfs[0] if pdfs else None
    if pdf_url and url:
        pdf_url = urljoin(url, pdf_url)

    # 8. Volume / Issue / Pages
    volume = (_get_meta_values(soup, ["citation_volume"]) or [""])[0]
    issue = (_get_meta_values(soup, ["citation_issue"]) or [""])[0]
    first_page = (_get_meta_values(soup, ["citation_firstpage"]) or [""])[0]
    last_page = (_get_meta_values(soup, ["citation_lastpage"]) or [""])[0]
    pages = f"{first_page}-{last_page}" if first_page and last_page else first_page

    # 9. Site-specific enhancements
    host = urlparse(url).netloc.lower() if url else ""

    # arXiv
    if "arxiv.org" in host or arxiv_id:
        if not venue:
            venue = "arXiv"
        if not paper_type:
            paper_type = "Preprint"
        if arxiv_id and not pdf_url:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        if not abstract:
            abs_block = soup.select_one("blockquote.abstract")
            if abs_block:
                abstract = re.sub(r"^Abstract:\s*", "", _clean_text(abs_block.get_text(" ", strip=True)), flags=re.I)

    # PubMed
    if "pubmed.ncbi.nlm.nih.gov" in host:
        if not abstract:
            abs_el = soup.select_one("#eng-abstract, .abstract-content")
            if abs_el:
                abstract = _clean_text(abs_el.get_text(" ", strip=True))
        if not clean_authors:
            for a in soup.select(".authors-list a.full-name"):
                name = _clean_text(a.get_text(" ", strip=True))
                if name and name not in clean_authors:
                    clean_authors.append(name)
        if not venue:
            j_el = soup.select_one("#full-view-journal-trigger")
            if j_el:
                venue = _clean_text(j_el.get_text(" ", strip=True))
        if not doi:
            doi_el = soup.select_one(".citation-doi, a.id-link[href*='doi.org']")
            if doi_el:
                doi = normalize_doi(doi_el.get_text(" ", strip=True) or doi_el.get("href", ""))
        if not pdf_url:
            pmc_link = soup.select_one("a[href*='pmc/articles/PMC'], a[href*='pmc.ncbi.nlm.nih.gov/articles/PMC']")
            if pmc_link and pmc_link.get("href"):
                m = PMC_URL_RE.search(pmc_link["href"])
                if m:
                    pmcid = pmcid or m.group(1) or m.group(2) or ""
                    pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/"

    # bioRxiv / medRxiv
    if "biorxiv.org" in host or "medrxiv.org" in host:
        if not venue:
            venue = "bioRxiv" if "biorxiv.org" in host else "medRxiv"
        if not paper_type:
            paper_type = "Preprint"
        if not pdf_url and url:
            clean_url = url.split("?")[0].rstrip("/")
            if not clean_url.endswith(".full.pdf"):
                pdf_url = f"{clean_url}.full.pdf"

    # OpenReview
    if "openreview.net" in host:
        if not paper_type:
            paper_type = "Conference"
        if not pdf_url and "forum?id=" in url:
            pdf_url = url.replace("/forum?", "/pdf?")
        if not abstract:
            for note_field in soup.select(".note-content-field"):
                if "abstract" in note_field.get_text(" ", strip=True).lower():
                    val_el = note_field.find_next_sibling(class_="note-content-value")
                    if val_el:
                        abstract = _clean_text(val_el.get_text(" ", strip=True))
                        break

    # Generic fallback for abstract from description meta tag or common DOM selectors
    if not abstract:
        for selector in [
            "section#Abs1 .c-article-section__content",
            "#abstracts .abstract",
            "div.abstractSection",
            "div.abstract",
            "section.abstract",
        ]:
            el = soup.select_one(selector)
            if el:
                candidate = _clean_text(el.get_text(" ", strip=True))
                if len(candidate) > 60:
                    abstract = re.sub(r"^Abstract[:\s]*", "", candidate, flags=re.I)
                    break

    if not abstract:
        descs = _get_meta_values(soup, ["description", "og:description"])
        if descs:
            abstract = descs[0]

    # Generic fallback for PDF link in anchor tags
    if not pdf_url and url:
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = a.get_text(" ", strip=True).lower()
            if href.lower().endswith(".pdf") or ("download pdf" in text) or ("pdf" == text):
                pdf_url = urljoin(url, href)
                break

    # Extract official code repository links (GitHub / GitLab / HuggingFace / etc.)
    repo_urls = extract_repos_from_html(html, title=title, abstract=abstract)
    repo_url = repo_urls[0] if repo_urls else None

    return PaperMetadata(
        title=title or url or "Untitled Paper",
        authors=clean_authors,
        institutions=institutions,
        date=date,
        year=year,
        venue=venue,
        doi=doi,
        pmid=pmid,
        pmcid=pmcid,
        arxiv_id=arxiv_id,
        abstract=abstract,
        url=url,
        pdf_url=pdf_url,
        repo_url=repo_url,
        repo_urls=repo_urls,
        paper_type=paper_type or "Article",
        volume=volume,
        issue=issue,
        pages=pages,
    )


def fetch_and_parse_source(source: str, timeout: int = 30) -> PaperMetadata:
    """Parse paper metadata from a URL, local HTML file path, DOI, or arXiv ID."""
    source_str = source.strip()

    # 1. Local HTML file
    local_path = Path(source_str).expanduser()
    if local_path.exists() and local_path.is_file():
        html = local_path.read_text(encoding="utf-8", errors="replace")
        meta = parse_paper_html(html, url="")
        if not meta.url:
            meta.url = local_path.resolve().as_uri()
        return meta

    # 2. Bare DOI (e.g. 10.1038/s41586-021-03819-2)
    if re.match(r"^10\.\d{4,9}/", source_str):
        doi = normalize_doi(source_str)
        url = f"https://doi.org/{doi}"
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200 and "text/html" in resp.headers.get("Content-Type", ""):
                meta = parse_paper_html(resp.text, url=resp.url)
                if not meta.doi:
                    meta.doi = doi
                return meta
        except requests.RequestException:
            pass
        return PaperMetadata(title=f"DOI:{doi}", doi=doi, url=url, paper_type="Article")

    # 3. Bare arXiv ID (e.g. arXiv:2305.10601 or 2305.10601)
    if re.match(r"^(?:arXiv:)?\d{4}\.\d{4,5}(?:v\d+)?$", source_str, re.I):
        arxiv_id = re.sub(r"^arXiv:", "", source_str, flags=re.I)
        source_str = f"https://arxiv.org/abs/{arxiv_id}"

    # 4. Direct arXiv PDF URL -> convert to /abs/ page for clean metadata
    if "arxiv.org/pdf/" in source_str:
        arxiv_id = extract_arxiv_id(source_str)
        if arxiv_id:
            source_str = f"https://arxiv.org/abs/{arxiv_id}"

    # 5. HTTP/HTTPS URL
    if source_str.startswith(("http://", "https://")):
        resp = requests.get(
            source_str,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            allow_redirects=True,
        )
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "").lower()
        if "pdf" in content_type:
            arxiv_id = extract_arxiv_id(resp.url)
            return PaperMetadata(
                title=Path(urlparse(resp.url).path).stem or resp.url,
                arxiv_id=arxiv_id,
                url=resp.url,
                pdf_url=resp.url,
                paper_type="Preprint" if arxiv_id else "Article",
            )
        return parse_paper_html(resp.text, url=resp.url)

    raise ValueError(f"Unsupported paper source (expected URL, local HTML file, DOI, or arXiv ID): {source}")
