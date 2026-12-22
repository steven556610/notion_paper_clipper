function sanitizeFilename(title, year) {
  const safe = (title || "paper")
    .replace(/[\\/:*?"<>|\r\n\t]+/g, " ")
    .replace(/\s+/g, "_")
    .replace(/^[._ ]+|[._ ]+$/g, "")
    .slice(0, 90) || "paper";
  const prefix = year ? `${year}_` : "";
  return `Papers/${prefix}${safe}.pdf`;
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.action === "DOWNLOAD_PDF") {
    const filename = sanitizeFilename(msg.title, msg.year);
    chrome.downloads.download(
      {
        url: msg.pdfUrl,
        filename,
        conflictAction: "uniquify",
        saveAs: false,
      },
      (downloadId) => {
        if (chrome.runtime.lastError) {
          sendResponse({ ok: false, error: chrome.runtime.lastError.message, filename });
        } else {
          sendResponse({ ok: true, downloadId, filename });
        }
      }
    );
    return true;
  }

  if (msg.action === "SET_BADGE") {
    chrome.action.setBadgeText({ text: msg.text || "" });
    if (msg.color) {
      chrome.action.setBadgeBackgroundColor({ color: msg.color });
    }
    if (msg.clearAfterMs) {
      setTimeout(() => chrome.action.setBadgeText({ text: "" }), msg.clearAfterMs);
    }
    sendResponse({ ok: true });
    return false;
  }

  return false;
});
