const DEFAULT_BRIDGE_URL = "http://127.0.0.1:8765";

let bridgeUrl = DEFAULT_BRIDGE_URL;
let bridgeToken = "";
let extractedPaper = null;
let allDatabases = [];
let userPinnedIds = new Set();
let pollTimer = null;

const $ = (id) => document.getElementById(id);

function showAlert(msg, type = "info") {
  const box = $("alert-box");
  box.textContent = msg;
  box.className = `alert alert-${type}`;
}

function hideAlert() {
  $("alert-box").className = "alert hidden";
}

function buildHeaders() {
  const headers = { "Content-Type": "application/json" };
  if (bridgeToken) headers["X-Bridge-Token"] = bridgeToken;
  return headers;
}

async function loadPrefs() {
  const data = await chrome.storage.local.get({
    bridgeUrl: DEFAULT_BRIDGE_URL,
    bridgeToken: "",
    lastDbId: "",
    pinnedDbIds: [],
    optShowAllDbs: false,
    optDownloadPdf: true,
    optScanPdfRepo: true,
    optUseLlm: true,
    optNotifyLine: true,
    optNotifyEmail: false,
  });
  bridgeUrl = (data.bridgeUrl || DEFAULT_BRIDGE_URL).replace(/\/+$/, "");
  bridgeToken = data.bridgeToken || "";
  userPinnedIds = new Set((data.pinnedDbIds || []).map((x) => x.replace(/-/g, "").toLowerCase()));
  $("bridge-url").value = bridgeUrl;
  $("bridge-token").value = bridgeToken;
  $("opt-show-all-dbs").checked = data.optShowAllDbs;
  $("opt-download-pdf").checked = data.optDownloadPdf;
  $("opt-scan-pdf-repo").checked = data.optScanPdfRepo;
  $("opt-use-llm").checked = data.optUseLlm;
  $("opt-notify-line").checked = data.optNotifyLine;
  $("opt-notify-email").checked = data.optNotifyEmail;
  return data.lastDbId;
}

async function saveCheckboxPrefs() {
  await chrome.storage.local.set({
    optDownloadPdf: $("opt-download-pdf").checked,
    optScanPdfRepo: $("opt-scan-pdf-repo").checked,
    optUseLlm: $("opt-use-llm").checked,
    optNotifyLine: $("opt-notify-line").checked,
    optNotifyEmail: $("opt-notify-email").checked,
  });
}

async function checkHealth() {
  const bridgePill = $("bridge-pill");
  const llmPill = $("llm-pill");
  try {
    const resp = await fetch(`${bridgeUrl}/health`, { headers: buildHeaders() });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();

    if (data.notion_configured) {
      bridgePill.textContent = "Bridge OK";
      bridgePill.className = "pill pill-ok";
    } else {
      bridgePill.textContent = "缺 NOTION_API_KEY";
      bridgePill.className = "pill pill-warn";
    }

    if (data.llm_reachable) {
      llmPill.textContent = `LLM: ${data.llm_model}`;
      llmPill.className = "pill pill-ok";
    } else {
      llmPill.textContent = "LM Studio 離線";
      llmPill.className = "pill pill-warn";
    }
    return true;
  } catch (err) {
    bridgePill.textContent = "Bridge 未啟動";
    bridgePill.className = "pill pill-err";
    llmPill.textContent = "LLM 未知";
    llmPill.className = "pill pill-muted";
    showAlert(`無法連線本機 Bridge (${bridgeUrl})，請確認 FastAPI 服務已啟動。`, "err");
    return false;
  }
}

function normalizeDbId(id) {
  return (id || "").replace(/-/g, "").toLowerCase();
}

function isDbPinned(db) {
  return Boolean(db.is_pinned) || userPinnedIds.has(normalizeDbId(db.id));
}

function updatePinButtonLabel() {
  const btn = $("pin-db-btn");
  const curId = normalizeDbId($("db-select").value);
  if (!curId) {
    btn.textContent = "☆ 釘選";
    return;
  }
  btn.textContent = userPinnedIds.has(curId) ? "★ 已釘選" : "☆ 釘選";
}

