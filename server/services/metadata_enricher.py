from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import requests

from server.schemas import PaperMetadata
from server.services.html_parser import extract_arxiv_id, extract_year, normalize_doi
from server.services.institution_extractor import normalize_institutions, scan_pdf_for_institutions
from server.services.repo_finder import extract_repos_from_text, normalize_repo_url, scan_pdf_for_repos

API_HEADERS = {"User-Agent": "NotionPaperClipper/1.0 (local research tool)"}
REQUEST_TIMEOUT = 15


def _strip_jats(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        for idx in idxs:
            positions[idx] = word
    if not positions:
        return ""
    return " ".join(positions[i] for i in sorted(positions))


def _enrich_from_crossref(paper: PaperMetadata) -> bool:
    if not paper.doi:
        return False
    url = f"https://api.crossref.org/works/{quote(paper.doi, safe='')}"
    try:
        resp = requests.get(url, headers=API_HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return False
        msg = resp.json().get("message", {})
    except Exception:
        return False

    if not paper.title or paper.title.startswith(("http://", "https://", "DOI:")):
        titles = msg.get("title") or []
        if titles:
            paper.title = titles[0].strip()

    if not paper.authors:
        for author in msg.get("author", []):
            given = (author.get("given") or "").strip()
            family = (author.get("family") or "").strip()
            full = f"{given} {family}".strip() or (author.get("name") or "").strip()
            if full:
                paper.authors.append(full)

    if not paper.institutions:
        cr_affs = []
        for author in msg.get("author", []):
            for aff in author.get("affiliation") or []:
                if isinstance(aff, dict) and aff.get("name"):
                    cr_affs.append(str(aff["name"]).strip())
        if cr_affs:
            paper.institutions = normalize_institutions(cr_affs)

    if not paper.venue:
        containers = msg.get("container-title") or msg.get("short-container-title") or []
        if containers:
            paper.venue = containers[0].strip()

    if not paper.date:
        for date_field in ("published-print", "published-online", "issued", "created"):
            parts = (msg.get(date_field) or {}).get("date-parts") or []
            if parts and parts[0]:
                nums = [str(x).zfill(2) if idx > 0 else str(x) for idx, x in enumerate(parts[0])]
                paper.date = "-".join(nums)
                break

    if not paper.year:
        paper.year = extract_year(paper.date)

    if not paper.abstract and msg.get("abstract"):
        paper.abstract = _strip_jats(msg["abstract"])

    if not paper.volume and msg.get("volume"):
        paper.volume = str(msg["volume"])
    if not paper.issue and msg.get("issue"):
        paper.issue = str(msg["issue"])
    if not paper.pages and msg.get("page"):
        paper.pages = str(msg["page"])

    if paper.citations is None and isinstance(msg.get("is-referenced-by-count"), int):
        paper.citations = msg["is-referenced-by-count"]

    cr_type = (msg.get("type") or "").lower()
    if paper.paper_type in ("", "Article"):
        if "journal" in cr_type:
            paper.paper_type = "Journal"
        elif "proceedings" in cr_type:
            paper.paper_type = "Conference"
        elif "posted-content" in cr_type:
            paper.paper_type = "Preprint"

    return True


def _enrich_from_arxiv(paper: PaperMetadata) -> bool:
    if not paper.arxiv_id:
        return False
    clean_id = re.sub(r"v\d+$", "", paper.arxiv_id)
    url = f"http://export.arxiv.org/api/query?id_list={quote(clean_id)}"
    try:
        resp = requests.get(url, headers=API_HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return False
        root = ET.fromstring(resp.text)
    except Exception:
        return False

    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    entry = root.find("atom:entry", ns)
    if entry is None:
        return False

    title_el = entry.find("atom:title", ns)
    if title_el is not None and title_el.text:
        fetched_title = re.sub(r"\s+", " ", title_el.text).strip()
        if not paper.title or paper.title.startswith(("http", "[")) or "arXiv" in paper.title:
            paper.title = fetched_title

    if not paper.authors:
        for author_el in entry.findall("atom:author/atom:name", ns):
            if author_el.text and author_el.text.strip():
                paper.authors.append(author_el.text.strip())

    summary_el = entry.find("atom:summary", ns)
    if (not paper.abstract or len(paper.abstract) < 60) and summary_el is not None and summary_el.text:
        paper.abstract = re.sub(r"\s+", " ", summary_el.text).strip()

    pub_el = entry.find("atom:published", ns)
    if not paper.date and pub_el is not None and pub_el.text:
        paper.date = pub_el.text[:10]
    if not paper.year:
        paper.year = extract_year(paper.date)

    doi_el = entry.find("arxiv:doi", ns)
    if not paper.doi and doi_el is not None and doi_el.text:
        paper.doi = normalize_doi(doi_el.text)

    journal_el = entry.find("arxiv:journal_ref", ns)
    if journal_el is not None and journal_el.text and (not paper.venue or paper.venue == "arXiv"):
        paper.venue = journal_el.text.strip()
    elif not paper.venue:
        paper.venue = "arXiv"

    if not paper.pdf_url:
        paper.pdf_url = f"https://arxiv.org/pdf/{paper.arxiv_id}.pdf"
    if paper.paper_type in ("", "Article"):
        paper.paper_type = "Preprint"

    # Check arXiv comment field for official code links (very common on arXiv!)
    comment_el = entry.find("arxiv:comment", ns)
    if comment_el is not None and comment_el.text:
        found = extract_repos_from_text(comment_el.text, title=paper.title, context_bonus=45)
        for repo_u in sorted(found, key=lambda u: -found[u][0]):
            if repo_u not in paper.repo_urls:
                paper.repo_urls.append(repo_u)
        if not paper.repo_url and paper.repo_urls:
            paper.repo_url = paper.repo_urls[0]

    return True


def _enrich_from_pubmed(paper: PaperMetadata) -> bool:
    if not paper.pmid:
        return False
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={quote(paper.pmid)}&retmode=xml"
    try:
        resp = requests.get(url, headers=API_HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return False
        root = ET.fromstring(resp.text)
    except Exception:
        return False

    article = root.find(".//PubmedArticle/MedlineCitation/Article")
    if article is None:
        return False

    title_el = article.find("ArticleTitle")
    if (not paper.title or paper.title.startswith("http")) and title_el is not None:
        paper.title = "".join(title_el.itertext()).strip().rstrip(".")

    if not paper.authors:
        for auth in article.findall(".//AuthorList/Author"):
            fore = (auth.findtext("ForeName") or "").strip()
            last = (auth.findtext("LastName") or "").strip()
            collective = (auth.findtext("CollectiveName") or "").strip()
            name = f"{fore} {last}".strip() or collective
            if name:
                paper.authors.append(name)

    if not paper.institutions:
        pm_affs = [
            (el.text or "").strip()
            for el in article.findall(".//AuthorList/Author/AffiliationInfo/Affiliation")
            if el.text and el.text.strip()
        ]
        if pm_affs:
            paper.institutions = normalize_institutions(pm_affs)

    if not paper.abstract or len(paper.abstract) < 60:
        parts = []
        for ab in article.findall(".//Abstract/AbstractText"):
            label = ab.attrib.get("Label")
            text = "".join(ab.itertext()).strip()
            if text:
                parts.append(f"{label}: {text}" if label else text)
        if parts:
            paper.abstract = " ".join(parts)

    if not paper.venue:
        journal_title = article.findtext(".//Journal/Title") or article.findtext(".//Journal/ISOAbbreviation") or ""
        if journal_title:
            paper.venue = journal_title.strip()

    if not paper.date:
        year = article.findtext(".//Journal/JournalIssue/PubDate/Year") or article.findtext(".//ArticleDate/Year") or ""
        month = article.findtext(".//Journal/JournalIssue/PubDate/Month") or article.findtext(".//ArticleDate/Month") or ""
        day = article.findtext(".//Journal/JournalIssue/PubDate/Day") or article.findtext(".//ArticleDate/Day") or ""
        if year:
            paper.date = "-".join(p for p in (year, month, day) if p)
    if not paper.year:
        paper.year = extract_year(paper.date)

    for aid in root.findall(".//PubmedData/ArticleIdList/ArticleId"):
        id_type = (aid.attrib.get("IdType") or "").lower()
        val = (aid.text or "").strip()
        if id_type == "doi" and not paper.doi and val:
            paper.doi = normalize_doi(val)
        elif id_type == "pmc" and not paper.pmcid and val:
            paper.pmcid = val
            if not paper.pdf_url:
                paper.pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{val}/pdf/"

    if paper.paper_type in ("", "Article"):
        paper.paper_type = "Journal"
    return True


def _enrich_from_openalex(paper: PaperMetadata) -> bool:
    if not paper.doi:
        return False
    url = f"https://api.openalex.org/works/https://doi.org/{quote(paper.doi, safe='/')}"
    try:
        resp = requests.get(url, headers=API_HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return False
        data = resp.json()
    except Exception:
        return False

    if paper.citations is None and isinstance(data.get("cited_by_count"), int):
        paper.citations = data["cited_by_count"]

    if not paper.abstract:
        abstract = _reconstruct_openalex_abstract(data.get("abstract_inverted_index"))
        if abstract:
            paper.abstract = abstract

    if not paper.pdf_url:
        oa_url = (data.get("best_oa_location") or {}).get("pdf_url") or (data.get("open_access") or {}).get("oa_url")
        if oa_url:
            paper.pdf_url = oa_url

    if not paper.year and isinstance(data.get("publication_year"), int):
        paper.year = data["publication_year"]
    if not paper.date and data.get("publication_date"):
        paper.date = str(data["publication_date"])

    if not paper.institutions:
        oa_affs = []
        for authorship in data.get("authorships") or []:
            for inst in authorship.get("institutions") or []:
                if inst.get("display_name"):
                    oa_affs.append(str(inst["display_name"]).strip())
        if oa_affs:
            paper.institutions = normalize_institutions(oa_affs)

    return True


def generate_bibtex(paper: PaperMetadata) -> str:
    """Generate a clean BibTeX entry from paper metadata."""
    first_author = "paper"
    if paper.authors:
        tokens = re.split(r"[\s,]+", paper.authors[0].strip())
        # Prefer last token as surname unless "Surname, Given" format
        surname = paper.authors[0].split(",")[0].strip() if "," in paper.authors[0] else (tokens[-1] if tokens else "paper")
        first_author = re.sub(r"[^a-zA-Z0-9]", "", surname).lower() or "paper"

    year_str = str(paper.year or extract_year(paper.date) or "n.d.")
    title_words = [re.sub(r"[^a-zA-Z0-9]", "", w).lower() for w in paper.title.split()]
    stopwords = {"a", "an", "the", "of", "in", "on", "for", "to", "with", "and", "by", "from"}
    keyword = next((w for w in title_words if len(w) >= 3 and w not in stopwords), "work")
    cite_key = f"{first_author}{year_str}{keyword}"

    if paper.paper_type == "Conference":
        entry_type = "inproceedings"
        venue_field = "booktitle"
    elif paper.paper_type == "Preprint" and (paper.arxiv_id or paper.venue.lower() in {"arxiv", "biorxiv", "medrxiv"}):
        entry_type = "misc"
        venue_field = "howpublished"
    else:
        entry_type = "article"
        venue_field = "journal"

    def _esc(val: str) -> str:
        return val.replace("{", "\\{").replace("}", "\\}")

    fields: list[tuple[str, str]] = [("title", "{" + _esc(paper.title) + "}")]
    if paper.authors:
        fields.append(("author", " and ".join(_esc(a) for a in paper.authors)))
    if paper.venue:
        fields.append((venue_field, _esc(paper.venue)))
    if paper.year:
        fields.append(("year", str(paper.year)))
    if paper.volume:
        fields.append(("volume", paper.volume))
    if paper.issue:
        fields.append(("number", paper.issue))
    if paper.pages:
        fields.append(("pages", paper.pages))
    if paper.doi:
        fields.append(("doi", paper.doi))
    if paper.arxiv_id:
        fields.append(("eprint", paper.arxiv_id))
        fields.append(("archivePrefix", "arXiv"))
    if paper.url:
        fields.append(("url", paper.url))

    lines = [f"@{entry_type}{{{cite_key},"]
    for idx, (k, v) in enumerate(fields):
        comma = "," if idx < len(fields) - 1 else ""
        lines.append(f"  {k} = {{{v}}}{comma}")
    lines.append("}")
    return "\n".join(lines)


def enrich_metadata(
    paper: PaperMetadata,
    *,
    scan_pdf_for_repo: bool = True,
    local_pdf_path: str | None = None,
) -> PaperMetadata:
    """Fill missing paper fields via Crossref, arXiv, PubMed, OpenAlex, and optional PDF repo scan."""
    paper.doi = normalize_doi(paper.doi)
    if not paper.arxiv_id:
        paper.arxiv_id = extract_arxiv_id(paper.url) or extract_arxiv_id(paper.pdf_url or "")
    if not paper.year and paper.date:
        paper.year = extract_year(paper.date)

    # Normalize any user/extension-provided repo URL
    if paper.repo_url:
        norm = normalize_repo_url(paper.repo_url)
        if norm:
            paper.repo_url = norm[0]
            if paper.repo_url not in paper.repo_urls:
                paper.repo_urls.insert(0, paper.repo_url)

    needs_core = (
        not paper.abstract
        or len(paper.abstract) < 80
        or not paper.authors
        or not paper.venue
        or not paper.year
    )

    if paper.arxiv_id and (needs_core or not paper.pdf_url or not paper.repo_url):
        if _enrich_from_arxiv(paper):
            paper.source_enriched.append("arXiv")

    if paper.pmid and (not paper.abstract or len(paper.abstract) < 80 or not paper.doi or not paper.authors):
        if _enrich_from_pubmed(paper):
            paper.source_enriched.append("PubMed")

    if paper.doi and (
        not paper.abstract
        or len(paper.abstract) < 80
        or not paper.authors
        or not paper.venue
        or not paper.year
        or paper.citations is None
    ):
        if _enrich_from_crossref(paper):
            paper.source_enriched.append("Crossref")

    if paper.doi and (
        not paper.abstract
        or len(paper.abstract) < 80
        or paper.citations is None
        or not paper.pdf_url
        or not paper.institutions
    ):
        if _enrich_from_openalex(paper):
            paper.source_enriched.append("OpenAlex")

    # Normalize any user/extension-provided institutions
    if paper.institutions:
        paper.institutions = normalize_institutions(paper.institutions)

    # Also check enriched abstract for repo URLs if still missing
    if not paper.repo_url and paper.abstract:
        abs_repos = extract_repos_from_text(paper.abstract, title=paper.title, context_bonus=40)
        for repo_u in sorted(abs_repos, key=lambda u: -abs_repos[u][0]):
            if repo_u not in paper.repo_urls:
                paper.repo_urls.append(repo_u)
        if paper.repo_urls:
            paper.repo_url = paper.repo_urls[0]

    # Lightweight PDF scan for missing repo URL and/or missing institutions (never sent to LLM)
    if scan_pdf_for_repo:
        use_local = bool(local_pdf_path)
        pdf_target = local_pdf_path if use_local else paper.pdf_url
        if pdf_target and not paper.repo_url:
            pdf_repos = scan_pdf_for_repos(pdf_target, title=paper.title, allow_local_file=use_local)
            for repo_u in pdf_repos:
                if repo_u not in paper.repo_urls:
                    paper.repo_urls.append(repo_u)
            if paper.repo_urls:
                paper.repo_url = paper.repo_urls[0]
                paper.source_enriched.append("PDF-RepoScan")
        if pdf_target and not paper.institutions:
            pdf_insts = scan_pdf_for_institutions(pdf_target, allow_local_file=use_local)
            if pdf_insts:
                paper.institutions = pdf_insts
                paper.source_enriched.append("PDF-InstScan")

    if not paper.year and paper.date:
        paper.year = extract_year(paper.date)

    paper.bibtex = generate_bibtex(paper)
    return paper
