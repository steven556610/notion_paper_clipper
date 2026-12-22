(() => {
  const cleanText = (str) => (str || "").replace(/\s+/g, " ").trim();

  const getMetas = (names) => {
    const targets = new Set(names.map((n) => n.toLowerCase()));
    const out = [];
    document.querySelectorAll("meta").forEach((el) => {
      const key = (el.getAttribute("name") || el.getAttribute("property") || "").trim().toLowerCase();
      if (targets.has(key)) {
        const val = cleanText(el.getAttribute("content"));
        if (val && !out.includes(val)) out.push(val);
      }
    });
    return out;
  };

  const normalizeDoi = (raw) => {
    if (!raw) return "";
    let val = raw.trim().replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").replace(/^doi:\s*/i, "");
    const m = val.match(/(10\.\d{4,9}\/[-._;()/:A-Za-z0-9]+)/);
    return (m ? m[1] : val).replace(/[.,;)]+$/, "");
  };

  const extractArxivId = (text) => {
    if (!text) return "";
    const m = text.match(/(?:arxiv\.org\/(?:abs|pdf|html)\/|arXiv:)([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?\/[0-9]{7}(?:v\d+)?)/i);
    return m ? m[1].replace(/\.pdf$/i, "") : "";
  };

  const extractYear = (dateStr) => {
    const m = (dateStr || "").match(/\b(19\d{2}|20\d{2})\b/);
    return m ? parseInt(m[1], 10) : null;
  };

  const parseJsonLd = () => {
    const scholarly = new Set(["ScholarlyArticle", "Article", "MedicalScholarlyArticle", "Report"]);
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        const parsed = JSON.parse(script.textContent || "");
        const list = Array.isArray(parsed) ? parsed : [parsed];
        const expanded = [];
        for (const item of list) {
          if (item && Array.isArray(item["@graph"])) {
            expanded.push(...item["@graph"]);
          } else if (item && typeof item === "object") {
            expanded.push(item);
          }
        }
        for (const obj of expanded) {
          const types = Array.isArray(obj["@type"]) ? obj["@type"] : [obj["@type"]];
          if (types.some((t) => scholarly.has(t))) return obj;
        }
      } catch (_) {
        // Ignore malformed JSON-LD blocks
      }
    }
    return {};
  };

  const toAbsUrl = (href) => {
    if (!href) return null;
    try {
      return new URL(href, window.location.href).href;
    } catch (_) {
      return null;
    }
  };

  const url = window.location.href;
  const host = window.location.hostname.toLowerCase();
  const jsonLd = parseJsonLd();

  // 1. Title
  let title =
    getMetas(["citation_title", "dc.title", "dcterms.title", "og:title", "twitter:title"])[0] ||
    (typeof jsonLd.headline === "string" ? cleanText(jsonLd.headline) : "") ||
    (typeof jsonLd.name === "string" ? cleanText(jsonLd.name) : "") ||
    cleanText(document.querySelector("h1")?.textContent) ||
    cleanText(document.title);
  title = title.replace(/^Title:\s*/i, "");

  // 2. Authors
  let authors = getMetas(["citation_author", "dc.creator", "dcterms.creator"]);
  if (!authors.length) {
    for (const raw of getMetas(["citation_authors", "author"])) {
      raw.split(/;|,(?=\s*[A-Z])/).forEach((p) => {
        const s = cleanText(p);
        if (s && !authors.includes(s)) authors.push(s);
      });
    }
  }
  if (!authors.length && jsonLd.author) {
    const arr = Array.isArray(jsonLd.author) ? jsonLd.author : [jsonLd.author];
    arr.forEach((a) => {
      const name = typeof a === "string" ? cleanText(a) : cleanText(a?.name);
      if (name && !authors.includes(name)) authors.push(name);
    });
  }

  // 2b. Author Institutions / Affiliations (Big Tech / Top Universities / Labs)
  const rawAffiliations = getMetas(["citation_author_institution", "citation_institution"]);
  if (jsonLd.author) {
    const arr = Array.isArray(jsonLd.author) ? jsonLd.author : [jsonLd.author];
    arr.forEach((a) => {
      if (!a || typeof a !== "object" || !a.affiliation) return;
      const affs = Array.isArray(a.affiliation) ? a.affiliation : [a.affiliation];
      affs.forEach((aff) => {
        const name = typeof aff === "string" ? cleanText(aff) : cleanText(aff?.name);
        if (name && !rawAffiliations.includes(name)) rawAffiliations.push(name);
      });
    });
  }
  if (!rawAffiliations.length) {
    for (const sel of [".c-article-author-affiliation__address", ".affiliations li", ".author-affiliation", ".affiliation-list li"]) {
      document.querySelectorAll(sel).forEach((el) => {
        const txt = cleanText(el.textContent);
        if (txt && !rawAffiliations.includes(txt)) rawAffiliations.push(txt);
      });
    }
  }
  const CANONICAL_ORGS = [
    ["Google DeepMind", [/\bgoogle\s+deepmind\b/i, /\bdeepmind\b/i]],
    ["Google Research", [/\bgoogle\s+research\b/i, /\bgoogle\s+brain\b/i, /\bgoogle\b/i]],
    ["OpenAI", [/\bopenai\b/i]],
    ["Anthropic", [/\banthropic\b/i]],
    ["Meta AI", [/\bmeta\s+ai\b/i, /\bmeta\s+fair\b/i, /\bfacebook\s+ai\b/i, /\bmeta\s+platforms\b/i]],
    ["Microsoft Research", [/\bmicrosoft\s+research\b/i, /\bmicrosoft\b/i]],
    ["NVIDIA", [/\bnvidia\b/i]],
    ["Apple", [/\bapple\s+inc\b/i, /\bapple\s+machine\s+learning\b/i]],
    ["Amazon", [/\bamazon\b/i, /\baws\s+ai\b/i]],
    ["Sakana AI", [/\bsakana\s+ai\b/i]],
    ["xAI", [/\bxai\b/i]],
    ["DeepSeek", [/\bdeepseek\b/i]],
    ["Alibaba / Qwen", [/\balibaba\b/i, /\bqwen\b/i]],
    ["ByteDance", [/\bbytedance\b/i]],
    ["Tencent", [/\btencent\b/i]],
    ["IBM Research", [/\bibm\s+research\b/i, /\bibm\b/i]],
    ["Allen Institute for AI (AI2)", [/\ballen\s+institute\s+for\s+(?:artificial\s+intelligence|ai)\b/i]],
    ["Hugging Face", [/\bhugging\s*face\b/i]],
    ["Mistral AI", [/\bmistral\s+ai\b/i]],
    ["Broad Institute", [/\bbroad\s+institute\b/i]],
    ["MIT", [/\bmassachusetts\s+institute\s+of\s+technology\b/i, /\bmit\b/i]],
    ["Stanford University", [/\bstanford\b/i]],
    ["UC Berkeley", [/\buniversity\s+of\s+california\s*,?\s*berkeley\b/i, /\buc\s+berkeley\b/i]],
    ["Carnegie Mellon University", [/\bcarnegie\s+mellon\b/i]],
    ["Harvard University", [/\bharvard\b/i]],
    ["University of Oxford", [/\buniversity\s+of\s+oxford\b/i, /\boxford\s+university\b/i]],
    ["University of Cambridge", [/\buniversity\s+of\s+cambridge\b/i]],
    ["ETH Zurich", [/\beth\s+z[uü]rich\b/i]],
    ["EPFL", [/\bepfl\b/i]],
    ["Caltech", [/\bcalifornia\s+institute\s+of\s+technology\b/i, /\bcaltech\b/i]],
    ["Princeton University", [/\bprinceton\b/i]],
    ["Columbia University", [/\bcolumbia\s+university\b/i]],
    ["Cornell University", [/\bcornell\s+university\b/i]],
    ["NYU", [/\bnew\s+york\s+university\b/i, /\bnyu\b/i]],
    ["University of Washington", [/\buniversity\s+of\s+washington\b/i]],
    ["University of Toronto", [/\buniversity\s+of\s+toronto\b/i]],
    ["University of British Columbia", [/\buniversity\s+of\s+british\s+columbia\b/i]],
    ["Tsinghua University", [/\btsinghua\s+university\b/i]],
    ["Peking University", [/\bpeking\s+university\b/i]],
    ["University of Tokyo", [/\buniversity\s+of\s+tokyo\b/i]],
    ["National Taiwan University", [/\bnational\s+taiwan\s+university\b/i, /國立臺灣大學/]],
    ["Foxconn Research", [/\bfoxconn\s+research\b/i, /鴻海研究院/]],
  ];
  const notableOrgs = [];
  const otherOrgs = [];
  for (const raw of rawAffiliations) {
    let matchedAny = false;
    for (const [label, pats] of CANONICAL_ORGS) {
      if (pats.some((p) => p.test(raw))) {
        if (label === "Google Research" && notableOrgs.includes("Google DeepMind") && !/\bgoogle\s+research\b|\bgoogle\s+brain\b/i.test(raw)) {
          continue;
        }
        if (!notableOrgs.includes(label)) notableOrgs.push(label);
        matchedAny = true;
      }
    }
    if (!matchedAny) {
      const segs = raw.split(",").map((s) => s.trim()).filter(Boolean);
      const picked = segs.find((s) => /\b(university|institute|college|laboratory|hospital|research|labs)\b/i.test(s) && !/^(department|dept\.|school|faculty)/i.test(s)) || segs[0] || "";
      const cleanOrg = picked.replace(/,/g, "").slice(0, 80).trim();
      if (cleanOrg && !notableOrgs.includes(cleanOrg) && !otherOrgs.includes(cleanOrg)) {
        otherOrgs.push(cleanOrg);
      }
    }
  }
  const institutions = [...notableOrgs, ...otherOrgs].slice(0, 5);

  // 3. Date & Year
  const date =
    getMetas([
      "citation_publication_date",
      "citation_date",
      "citation_online_date",
      "dc.date",
      "dcterms.issued",
      "article:published_time",
    ])[0] ||
    cleanText(jsonLd.datePublished) ||
    "";
  const year = extractYear(date);

  // 4. Venue & Paper Type
  const journals = getMetas(["citation_journal_title", "citation_journal_abbrev"]);
  const conferences = getMetas(["citation_conference_title", "citation_inbook_title"]);
  let venue = journals[0] || conferences[0] || "";
  let paper_type = journals.length ? "Journal" : conferences.length ? "Conference" : "";

  // 5. Identifiers
  let doi = "";
  for (const d of getMetas(["citation_doi", "dc.identifier", "prism.doi"])) {
    if (d.includes("10.")) {
      doi = normalizeDoi(d);
      break;
    }
  }
  if (!doi && typeof jsonLd.identifier === "string" && jsonLd.identifier.includes("10.")) {
    doi = normalizeDoi(jsonLd.identifier);
  }

  let pmid = getMetas(["citation_pmid", "ncbi_uid"])[0] || "";
  if (!pmid) {
    const m = url.match(/pubmed\.ncbi\.nlm\.nih\.gov\/(\d+)/i);
    if (m) pmid = m[1];
  }

  let pmcid = "";
  const pmcMatch = url.match(/pmc\.ncbi\.nlm\.nih\.gov\/articles\/(PMC\d+)|ncbi\.nlm\.nih\.gov\/pmc\/articles\/(PMC\d+)/i);
  if (pmcMatch) pmcid = pmcMatch[1] || pmcMatch[2] || "";

  let arxiv_id = getMetas(["citation_arxiv_id"])[0] || extractArxivId(url);
  if (!arxiv_id) {
    for (const v of getMetas(["citation_pdf_url", "citation_abstract_html_url"])) {
      const found = extractArxivId(v);
      if (found) {
        arxiv_id = found;
        break;
      }
    }
  }

  // 6. Abstract
  let abstract =
    getMetas(["citation_abstract", "dc.description", "dcterms.abstract"])[0] ||
    (typeof jsonLd.abstract === "string" ? cleanText(jsonLd.abstract) : "") ||
    "";

  // 7. PDF URL
  let pdf_url = toAbsUrl(getMetas(["citation_pdf_url"])[0]);

  // 8. Site-specific enhancements
  if (host.includes("arxiv.org") || arxiv_id) {
    if (!venue) venue = "arXiv";
    if (!paper_type) paper_type = "Preprint";
    if (arxiv_id && !pdf_url) pdf_url = `https://arxiv.org/pdf/${arxiv_id}.pdf`;
    if (!abstract) {
      const el = document.querySelector("blockquote.abstract");
      if (el) abstract = cleanText(el.textContent).replace(/^Abstract:\s*/i, "");
    }
  }

  if (host.includes("pubmed.ncbi.nlm.nih.gov")) {
    if (!abstract) {
      const el = document.querySelector("#eng-abstract, .abstract-content");
      if (el) abstract = cleanText(el.textContent);
    }
    if (!authors.length) {
      document.querySelectorAll(".authors-list a.full-name").forEach((a) => {
        const n = cleanText(a.textContent);
        if (n && !authors.includes(n)) authors.push(n);
      });
    }
    if (!venue) {
      venue = cleanText(document.querySelector("#full-view-journal-trigger")?.textContent);
    }
    if (!doi) {
      const el = document.querySelector(".citation-doi, a.id-link[href*='doi.org']");
      if (el) doi = normalizeDoi(el.textContent || el.getAttribute("href"));
    }
    if (!pdf_url) {
      const pmcLink = document.querySelector("a[href*='pmc/articles/PMC'], a[href*='pmc.ncbi.nlm.nih.gov/articles/PMC']");
      if (pmcLink) {
        const m = (pmcLink.getAttribute("href") || "").match(/(PMC\d+)/i);
        if (m) {
          pmcid = pmcid || m[1];
          pdf_url = `https://pmc.ncbi.nlm.nih.gov/articles/${pmcid}/pdf/`;
        }
      }
    }
  }

  if (host.includes("biorxiv.org") || host.includes("medrxiv.org")) {
    if (!venue) venue = host.includes("biorxiv.org") ? "bioRxiv" : "medRxiv";
    if (!paper_type) paper_type = "Preprint";
    if (!pdf_url) {
      const cleanUrl = url.split("?")[0].replace(/\/$/, "");
      pdf_url = cleanUrl.endsWith(".full.pdf") ? cleanUrl : `${cleanUrl}.full.pdf`;
    }
  }

  if (host.includes("openreview.net")) {
    if (!paper_type) paper_type = "Conference";
    if (!pdf_url && url.includes("/forum?")) {
      pdf_url = url.replace("/forum?", "/pdf?");
    }
    if (!abstract) {
      document.querySelectorAll(".note-content-field").forEach((field) => {
        if (!abstract && field.textContent?.toLowerCase().includes("abstract")) {
          const val = field.nextElementSibling;
          if (val) abstract = cleanText(val.textContent);
        }
      });
    }
  }

  // Generic DOM fallback for abstract
  if (!abstract) {
    const selectors = [
      "section#Abs1 .c-article-section__content",
      "#abstracts .abstract",
      "div.abstractSection",
      "div.abstract",
      "section.abstract",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const txt = cleanText(el?.textContent);
      if (txt.length > 60) {
        abstract = txt.replace(/^Abstract[:\s]*/i, "");
        break;
      }
    }
  }
  if (!abstract) {
    abstract = getMetas(["description", "og:description"])[0] || "";
  }

  // Generic PDF anchor fallback
  if (!pdf_url) {
    for (const a of document.querySelectorAll("a[href]")) {
      const href = (a.getAttribute("href") || "").trim();
      const text = cleanText(a.textContent).toLowerCase();
      if (/\.pdf(\?|$)/i.test(href) || text.includes("download pdf") || text === "pdf") {
        pdf_url = toAbsUrl(href);
        break;
      }
    }
  }

  // Extract official code repository URLs (GitHub / GitLab / HuggingFace / Bitbucket / Codeberg)
  const BLOCKED_REPO_OWNERS = new Set([
    "features", "pricing", "about", "login", "signup", "join", "sponsors",
    "topics", "explore", "marketplace", "enterprise", "security", "contact",
    "orgs", "settings", "notifications", "site", "collections", "events",
    "nature", "springernature", "springer", "elsevier", "wiley",
    "arxiv", "openreview", "ncbi", "nih", "pubmed", "biorxiv", "medrxiv", "ieee", "acm",
  ]);
  const CODE_AVAIL_RE = /\b(code\s+availability|data\s+and\s+code|code\s+and\s+data|software\s+availability)\b/i;
  const REF_SEC_RE = /\b(references|bibliography|works\s+cited)\b/i;
  const CUE_RE = /\b(our\s+code|code\s+is\s+available|code\s+available|source\s+code|official|implementation|repository|available\s+at)\b/i;

  const normalizeRepoUrl = (raw) => {
    if (!raw) return null;
    const cleaned = raw.trim().split(/[\s<>"')\]\},;]/)[0].replace(/[.,:;\/)]+$/, "");
    let u;
    try {
      u = new URL(cleaned);
    } catch (_) {
      return null;
    }
    const h = u.hostname.toLowerCase().replace(/^www\./, "");
    const parts = u.pathname.split("/").filter(Boolean);
    if (["github.com", "gitlab.com", "bitbucket.org", "codeberg.org"].includes(h)) {
      if (parts.length < 2) return null;
      const owner = parts[0];
      const repo = parts[1].replace(/\.git$/i, "");
      if (BLOCKED_REPO_OWNERS.has(owner.toLowerCase())) return null;
      const pScore = h === "github.com" ? 15 : h === "gitlab.com" ? 14 : 12;
      return { url: `https://${h}/${owner}/${repo}`, score: pScore };
    }
    if (h === "huggingface.co") {
      if (parts.length < 2) return null;
      if (["spaces", "datasets", "models"].includes(parts[0].toLowerCase())) {
        if (parts.length < 3 || BLOCKED_REPO_OWNERS.has(parts[1].toLowerCase())) return null;
        return { url: `https://huggingface.co/${parts[0].toLowerCase()}/${parts[1]}/${parts[2]}`, score: 6 };
      }
      if (BLOCKED_REPO_OWNERS.has(parts[0].toLowerCase())) return null;
      return { url: `https://huggingface.co/${parts[0]}/${parts[1]}`, score: 6 };
    }
    return null;
  };

  const classifyDomSection = (el) => {
    let cur = el;
    for (let depth = 0; cur && depth < 12; depth += 1) {
      const attrs = `${cur.id || ""} ${cur.getAttribute?.("data-title") || ""} ${cur.className || ""}`;
      if (CODE_AVAIL_RE.test(attrs)) return { bonus: 55, isRef: false };
      if (REF_SEC_RE.test(attrs) || /^bib/i.test(cur.id || "")) return { bonus: -45, isRef: true };
      if (/abstract/i.test(attrs)) return { bonus: 40, isRef: false };
      if (cur.tagName === "SECTION" || cur.tagName === "DIV") {
        const heading = cur.querySelector(":scope > h1, :scope > h2, :scope > h3, :scope > h4");
        const hTxt = cleanText(heading?.textContent);
        if (CODE_AVAIL_RE.test(hTxt)) return { bonus: 55, isRef: false };
        if (REF_SEC_RE.test(hTxt)) return { bonus: -45, isRef: true };
      }
      cur = cur.parentElement;
    }
    return { bonus: 0, isRef: false };
  };

  const repoScores = new Map();
  const repoRefOnly = new Set();
  const recordRepo = (u, sc, isRef) => {
    if (!repoScores.has(u)) {
      repoScores.set(u, sc);
      if (isRef) repoRefOnly.add(u);
    } else {
      if (sc > repoScores.get(u)) repoScores.set(u, sc);
      if (!isRef) repoRefOnly.delete(u);
    }
  };

  const repoTextRe = /https?:\/\/(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|huggingface\.co)\/[^\s"'<>)\]\},;]+/gi;
  for (const m of (abstract || "").matchAll(repoTextRe)) {
    const norm = normalizeRepoUrl(m[0]);
    if (norm) recordRepo(norm.url, norm.score + 40, false);
  }
  for (const a of document.querySelectorAll("a[href]")) {
    const href = (a.getAttribute("href") || "").trim();
    if (!repoTextRe.test(href)) continue;
    repoTextRe.lastIndex = 0;
    const norm = normalizeRepoUrl(href);
    if (!norm) continue;
    const { bonus, isRef } = classifyDomSection(a);
    const parentTxt = cleanText(a.parentElement?.textContent).slice(0, 300);
    const cueBonus = CUE_RE.test(parentTxt) ? 25 : 0;
    recordRepo(norm.url, norm.score + bonus + cueBonus, isRef);
  }

  const nonRefRepos = [...repoScores.entries()].filter(([u, sc]) => !repoRefOnly.has(u) && sc > 0);
  const rankedPool = nonRefRepos.length ? nonRefRepos : [...repoScores.entries()].filter(([, sc]) => sc > 0);
  const repo_urls = rankedPool.sort((a, b) => b[1] - a[1]).map(([u]) => u);
  const repo_url = repo_urls[0] || null;

  return {
    title: title || url,
    authors,
    institutions,
    date,
    year,
    venue,
    doi,
    pmid,
    pmcid,
    arxiv_id,
    abstract,
    url,
    pdf_url,
    repo_url,
    repo_urls,
    paper_type: paper_type || "Article",
  };
})();
