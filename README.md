# 📚 Notion Paper Clipper — 多主題文獻擷取與 Chrome Extension 使用手冊

類似 Zotero Connector 的個人學術文獻收錄系統，專為搭配 **Notion 多主題文獻資料庫**、**自動偵測 GitHub / 程式碼連結（掃描網頁＋公開 PDF）**、**本機 LM Studio (`meta/muse-glimmer-1.5`)** 與 **LINE Messaging API / Email 通知** 設計。

---

## 🧭 系統架構與收錄管線

```mermaid
flowchart LR
    EXT["Chrome Extension (MV3)\n瀏覽期刊 / arXiv / PubMed / OpenReview\n一鍵選擇目標主題 Database"]
    CLI["OpenCode / Antigravity\n/paperclip <URL或HTML> <主題名稱>"]
    BR["Local FastAPI Bridge\n127.0.0.1:8765 (launchd 常駐)"]
    PARSE["HTML / Metadata / Repo 掃描\nCrossref / arXiv / PubMed / OpenAlex\n+ 網頁與 pypdf 程式碼連結偵測"]
    LLM["(選配) LM Studio\nmeta/muse-glimmer-1.5\n僅用 Metadata + Abstract\n絕不傳送 PDF 全文"]
    NOTION["Notion 各主題文獻 Database\nName / html / Date / journal / institution / keyword / repo\n+ Page Body 保留完整 Abstract 與 BibTeX"]
    DL["~/Downloads/Papers/\nChrome 下載 PDF (保留 VPN/登入權限)"]

    EXT -- "選配下載" --> DL
    EXT --> BR --> PARSE --> LLM --> NOTION
    CLI -- "Notion MCP 優先 / CLI 備援" --> PARSE --> NOTION
```

---

## 📚 目前已建立的 3 個主題文獻庫

這 3 個頁面都位於 `Wei-Lin Su / Work Times` 底下，且全部對齊同一套標準結構：