function renderDatabases(filterText = "", selectedId = "") {
  const select = $("db-select");
  const q = filterText.trim().toLowerCase();
  const filtered = q
    ? allDatabases.filter((db) => db.name.toLowerCase().includes(q))
    : allDatabases;

  select.innerHTML = "";
  if (!filtered.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = allDatabases.length ? "無符合的 Database" : "尚無授權的 Notion Database";
    select.appendChild(opt);
    updatePinButtonLabel();
    return;
  }

  const featured = [];
  const others = [];
  for (const db of filtered) {
    if (isDbPinned(db) || db.is_literature) {
      featured.push(db);
    } else {
      others.push(db);
    }
  }

  const sortFn = (a, b) => {
    const pa = isDbPinned(a) ? 0 : 1;
    const pb = isDbPinned(b) ? 0 : 1;
    if (pa !== pb) return pa - pb;
    return a.name.localeCompare(b.name);
  };
  featured.sort(sortFn);
  others.sort((a, b) => a.name.localeCompare(b.name));

  const appendOptions = (parent, items) => {
    for (const db of items) {
      const opt = document.createElement("option");
      opt.value = db.id;
      const star = isDbPinned(db) ? "⭐ " : "";
      const icon = db.icon ? `${db.icon} ` : "";
      opt.textContent = `${star}${icon}${db.name}`;
      if (db.id === selectedId) opt.selected = true;
      parent.appendChild(opt);
    }
  };

  if (featured.length && others.length) {
    const g1 = document.createElement("optgroup");
    g1.label = "⭐ 常用 / 文獻資料庫";
    appendOptions(g1, featured);
    select.appendChild(g1);

    const g2 = document.createElement("optgroup");
    g2.label = "其他 Notion Databases";
    appendOptions(g2, others);
    select.appendChild(g2);
  } else {
    appendOptions(select, featured.length ? featured : others);
  }
  updatePinButtonLabel();
}

async function loadDatabases(refresh = false, preferredId = "") {
  const select = $("db-select");
  select.innerHTML = `<option value="">讀取 Notion Databases 中...</option>`;
  const includeAll = $("opt-show-all-dbs").checked;
  try {
    const resp = await fetch(
      `${bridgeUrl}/databases?refresh=${refresh ? "true" : "false"}&include_all=${includeAll ? "true" : "false"}`,
      { headers: buildHeaders() }
    );
    if (!resp.ok) {
      const errBody = await resp.json().catch(() => ({}));
      throw new Error(errBody.detail || `HTTP ${resp.status}`);
    }
    allDatabases = await resp.json();
    const targetId = preferredId || select.value || "";
    renderDatabases($("db-filter").value, targetId);
  } catch (err) {
    select.innerHTML = `<option value="">無法取得 Databases</option>`;
    showAlert(`讀取 Notion Databases 失敗：${err.message}`, "err");
  }
}

async function extractFromActiveTab() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id || !tab.url?.startsWith("http")) {
      showAlert("目前分頁不是一般網頁，無法自動擷取文獻資訊。", "info");
      return;
    }

    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
    });
    const paper = results?.[0]?.result;
    if (!paper) return;

    extractedPaper = paper;
    $("paper-title").value = paper.title || "";
    $("paper-venue").value = paper.venue || "";
    $("paper-year").value = paper.year || "";
    $("paper-authors").value = (paper.authors || []).join(", ");
    $("paper-institutions").value = (paper.institutions || []).join(", ");
    $("paper-doi").value = paper.doi || (paper.arxiv_id ? `arXiv:${paper.arxiv_id}` : "") || (paper.pmid ? `PMID:${paper.pmid}` : "");
    $("paper-repo").value = paper.repo_url || "";

    const chipsBox = $("repo-chips");
    chipsBox.innerHTML = "";
    const candidates = paper.repo_urls || [];
    if (candidates.length > 1) {
      chipsBox.classList.remove("hidden");
      for (const repo of candidates.slice(0, 4)) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "repo-chip";
        chip.textContent = repo.replace(/^https?:\/\/(www\.)?/, "");
        chip.addEventListener("click", () => {
          $("paper-repo").value = repo;
        });
        chipsBox.appendChild(chip);
      }
    } else {
      chipsBox.classList.add("hidden");
    }

    const pdfBadge = $("pdf-badge");
    const pdfCheckbox = $("opt-download-pdf");
    if (paper.pdf_url) {
      pdfBadge.textContent = "✓ 已偵測到 PDF 連結";
      pdfBadge.className = "pill pill-ok";
      pdfBadge.title = paper.pdf_url;
      pdfCheckbox.disabled = false;
    } else {
      pdfBadge.textContent = "未偵測到直接 PDF 連結（僅存網頁文獻）";
      pdfBadge.className = "pill pill-muted";
      pdfCheckbox.checked = false;
      pdfCheckbox.disabled = true;
    }
  } catch (err) {
    showAlert(`擷取頁面資訊失敗：${err.message}`, "err");
  }
}

