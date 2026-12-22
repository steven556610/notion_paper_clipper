---
name: paperclip
description: 擷取期刊或會議文獻網址 / 本地 HTML 檔案（或 DOI / arXiv ID），自動解析與補齊 Metadata 與 BibTeX，優先透過 Notion MCP 直接寫入指定 Notion Database（支援 Page 內嵌 Database），亦可選用本地 CLI 搭配 LM Studio 與 LINE/Email 通知。支援 `/paperclip <url_or_html> <database_name_or_url>`。
---

# skill: paperclip

把期刊或會議文獻（URL、本地 `.html` 檔案、DOI 或 arXiv ID）擷取並建立成指定 Notion Table Database 中的頁面。

## 模式 A：Notion MCP 模式（優先）

1. 在 `/Users/suweilin/projects/notion_paper_clipper` 透過 `conda run -n notion_paper_clipper python` 呼叫 `server.services.html_parser.fetch_and_parse_source` 與 `server.services.metadata_enricher.enrich_metadata(..., scan_pdf_for_repo=True)` 取得乾淨的 Metadata、Abstract、`institutions`（大公司／名校機構）、`repo_url`/`repo_urls` 與 BibTeX（PDF 掃描僅抽程式碼與首頁機構，絕不傳送 PDF 全文給 LLM）。
2. 透過 Notion MCP（`notion-fetch` / `notion-search`）取得目標 Page 內嵌或獨立 Database 的 `collection://...` schema，以 `notion-query-data-sources` 檢查是否已存在，必要時以 `notion-update-data-source` 新增缺失的 `select` / `multi_select` 選項（包含 `institution`、`keyword`、`journal`，務必保留既有選項）。
3. 依據 Metadata + Abstract 撰寫繁體中文結構化筆記，透過 `notion-create-pages` 建立頁面（含 `institution`、`repo` 欄位、Callout、結構化筆記、折疊 Original Abstract 與 BibTeX）。

## 模式 B：獨立 CLI 模式（備援 / 批次 / LINE 通知）

```bash
cd /Users/suweilin/projects/notion_paper_clipper
conda run -n notion_paper_clipper python script/paperclip.py --list-databases
conda run -n notion_paper_clipper python script/paperclip.py "<URL或HTML路徑>" "<Database名稱>"
```

## 注意事項

- 絕對不要印出 `.env` 內的任何金鑰或 Token。
- 完成後回報文獻標題、目標 Database、Notion 頁面連結與已填入欄位。