| 主題頁面 | 文獻主表（7 欄標準格式） | 每日閱讀與實作表（供 `daily_integrate` 同步） |
| :--- | :--- | :--- |
| [AI for science related literature](https://app.notion.com/p/437a243219e580e09ceadcbf5bce8d75) | `AI for science related literature` (`Name`, `html`, `Date`, `journal`, `institution`, `keyword`, `repo`) | `Daily Reading & Experiment Log`（含 `Related_Paper` 關聯上方文獻表） |
| [Model editing literature](https://app.notion.com/p/43ea243219e58096b796cfa1f3f5f9f1) | `Model editing literature` (`Name`, `html`, `Date`, `journal`, `institution`, `keyword`, `repo`) | `Daily Reading & Experiment Log`（含 `Related_Paper` 關聯上方文獻表） |
| [Model merging literature](https://app.notion.com/p/43ea243219e580d4bbcfd9bfbd0e42a3) | `Model merging literature` (`Name`, `html`, `Date`, `journal`, `institution`, `keyword`, `repo`) | `Daily Reading & Experiment Log`（含 `Related_Paper` 關聯上方文獻表） |

> **為什麼表格裡不放 `abstract` 欄位？**
> 為了讓 Table View 清爽好掃描，每篇論文的完整原始摘要（`Original Abstract`）與 `BibTeX` 都會完整保存在該頁的 **Page Body 折疊區塊**裡。後續你可以隨時透過 OpenCode (`meta/muse-glimmer-1.5`) + Notion MCP 讀取 Page Body 進行進階摘要、比較或跨論文整理，完全不遺失資訊！

---

## ⚙️ 一次性啟用設定（安裝後只需做一次）

1. **建立 `.env` 憑證**（直接沿用 `notion_auto_integrator` 的環境變數格式）：
   ```bash
   cp /Users/suweilin/projects/notion_auto_integrator/.env /Users/suweilin/projects/notion_paper_clipper/.env
   ```
   *(確認 `.env` 內有 `NOTION_API_KEY`、`LOCAL_LLM_BASE_URL`、`LOCAL_LLM_MODEL=meta/muse-glimmer-1.5`、`LINE_CHANNEL_ACCESS_TOKEN`、`LINE_USER_ID`；其餘可參考 [.env.example](.env.example))*
2. **確認 Notion Integration 權限（關鍵一步）**：
   - 在 Notion 開啟 **[Work Times](https://app.notion.com/p/01cb2e276c984d19b06c090e98d02f09)** → 右上角 `...` → **Connections** → 勾選 **`LLM_associate`**。
   - 授權這一次後，底下現有的 3 個文獻表與未來新增的所有新領域文獻表都會自動出現在 Chrome Extension 下拉選單！
3. **啟動本機 FastAPI Bridge 並設為開機常駐 (`launchd`)**：
   ```bash
   cd /Users/suweilin/projects/notion_paper_clipper
   ./script/manage_launchd.sh install
   curl -s http://127.0.0.1:8765/health | python3 -m json.tool
   ```
   *(確認回傳 `"status": "ok"` 與 `"notion_configured": true`)*
4. **在 Chrome 載入擴充功能**：
   - 打開 Chrome 前往 `chrome://extensions/`。
   - 開啟右上角 **「開發人員模式」**。
   - 點擊 **「載入未封裝項目」**，選擇 `/Users/suweilin/projects/notion_paper_clipper/extension`。
   - 點擊網址列右側拼圖圖示，將 **Notion Paper Clipper** 釘選到工具列。

---

## ➕ 如何新增一篇新文獻？（三種方式）

### 方式 1：使用 Chrome Extension 一鍵收錄（日常瀏覽最推薦）

1. 在 Chrome 打開任一篇期刊或會議文章（支援 **Nature / Science / Cell / Springer / IEEE / PubMed / PMC / bioRxiv / medRxiv / arXiv / OpenReview / ACL Anthology**）。
2. 點擊工具列上的 **Notion Paper Clipper** 圖示：
   - **自動擷取預覽**：會自動填入標題、期刊/會議、年份、作者、**機構／大公司／名校（`institution`）**、DOI/arXiv/PMID，以及自動掃描頁面 `Code availability` / Abstract 抓出的 **`Code / Repo URL`**（若偵測到多個 Repo 如 `AI-Scientist` 與 `AI-Scientist-v2`，下方會出現快選按鈕讓你一鍵切換）。
   - **選擇目標主題 Database**：
     - 下拉選單已自動隱藏每天產生的未命名暫存表（`New database`），並將 3 個常用文獻庫置頂顯示在 **`⭐ 常用 / 文獻資料庫`** 分組（設定位於 [config/pinned_databases.json](config/pinned_databases.json)）。
     - 支援關鍵字即時篩選、記憶上次選過的資料庫，也可點右上角 **`☆ 釘選`** 把任何新文獻庫釘到最上方；若想看到工作區所有表格，可勾選下方「顯示全部 Databases」。
   - **可切換選項（會自動記憶偏好）**：
     - `[x]` **同時下載 PDF 至 `Downloads/Papers/`**：由 Chrome 透過 `chrome.downloads` 存成 `~/Downloads/Papers/<Year>_<Title>.pdf`（保留你的機構 VPN／期刊登入 Cookie）。
     - `[x]` **若網頁未找到 Repo，掃描公開 PDF 尋找程式碼連結**：用 `pypdf` 掃描公開 PDF 的超連結與文字抽 GitHub/GitLab/HuggingFace 網址（**僅抽網址，絕不把 PDF 全文送給 LM Studio**）。
     - `[x]` **使用 LM Studio 摘要**：只用 Metadata + Abstract 呼叫 `meta/muse-glimmer-1.5` 產出繁體中文重點筆記與建議標籤（若想秒存、留待事後再用地端 LLM 整理，直接取消勾選即可）。
     - `[x]` **完成後發送 LINE 通知**（預設開啟）。
     - `[ ]` **完成後發送 Email 通知**（預設關閉）。
3. 點擊 **「儲存至 Notion」**：
   - Popup 會立刻回應「已送出背景處理」，可以直接關掉分頁繼續瀏覽；下方「最近收錄紀錄」會即時更新進度並顯示 **`開啟 Notion ↗`** 連結，完成後手機也會收到 LINE 通知。

---

### 方式 2：使用 OpenCode / Antigravity 的 `/paperclip`（走 Notion MCP，免開 Bridge）

只要在 OpenCode（或 Antigravity）輸入文章網址或本地 `.html` 路徑＋目標主題名稱（或 Notion 頁面連結）：

```text
/paperclip https://www.nature.com/articles/s41586-026-10265-5 AI for science related literature
/paperclip https://arxiv.org/abs/2305.10601 Model editing literature
/paperclip ~/Downloads/article.html https://app.notion.com/p/Model-merging-literature-43ea243219e580d4bbcfd9bfbd0e42a3
```

> 若希望在**任何目錄**的 OpenCode 都能直接用 `/paperclip`，執行一次全域連結：
> ```bash
> mkdir -p ~/.config/opencode/commands ~/.config/opencode/skills
> ln -sf /Users/suweilin/projects/notion_paper_clipper/.opencode/commands/paperclip.md ~/.config/opencode/commands/paperclip.md
> ln -sf /Users/suweilin/projects/notion_paper_clipper/.opencode/skills/paperclip ~/.config/opencode/skills/paperclip
> ```

---

### 方式 3：終端機 CLI (`script/paperclip.py`)

```bash
cd /Users/suweilin/projects/notion_paper_clipper

# 列出可用的 Notion Databases
conda run -n notion_paper_clipper python script/paperclip.py --list-databases

# 先試跑預覽抓到的 Metadata、Repo 與對應欄位（不寫入 Notion）
conda run -n notion_paper_clipper python script/paperclip.py "https://arxiv.org/abs/2305.10601" "Model editing literature" --dry-run

# 正式收錄（含自動掃描 Repo、LM Studio 摘要與 LINE 通知）
conda run -n notion_paper_clipper python script/paperclip.py "https://arxiv.org/abs/2305.10601" "Model editing literature"

# 跳過 LM Studio 秒存，並掃描本地已下載的付費期刊 PDF 抓 GitHub 連結
conda run -n notion_paper_clipper python script/paperclip.py "https://www.nature.com/articles/..." "AI for science related literature" --no-llm --pdf-file ~/Downloads/Papers/paper.pdf
```

---

## 🌱 如何擴充第 4、5… 個新領域的文獻庫？（免改程式）

日後如果有新研究領域（例如 `Cancer Vaccine literature` 或 `Protein Design literature`）：

1. 在 Notion 的 **`Work Times`** 頁面底下，對任一現有文獻頁（例如 `Model editing literature`）點擊 `...` → **Duplicate**（會完整複製 7 欄標準格式 `Name / html / Date / journal / institution / keyword / repo` 與下方 `Daily Reading & Experiment Log`，且自動繼承 `LLM_associate` 權限）。
2. 把新頁面與裡面的文獻 Table 改名為你的新領域名稱（例如 `Cancer Vaccine literature`），清空範例資料。
3. 打開 Chrome Extension，點擊目標資料庫右上角的 **`↻ 重新整理`**，新主題就會自動出現在下拉選單中；按下 **`☆ 釘選`** 就能把它固定在最上方！
   *(若也想同步把每日工作表格寫進該頁下方的 `Daily Reading & Experiment Log`，只要在 `notion_auto_integrator` 執行一次 `--add-project` 即可。)*

---

## 🛠 服務管理與測試指令

```bash
# 開發除錯（前景啟動 FastAPI Bridge）
./script/start_server.sh

# macOS 背景常駐管理
./script/manage_launchd.sh install
./script/manage_launchd.sh status
./script/manage_launchd.sh restart
./script/manage_launchd.sh logs
./script/manage_launchd.sh uninstall

# 選配資安強化：一鍵產生隨機 256-bit BRIDGE_API_KEY、寫入 .env (chmod 600)、複製到剪貼簿並重啟 Bridge
# 執行後到 Chrome Extension ⚙️ 設定貼上 (Cmd+V) 到 X-Bridge-Token 即可啟用本機驗證
./script/setup_bridge_token.sh

# 執行完整自動化測試
conda run -n notion_paper_clipper pytest -v
```
