---
name: paperclip
description: 擷取期刊或會議文獻網址 / 本地 HTML 檔案（或 DOI / arXiv ID），自動解析與補齊 Metadata 與 BibTeX，優先透過 Notion MCP 直接寫入指定 Notion Database（支援 Page 內嵌 Database，免手動設定 NOTION_API_KEY），亦可選用本地 CLI 搭配 LM Studio 與 LINE/Email 通知。支援 `/paperclip <url_or_html> <database_name_or_url>`。
---

# skill: paperclip

將學術文獻（網頁 URL、本地 `.html` 檔案、DOI 或 arXiv ID）擷取並建立成指定 Notion Database 中的文獻頁面。

## 兩種執行模式

### 模式 A：Notion MCP 模式（推薦，於 OpenCode / Antigravity 具備 Notion MCP 時優先使用）

無需手動建立 Notion Integration 或逐一 Connect 資料庫，並可直接解析 Notion Page URL 裡面的內嵌 Database：

1. **擷取並補齊文獻資訊**（自動掃描網頁、Crossref/PubMed/OpenAlex 與公開 PDF 的 GitHub 程式碼連結 `repo_url` 及所屬大公司／學校機構 `institutions`，絕不傳送 PDF 全文給 LLM）：
   ```bash
   cd /Users/suweilin/projects/notion_paper_clipper
   conda run -n notion_paper_clipper python -c '
   import json, sys
   from server.services.html_parser import fetch_and_parse_source
   from server.services.metadata_enricher import enrich_metadata
   meta = enrich_metadata(fetch_and_parse_source(sys.argv[1]), scan_pdf_for_repo=True)
   print(json.dumps(meta.model_dump(), ensure_ascii=False, indent=2))
   ' "<URL或HTML路徑>"
   ```
2. **取得目標 Database Schema**：
   - 若使用者給的是 **Notion Page URL** 或 **Database URL**：呼叫 `notion-fetch` 取得內嵌的 `collection://...` `data_source_id`，再對該 `collection://...` 呼叫 `notion-fetch` 取得確切欄位名稱與型別（若資料庫有 `repo` 欄位填入 `repo_url`；若有 `institution` 欄位填入正規化後的 `institutions` 大公司／學校機構清單，並於 Callout 完整列出）。
   - 若使用者給的是 **Database 名稱**：呼叫 `notion-search` 搜尋該資料庫並 `notion-fetch` 其 `collection://...`。
3. **檢查重複 & 補齊 Select / Multi-Select 選項**：
   - 呼叫 `notion-query-data-sources`（`rows` 模式）確認該 URL 尚未重複收錄。
   - 若目標資料庫的 `select` / `multi_select` 欄位尚未建立對應的期刊或關鍵字選項，先用 `notion-update-data-source` 的 `ALTER COLUMN ... SET SELECT/MULTI_SELECT(...)`（保留所有既有選項並新增新選項）擴充選項。
4. **產生繁體中文結構化筆記並建檔**：
   - 依據擷取到的 Metadata + Abstract 撰寫繁體中文結構化重點筆記（TL;DR、核心研究問題、主要方法、關鍵發現、限制與風險），搭配 Callout、折疊 Original Abstract 與折疊 BibTeX。
   - 呼叫 `notion-create-pages` 寫入 `data_source_id` 對應的欄位與頁面內文。
5. **（選配）若使用者要求下載 PDF 或發送 LINE/Email 通知**：
   - PDF 下載至 `~/Downloads/Papers/<Year>_<SafeTitle>.pdf`；LINE/Email 透過 `server/services/notifier.py` 發送。

---

### 模式 B：獨立 Python CLI 模式（無 Notion MCP 或需批次腳本／LINE 自動通知時使用）

```bash
cd /Users/suweilin/projects/notion_paper_clipper
conda run -n notion_paper_clipper python script/paperclip.py --list-databases
conda run -n notion_paper_clipper python script/paperclip.py "<URL或HTML路徑>" "<Database名稱>"
```

常用旗標：`--download-pdf`、`--no-llm`、`--no-line`、`--email`、`--notes "..."`、`--tags "Tag1,Tag2"`、`--dry-run`、`--allow-duplicate`。

## 安全與規範

- 絕對不要印出 `.env` 內的任何金鑰或 Token。
- 不傳送 PDF 全文給 LLM，摘要僅根據 Metadata 與 Abstract。
- 完成後回報：文獻標題、作者、出處/年份、DOI、目標 Database、新建 Notion Page 連結與已填入欄位。
