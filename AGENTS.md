# notion_paper_clipper — OpenCode 操作手冊

本專案提供類似 Zotero Connector 的文獻擷取與建檔工具：支援 **Chrome Extension (MV3) + 本機 FastAPI Bridge** 以及 **`/paperclip` CLI Skill**，可自動擷取期刊與會議論文 Metadata、透過 Crossref / arXiv / PubMed / OpenAlex 補齊摘要與 BibTeX、以本機 LM Studio (`meta/muse-glimmer-1.5`) 依據 Metadata 與摘要產生繁體中文結構化筆記（不傳送 PDF 全文給 LLM），並寫入使用者指定的任意 Notion Table Database，完成後可透過 LINE Messaging API（預設開啟）或 Email（預設關閉）發送通知。

## 執行環境與地端 LLM

- **作業系統**：macOS
- **Conda 環境**：`notion_paper_clipper`（Python 3.11）
  - 執行指令請統一透過 `conda run -n notion_paper_clipper <command>`，或直接使用 `/opt/miniconda3/envs/notion_paper_clipper/bin/python`。
- **地端 LLM 伺服器**：LM Studio OpenAI-compatible API
  - Endpoint：`http://127.0.0.1:1234/v1`（`.env` 的 `LOCAL_LLM_BASE_URL`）
  - 預設模型：`meta/muse-glimmer-1.5`（`.env` 的 `LOCAL_LLM_MODEL`）
  - 注意：`meta/muse-glimmer-1.5` 為推理型模型，`LOCAL_LLM_MAX_TOKENS` 建議維持 `16384` 以上、`LOCAL_LLM_TIMEOUT` 維持 `600` 以上，避免推理 token 截斷正式摘要。
- **Notion MCP Server**：已在專案級 `opencode.json` 設定官方遠端 Notion MCP（`https://mcp.notion.com/mcp`），可直接在 OpenCode 中以自然語言搜尋、檢視或整理已收錄的 Notion 文獻頁面（驗證狀態：`opencode mcp list`；若需重新登入可執行 `opencode mcp auth notion`）。

## 專案結構

- `server/app.py`：FastAPI Bridge 主程式（預設監聽 `http://127.0.0.1:8765`）。
- `server/services/html_parser.py`：從 HTML 字串或網址解析 Highwire / Dublin Core / JSON-LD / arXiv / PubMed / bioRxiv / OpenReview 文獻資訊。
- `server/services/metadata_enricher.py`：透過 Crossref / arXiv / PubMed / OpenAlex 補齊缺漏資訊並產生 BibTeX。
- `server/services/llm_summarizer.py`：呼叫 LM Studio 依 Metadata 與 Abstract 產生繁體中文結構化筆記與建議標籤。
- `server/services/notion_writer.py`：列出授權的 Notion Databases、動態檢查 Schema 與容錯映射、寫入 Rich Blocks。
- `server/services/notifier.py`：LINE Messaging API（預設開啟）與 SMTP Email（預設關閉）通知。
- `server/services/job_store.py`：SQLite 背景任務與歷史紀錄（`data/clipper.db`）。
- `extension/`：Chrome Extension (Manifest V3)，於 `chrome://extensions/` 載入未封裝項目。
- `script/paperclip.py`：命令列文獻擷取工具，供 `/paperclip` skill 呼叫。
- `.opencode/skills/paperclip/SKILL.md` & `.opencode/commands/paperclip.md`：OpenCode `/paperclip` Skill 與 Slash Command。
- `script/manage_launchd.sh` & `script/com.notion_paper_clipper.bridge.plist`：macOS 背景常駐管理腳本。

## 常用指令

- **前景啟動 FastAPI Bridge（開發除錯）**：
  ```bash
  ./script/start_server.sh
  ```
- **管理 macOS 背景常駐 (`launchd`)**：
  ```bash
  ./script/manage_launchd.sh install
  ./script/manage_launchd.sh status
  ./script/manage_launchd.sh restart
  ./script/manage_launchd.sh logs
  ./script/manage_launchd.sh uninstall
  ```
- **使用 CLI 擷取文獻至指定 Notion Database**：
  ```bash
  conda run -n notion_paper_clipper python script/paperclip.py --list-databases
  conda run -n notion_paper_clipper python script/paperclip.py "<URL或HTML路徑>" "<Database名稱>" --dry-run
  conda run -n notion_paper_clipper python script/paperclip.py "<URL或HTML路徑>" "<Database名稱>"
  ```
- **執行測試**：
  ```bash
  conda run -n notion_paper_clipper pytest -v
  ```

## 安全與規範

1. **禁止外洩機密**：絕對不要在輸出、日誌或 Git commit 中印出 `.env` 內的 `NOTION_API_KEY`、`LINE_CHANNEL_ACCESS_TOKEN`、`LINE_USER_ID`、`SENDER_PASSWORD`、`BRIDGE_API_KEY`。
2. **不傳送 PDF 全文給 LLM**：摘要僅使用 Metadata 與 Abstract，PDF 下載僅存至本地 `~/Downloads/Papers/`。
3. **寫入前檢查 Schema**：寫入不同 Notion Database 時必須先讀取其 `properties` 定義，對不上的欄位略過並寫入 Page Body，不可硬塞導致 400 錯誤。
