from __future__ import annotations

import io
import re
from pathlib import Path

import requests

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MAX_PDF_BYTES = 25 * 1024 * 1024

# Ordered list of (canonical_name, list_of_regex_patterns)
# Specific names come before broader ones (e.g., Google DeepMind before Google Research).
CANONICAL_INSTITUTIONS: list[tuple[str, list[str]]] = [
    # Major AI / Tech Companies & Labs
    ("Google DeepMind", [r"\bgoogle\s+deepmind\b", r"\bdeepmind\b", r"@deepmind\.com\b"]),
    ("Google Research", [r"\bgoogle\s+research\b", r"\bgoogle\s+brain\b", r"\bgoogle\s+cloud\s+ai\b", r"\bgoogle\b", r"@google\.com\b"]),
    ("OpenAI", [r"\bopenai\b", r"@openai\.com\b"]),
    ("Anthropic", [r"\banthropic\b", r"@anthropic\.com\b"]),
    ("Meta AI", [r"\bmeta\s+ai\b", r"\bmeta\s+fair\b", r"\bfair\s*,?\s*meta\b", r"\bfacebook\s+ai\b", r"\bmeta\s+platforms\b", r"\bmeta\s+genai\b", r"@meta\.com\b", r"@fb\.com\b"]),
    ("Microsoft Research", [r"\bmicrosoft\s+research\b", r"\bmicrosoft\b", r"@microsoft\.com\b"]),
    ("NVIDIA", [r"\bnvidia\b", r"@nvidia\.com\b"]),
    ("Apple", [r"\bapple\s+inc\b", r"\bapple\s+machine\s+learning\b", r"@apple\.com\b"]),
    ("Amazon", [r"\bamazon\s+web\s+services\b", r"\baws\s+ai\b", r"\bamazon\s+science\b", r"\bamazon\b", r"@amazon\.com\b"]),
    ("Sakana AI", [r"\bsakana\s+ai\b", r"@sakana\.ai\b"]),
    ("xAI", [r"\bxai\b", r"@x\.ai\b"]),
    ("DeepSeek", [r"\bdeepseek\b", r"@deepseek\.com\b"]),
    ("Alibaba / Qwen", [r"\balibaba\b", r"\bqwen\b", r"\bdamo\s+academy\b"]),
    ("ByteDance", [r"\bbytedance\b", r"\bbytedance\s+seed\b"]),
    ("Tencent", [r"\btencent\b"]),
    ("IBM Research", [r"\bibm\s+research\b", r"\bibm\b", r"@ibm\.com\b"]),
    ("Allen Institute for AI (AI2)", [r"\ballen\s+institute\s+for\s+(?:artificial\s+intelligence|ai)\b", r"\bai2\b", r"@allenai\.org\b"]),
    ("Hugging Face", [r"\bhugging\s*face\b", r"@huggingface\.co\b"]),
    ("Mistral AI", [r"\bmistral\s+ai\b", r"@mistral\.ai\b"]),
    ("Cohere", [r"\bcohere\b", r"@cohere\.com\b"]),
    ("Foxconn Research", [r"\bfoxconn\s+research\b", r"鴻海研究院"]),
    # Biotech / Pharma / Science Institutes
    ("Broad Institute", [r"\bbroad\s+institute\b"]),
    ("Arc Institute", [r"\barc\s+institute\b"]),
    ("Chan Zuckerberg Initiative", [r"\bchan\s+zuckerberg\b", r"\bczi\b"]),
    ("Genentech", [r"\bgenentech\b"]),
    ("Roche", [r"\broche\b"]),
    ("Novartis", [r"\bnovartis\b"]),
    ("Pfizer", [r"\bpfizer\b"]),
    ("BioNTech", [r"\bbiontech\b"]),
    ("Moderna", [r"\bmoderna\b"]),
    ("AstraZeneca", [r"\bastrazeneca\b"]),
    ("Memorial Sloan Kettering", [r"\bmemorial\s+sloan\s+kettering\b", r"\bmskcc\b"]),
    ("Dana-Farber Cancer Institute", [r"\bdana-farber\b"]),
    ("Max Planck Institute", [r"\bmax\s+planck\b"]),
    ("Francis Crick Institute", [r"\bfrancis\s+crick\b"]),
    ("Wellcome Sanger Institute", [r"\bwellcome\s+sanger\b", r"\bsanger\s+institute\b"]),
    ("EMBL-EBI", [r"\bembl-ebi\b", r"\beuropean\s+bioinformatics\s+institute\b", r"\bembl\b"]),
    ("Academia Sinica", [r"\bacademia\s+sinica\b", r"中央研究院"]),
    # Top Universities
    ("MIT", [r"\bmassachusetts\s+institute\s+of\s+technology\b", r"\bmit\s+csail\b", r"\bmit\b", r"@mit\.edu\b"]),
    ("Stanford University", [r"\bstanford\s+university\b", r"\bstanford\b", r"@stanford\.edu\b"]),
    ("UC Berkeley", [r"\buniversity\s+of\s+california\s*,?\s*berkeley\b", r"\buc\s+berkeley\b", r"@berkeley\.edu\b"]),
    ("Carnegie Mellon University", [r"\bcarnegie\s+mellon\b", r"\bcmu\b", r"@cs\.cmu\.edu\b", r"@cmu\.edu\b"]),
    ("Harvard University", [r"\bharvard\s+university\b", r"\bharvard\s+medical\s+school\b", r"\bharvard\b", r"@harvard\.edu\b"]),
    ("University of Oxford", [r"\buniversity\s+of\s+oxford\b", r"\boxford\s+university\b", r"@ox\.ac\.uk\b"]),
    ("University of Cambridge", [r"\buniversity\s+of\s+cambridge\b", r"\bcambridge\s+university\b", r"@cam\.ac\.uk\b"]),
    ("ETH Zurich", [r"\beth\s+z[uü]rich\b", r"\bswiss\s+federal\s+institute\s+of\s+technology\s+z[uü]rich\b", r"@ethz\.ch\b"]),
    ("EPFL", [r"\bepfl\b", r"\b[eé]cole\s+polytechnique\s+f[eé]d[eé]rale\s+de\s+lausanne\b", r"@epfl\.ch\b"]),
    ("Caltech", [r"\bcalifornia\s+institute\s+of\s+technology\b", r"\bcaltech\b", r"@caltech\.edu\b"]),
    ("Princeton University", [r"\bprinceton\s+university\b", r"\bprinceton\b", r"@princeton\.edu\b"]),
    ("Columbia University", [r"\bcolumbia\s+university\b", r"@columbia\.edu\b"]),
    ("Cornell University", [r"\bcornell\s+university\b", r"\bcornell\s+tech\b", r"@cornell\.edu\b"]),
    ("NYU", [r"\bnew\s+york\s+university\b", r"\bnyu\b", r"@nyu\.edu\b"]),
    ("University of Washington", [r"\buniversity\s+of\s+washington\b", r"@cs\.washington\.edu\b", r"@uw\.edu\b"]),
    ("UCLA", [r"\buniversity\s+of\s+california\s*,?\s*los\s+angeles\b", r"\bucla\b", r"@ucla\.edu\b"]),
    ("UCSD", [r"\buniversity\s+of\s+california\s*,?\s*san\s+diego\b", r"\bucsd\b", r"@ucsd\.edu\b"]),
    ("UCSF", [r"\buniversity\s+of\s+california\s*,?\s*san\s+francisco\b", r"\bucsf\b", r"@ucsf\.edu\b"]),
    ("Yale University", [r"\byale\s+university\b", r"@yale\.edu\b"]),
    ("University of Pennsylvania", [r"\buniversity\s+of\s+pennsylvania\b", r"\bupenn\b", r"@upenn\.edu\b"]),
    ("Johns Hopkins University", [r"\bjohns\s+hopkins\b", r"@jhu\.edu\b"]),
    ("University of Michigan", [r"\buniversity\s+of\s+michigan\b", r"@umich\.edu\b"]),
    ("Georgia Tech", [r"\bgeorgia\s+institute\s+of\s+technology\b", r"\bgeorgia\s+tech\b", r"@gatech\.edu\b"]),
    ("UIUC", [r"\buniversity\s+of\s+illinois\s+urbana", r"\buiuc\b", r"@illinois\.edu\b"]),
    ("UT Austin", [r"\buniversity\s+of\s+texas\s+at\s+austin\b", r"\but\s+austin\b", r"@utexas\.edu\b"]),
    ("University of Toronto", [r"\buniversity\s+of\s+toronto\b", r"\bvector\s+institute\b", r"@utoronto\.ca\b"]),
    ("University of British Columbia", [r"\buniversity\s+of\s+british\s+columbia\b", r"\bubc\b", r"@ubc\.ca\b"]),
    ("Mila / Université de Montréal", [r"\bmila\b", r"\buniversit[eé]\s+de\s+montr[eé]al\b", r"\bmcgill\s+university\b"]),
    ("Imperial College London", [r"\bimperial\s+college\s+london\b", r"@imperial\.ac\.uk\b"]),
    ("UCL", [r"\buniversity\s+college\s+london\b", r"@ucl\.ac\.uk\b"]),
    ("University of Edinburgh", [r"\buniversity\s+of\s+edinburgh\b", r"@ed\.ac\.uk\b"]),
    ("Tsinghua University", [r"\btsinghua\s+university\b", r"@tsinghua\.edu\.cn\b"]),
    ("Peking University", [r"\bpeking\s+university\b", r"@pku\.edu\.cn\b"]),
    ("Shanghai AI Lab", [r"\bshanghai\s+ai\s+lab", r"\bshanghai\s+artificial\s+intelligence\s+laboratory\b"]),
    ("University of Tokyo", [r"\buniversity\s+of\s+tokyo\b", r"@u-tokyo\.ac\.jp\b"]),
    ("NUS", [r"\bnational\s+university\s+of\s+singapore\b", r"@nus\.edu\.sg\b"]),
    ("NTU Singapore", [r"\bnanyang\s+technological\s+university\b", r"@ntu\.edu\.sg\b"]),
    ("National Taiwan University", [r"\bnational\s+taiwan\s+university\b", r"國立臺灣大學", r"台灣大學", r"@ntu\.edu\.tw\b"]),
    ("KAIST", [r"\bkaist\b", r"@kaist\.ac\.kr\b"]),
    ("Seoul National University", [r"\bseoul\s+national\s+university\b", r"@snu\.ac\.kr\b"]),
]

