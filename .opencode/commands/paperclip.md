---
description: Clip a journal/conference article URL or local HTML file into a specified Notion Database (Notion MCP first, CLI fallback)
---

請執行 `paperclip` skill 來處理使用者的文獻收錄請求：

輸入參數：`$ARGUMENTS`

請依照以下步驟處理：
1. 從輸入參數中解析出：
   - `<source>`：論文網址（`https://...`）、本地 `.html` 檔案路徑、DOI 或 arXiv ID。
   - `<target>`：目標 Notion Database 名稱、Database URL 或包含內嵌 Database 的 Notion Page URL。
2. **若已連線 Notion MCP（預設優先）**：
   - 先於 `/Users/suweilin/projects/notion_paper_clipper` 用 `conda run -n notion_paper_clipper python` 呼叫 `fetch_and_parse_source` + `enrich_metadata` 擷取完整 Metadata、Abstract 與 BibTeX（不傳送 PDF 全文給 LLM）。
   - 用 Notion MCP (`notion-fetch` / `notion-search`) 取得目標資料庫的 `collection://...` schema，確認不重複、必要時以 `notion-update-data-source` 補齊 select/multi_select 選項，再用 `notion-create-pages` 建立含繁體中文結構化筆記、Original Abstract 與 BibTeX 的文獻頁面。
3. **若 Notion MCP 不可用，或使用者明確指定使用本機 CLI / LINE 通知 / 下載 PDF**：
   - 執行 `conda run -n notion_paper_clipper python script/paperclip.py "<source>" "<target>"`（對應加上 `--download-pdf`、`--notes`、`--tags`、`--no-llm`、`--no-line`、`--email`）。
4. 完成後以繁體中文回報：文獻標題、出處/年份、目標 Database、Notion 頁面連結與已寫入欄位。