function renderJobs(jobs) {
  const list = $("jobs-list");
  if (!jobs.length) {
    list.innerHTML = `<div class="empty-hint">尚無紀錄</div>`;
    return;
  }

  list.innerHTML = "";
  let hasActive = false;

  for (const job of jobs) {
    if (job.status === "queued" || job.status === "running") hasActive = true;

    const item = document.createElement("div");
    item.className = "job-item";

    const pillClass =
      job.status === "done"
        ? "pill-ok"
        : job.status === "failed"
        ? "pill-err"
        : "pill-warn";
    const statusLabel =
      job.status === "done"
        ? job.duplicate_detected
          ? "已存在"
          : "完成"
        : job.status === "failed"
        ? "失敗"
        : "處理中";

    const top = document.createElement("div");
    top.className = "job-top";

    const titleEl = document.createElement("div");
    titleEl.className = "job-title";
    titleEl.textContent = job.title;
    titleEl.title = job.title;

    const badge = document.createElement("span");
    badge.className = `pill ${pillClass}`;
    badge.textContent = statusLabel;

    top.appendChild(titleEl);
    top.appendChild(badge);

    const meta = document.createElement("div");
    meta.className = "job-meta";

    const stageSpan = document.createElement("span");
    stageSpan.textContent = job.error && job.status === "failed" ? job.error.slice(0, 60) : job.stage;
    stageSpan.title = job.error || job.stage;
    meta.appendChild(stageSpan);

    if (job.notion_url && /^https:\/\//i.test(job.notion_url)) {
      const link = document.createElement("a");
      link.href = job.notion_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "開啟 Notion ↗";
      meta.appendChild(link);
    }

    item.appendChild(top);
    item.appendChild(meta);
    list.appendChild(item);
  }

  if (hasActive && !pollTimer) {
    pollTimer = setInterval(loadJobs, 2500);
  } else if (!hasActive && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

async function loadJobs() {
  try {
    const resp = await fetch(`${bridgeUrl}/jobs?limit=5`, { headers: buildHeaders() });
    if (!resp.ok) return;
    const jobs = await resp.json();
    renderJobs(jobs);
  } catch (_) {
    // Ignore when bridge offline
  }
}

function parseIdentifiers(raw, fallback) {
  const val = (raw || "").trim();
  let doi = fallback?.doi || "";
  let arxiv_id = fallback?.arxiv_id || "";
  let pmid = fallback?.pmid || "";

  if (/^10\.\d{4,9}\//.test(val)) {
    doi = val;
  } else if (/^arXiv:/i.test(val)) {
    arxiv_id = val.replace(/^arXiv:/i, "").trim();
  } else if (/^PMID:/i.test(val)) {
    pmid = val.replace(/^PMID:/i, "").trim();
  }
  return { doi, arxiv_id, pmid };
}

async function handleSave(e) {
  e.preventDefault();
  hideAlert();

  const dbId = $("db-select").value;
  if (!dbId) {
    showAlert("請先選擇目標 Notion Database。", "err");
    return;
  }

  const title = $("paper-title").value.trim();
  if (!title) {
    showAlert("請填寫論文標題。", "err");
    return;
  }

  const saveBtn = $("save-btn");
  saveBtn.disabled = true;
  saveBtn.textContent = "送出中...";

  try {
    await saveCheckboxPrefs();
    await chrome.storage.local.set({ lastDbId: dbId });

    const yearVal = parseInt($("paper-year").value, 10);
    const year = Number.isNaN(yearVal) ? null : yearVal;
    const authors = $("paper-authors")
      .value.split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const institutions = $("paper-institutions")
      .value.split(/[,，]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const userTags = $("paper-tags")
      .value.split(/[,，]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const ids = parseIdentifiers($("paper-doi").value, extractedPaper);

    // 1. Optional Chrome PDF Download -> ~/Downloads/Papers/<Year>_<Title>.pdf
    let localPdfFilename = null;
    if ($("opt-download-pdf").checked && extractedPaper?.pdf_url) {
      const dlRes = await chrome.runtime.sendMessage({
        action: "DOWNLOAD_PDF",
        pdfUrl: extractedPaper.pdf_url,
        title,
        year,
      });
      if (dlRes?.ok) {
        localPdfFilename = dlRes.filename;
      }
    }

    const repoInput = $("paper-repo").value.trim() || null;
    const repoUrls = [...(extractedPaper?.repo_urls || [])];
    if (repoInput && !repoUrls.includes(repoInput)) {
      repoUrls.unshift(repoInput);
    }

    // 2. Send metadata + options to local FastAPI Bridge
    const selectedDb = allDatabases.find((d) => d.id === dbId);
    const payload = {
      database_id: dbId,
      database_name: selectedDb?.name || "",
      title,
      authors,
      institutions,
      date: extractedPaper?.date || (year ? `${year}` : ""),
      year,
      venue: $("paper-venue").value.trim(),
      doi: ids.doi,
      pmid: ids.pmid,
      pmcid: extractedPaper?.pmcid || "",
      arxiv_id: ids.arxiv_id,
      abstract: extractedPaper?.abstract || "",
      url: extractedPaper?.url || "",
      pdf_url: extractedPaper?.pdf_url || null,
      repo_url: repoInput,
      repo_urls: repoUrls,
      paper_type: extractedPaper?.paper_type || "Article",
      user_notes: $("user-notes").value.trim(),
      user_tags: userTags,
      use_llm: $("opt-use-llm").checked,
      scan_pdf_for_repo: $("opt-scan-pdf-repo").checked,
      notify_line: $("opt-notify-line").checked,
      notify_email: $("opt-notify-email").checked,
      local_pdf_filename: localPdfFilename,
    };

    const resp = await fetch(`${bridgeUrl}/save-paper`, {
      method: "POST",
      headers: buildHeaders(),
      body: JSON.stringify(payload),
    });

    if (!resp.ok) {
      const errBody = await resp.json().catch(() => ({}));
      throw new Error(errBody.detail || `HTTP ${resp.status}`);
    }

    const resData = await resp.json();
    const pdfNote = localPdfFilename ? `（PDF 已下載至 ${localPdfFilename}）` : "";
    showAlert(`已送出背景處理 #${resData.job_id}${pdfNote}`, "ok");

    chrome.runtime.sendMessage({
      action: "SET_BADGE",
      text: "✓",
      color: "#22c55e",
      clearAfterMs: 4000,
    });

    await loadJobs();
  } catch (err) {
    showAlert(`儲存失敗：${err.message}`, "err");
    chrome.runtime.sendMessage({
      action: "SET_BADGE",
      text: "!",
      color: "#ef4444",
      clearAfterMs: 4000,
    });
  } finally {
    saveBtn.disabled = false;
    saveBtn.textContent = "儲存至 Notion";
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  const lastDbId = await loadPrefs();

  $("toggle-settings-btn").addEventListener("click", () => {
    $("settings-panel").classList.toggle("hidden");
  });

  $("save-settings-btn").addEventListener("click", async () => {
    const candidate = ($("bridge-url").value.trim() || DEFAULT_BRIDGE_URL).replace(/\/+$/, "");
    if (!/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(candidate)) {
      showAlert("為了安全，Bridge URL 僅允許 http://127.0.0.1 或 http://localhost。", "err");
      return;
    }
    bridgeUrl = candidate;
    bridgeToken = $("bridge-token").value.trim();
    await chrome.storage.local.set({ bridgeUrl, bridgeToken });
    $("settings-panel").classList.add("hidden");
    hideAlert();
    if (await checkHealth()) {
      await loadDatabases(true, lastDbId);
      await loadJobs();
    }
  });

  $("db-filter").addEventListener("input", (e) => {
    renderDatabases(e.target.value, $("db-select").value || lastDbId);
  });

  $("refresh-db-btn").addEventListener("click", () => {
    loadDatabases(true, $("db-select").value || lastDbId);
  });

  $("db-select").addEventListener("change", updatePinButtonLabel);

  $("pin-db-btn").addEventListener("click", async () => {
    const rawId = $("db-select").value;
    const normId = normalizeDbId(rawId);
    if (!normId) return;
    if (userPinnedIds.has(normId)) {
      userPinnedIds.delete(normId);
    } else {
      userPinnedIds.add(normId);
    }
    await chrome.storage.local.set({ pinnedDbIds: [...userPinnedIds] });
    renderDatabases($("db-filter").value, rawId);
  });

  $("opt-show-all-dbs").addEventListener("change", async () => {
    await chrome.storage.local.set({ optShowAllDbs: $("opt-show-all-dbs").checked });
    await loadDatabases(false, $("db-select").value || lastDbId);
  });

  $("refresh-jobs-btn").addEventListener("click", loadJobs);
  $("clip-form").addEventListener("submit", handleSave);

  for (const id of ["opt-download-pdf", "opt-scan-pdf-repo", "opt-use-llm", "opt-notify-line", "opt-notify-email"]) {
    $(id).addEventListener("change", saveCheckboxPrefs);
  }

  await extractFromActiveTab();
  if (await checkHealth()) {
    await loadDatabases(false, lastDbId);
    await loadJobs();
  }
});