COMPILED_INSTITUTIONS: list[tuple[str, list[re.Pattern[str]]]] = [
    (name, [re.compile(pat, re.IGNORECASE) for pat in pats])
    for name, pats in CANONICAL_INSTITUTIONS
]

ORG_SEGMENT_RE = re.compile(
    r"\b(university|institute|college|laboratory|laboratories|hospital|medical\s+center|cancer\s+center|research|labs|inc\.|corp\.)\b",
    re.IGNORECASE,
)


def match_canonical_institutions(text: str) -> list[str]:
    """Find all recognized notable companies, labs, and universities in text."""
    if not text:
        return []
    matched: list[str] = []
    for canonical, patterns in COMPILED_INSTITUTIONS:
        if any(p.search(text) for p in patterns):
            if canonical == "Google Research" and "Google DeepMind" in matched:
                # Avoid duplicating Google Research when text only mentions "Google DeepMind"
                stripped = re.sub(r"google\s+deepmind", "", text, flags=re.IGNORECASE)
                if not any(p.search(stripped) for p in patterns):
                    continue
            if canonical not in matched:
                matched.append(canonical)
    return matched


def _extract_fallback_org(raw: str) -> str:
    """Clean a raw affiliation string into a concise Notion multi_select-safe institution name."""
    cleaned = re.sub(r"\s+", " ", (raw or "").strip())
    if not cleaned:
        return ""
    # Prefer the comma-separated segment that actually names the university/institute/company
    segments = [s.strip() for s in cleaned.split(",") if s.strip()]
    for seg in segments:
        if ORG_SEGMENT_RE.search(seg) and not seg.lower().startswith(("department of", "dept.", "school of", "faculty of", "division of")):
            return seg.replace(",", "").strip()[:80]
    for seg in segments:
        if ORG_SEGMENT_RE.search(seg):
            return seg.replace(",", "").strip()[:80]
    first = segments[0] if segments else cleaned
    return first.replace(",", "").strip()[:80]


def normalize_institutions(raw_affiliations: list[str], max_items: int = 5) -> list[str]:
    """Normalize raw affiliation strings into clean, deduplicated institution tags (notable orgs first)."""
    notable: list[str] = []
    others: list[str] = []

    for raw in raw_affiliations or []:
        if not raw or not str(raw).strip():
            continue
        text = str(raw).strip()
        canon_hits = match_canonical_institutions(text)
        if canon_hits:
            for hit in canon_hits:
                if hit not in notable:
                    notable.append(hit)
        else:
            fallback = _extract_fallback_org(text)
            if fallback and len(fallback) >= 2 and fallback not in notable and fallback not in others:
                others.append(fallback)

    combined = notable + others
    return [x.replace(",", "").strip()[:80] for x in combined if x.strip()][:max_items]


def scan_pdf_bytes_for_institutions(pdf_bytes: bytes) -> list[str]:
    """Scan ONLY page 1 header (before Abstract) of a PDF for recognized companies/universities."""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        return []
    try:
        from pypdf import PdfReader
    except ImportError:
        return []

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        if not reader.pages:
            return []
        page1_text = reader.pages[0].extract_text() or ""
    except Exception:
        return []

    # Restrict strictly to header/author block (before Abstract / Introduction) to avoid citing other orgs
    header_part = re.split(r"(?:^|\n)\s*(?:Abstract|1\.?\s+Introduction)\b", page1_text, maxsplit=1, flags=re.IGNORECASE)[0]
    header_part = header_part[:3000]
    return match_canonical_institutions(header_part)[:5]


def scan_pdf_for_institutions(pdf_source: str | Path, timeout: int = 25) -> list[str]:
    """Lightweight PDF Page-1 institution scan (never sent to LLM)."""
    if not pdf_source:
        return []
    src = str(pdf_source).strip()

    local = Path(src).expanduser()
    if local.exists() and local.is_file():
        try:
            return scan_pdf_bytes_for_institutions(local.read_bytes())
        except Exception:
            return []

    if src.startswith(("http://", "https://")):
        try:
            resp = requests.get(
                src,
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
            return scan_pdf_bytes_for_institutions(bytes(buf))
        except Exception:
            return []

    return []
