from __future__ import annotations

from server.schemas import PaperMetadata, SummaryResult
from server.services.notion_writer import (
    build_dynamic_properties,
    build_page_blocks,
    normalize_iso_date,
)


def _sample_paper() -> PaperMetadata:
    return PaperMetadata(
        title="MHC-I Neoantigen Presentation Modeling",
        authors=["Wei-Lin Su", "Jane Doe"],
        date="2025/06/15",
        year=2025,
        venue="Nature Biotechnology",
        doi="10.1038/s41587-025-12345-6",
        abstract="A" * 2600,  # exceeds single Notion 2000-char block limit
        url="https://www.nature.com/articles/s41587-025-12345-6",
        pdf_url="https://www.nature.com/articles/s41587-025-12345-6.pdf",
        paper_type="Journal",
        citations=42,
        bibtex="@article{su2025mhc,\n  title = {{MHC-I Neoantigen Presentation Modeling}}\n}",
    )


def _sample_summary() -> SummaryResult:
    return SummaryResult(
        tldr="利用多模態模型提升腫瘤新抗原 MHC-I 呈現預測準確率。",
        suggested_tags=["Cancer Vaccine", "MHC-I", "Deep Learning, Model"],
        markdown=(
            "## 一句話重點 (TL;DR)\n"
            "利用多模態模型提升腫瘤新抗原 MHC-I 呈現預測準確率。\n\n"
            "## 核心研究問題\n"
            "- 解決稀有 HLA 等位基因訓練樣本不足問題。\n\n"
            "## 建議標籤\n"
            "Cancer Vaccine, MHC-I, Deep Learning\n"
        ),
        model="meta/muse-glimmer-1.5",
    )


def test_normalize_iso_date():
    assert normalize_iso_date("2025/6/5") == "2025-06-05"
    assert normalize_iso_date("2024-03") == "2024-03-01"
    assert normalize_iso_date("2023 May 17") == "2023-05-17"
    assert normalize_iso_date("", year=2022) == "2022-01-01"


def test_dynamic_properties_english_schema():
    schema = {
        "Name": {"type": "title"},
        "URL": {"type": "url"},
        "Authors": {"type": "rich_text"},
        "Venue": {"type": "rich_text"},
        "Year": {"type": "number"},
        "Citations": {"type": "number"},
        "Published": {"type": "date"},
        "DOI": {"type": "rich_text"},
        "Tags": {"type": "multi_select"},
        "Type": {"type": "select"},
        "Status": {"type": "select", "select": {"options": [{"name": "To Read"}, {"name": "Done"}]}},
        "TLDR": {"type": "rich_text"},
    }
    props = build_dynamic_properties(schema, _sample_paper(), _sample_summary(), user_tags=["Priority"])
    assert props["Name"]["title"][0]["text"]["content"] == "MHC-I Neoantigen Presentation Modeling"
    assert props["URL"]["url"].startswith("https://www.nature.com/")
    assert props["Year"]["number"] == 2025
    assert props["Citations"]["number"] == 42
    assert props["Published"]["date"]["start"] == "2025-06-15"
    assert props["Status"]["select"]["name"] == "To Read"
    assert props["Type"]["select"]["name"] == "Journal"
    tag_names = [t["name"] for t in props["Tags"]["multi_select"]]
    assert "Priority" in tag_names
    assert "Cancer Vaccine" in tag_names
    # Commas must be stripped from multi_select names
    assert all("," not in t for t in tag_names)


def test_dynamic_properties_chinese_and_minimal_schemas():
    zh_schema = {
        "標題": {"type": "title"},
        "連結": {"type": "url"},
        "作者": {"type": "rich_text"},
        "期刊/會議": {"type": "select"},
        "發表日期": {"type": "date"},
        "標籤": {"type": "multi_select"},
        "狀態": {"type": "select", "select": {"options": [{"name": "未讀"}, {"name": "已讀"}]}},
    }
    zh_props = build_dynamic_properties(zh_schema, _sample_paper(), _sample_summary())
    assert "標題" in zh_props
    assert zh_props["連結"]["url"].startswith("https://www.nature.com/")
    assert zh_props["期刊/會議"]["select"]["name"] == "Nature Biotechnology"
    assert zh_props["狀態"]["select"]["name"] == "未讀"

    minimal_schema = {"Title": {"type": "title"}}
    min_props = build_dynamic_properties(minimal_schema, _sample_paper(), _sample_summary())
    assert list(min_props.keys()) == ["Title"]


def test_build_page_blocks_chunks_long_abstract_and_includes_bibtex():
    blocks = build_page_blocks(
        _sample_paper(),
        summary=_sample_summary(),
        user_notes="Check Table 2 for HLA-A*02:01 benchmarks.",
        local_pdf_filename="Papers/2025_MHC-I_Neoantigen_Presentation_Modeling.pdf",
    )
    assert blocks[0]["type"] == "callout"
    assert "Papers/2025_MHC-I" in blocks[0]["callout"]["rich_text"][0]["text"]["content"]

    toggles = [b for b in blocks if b["type"] == "toggle"]
    assert len(toggles) == 2
    abstract_toggle = toggles[0]
    assert abstract_toggle["toggle"]["rich_text"][0]["text"]["content"] == "Original Abstract"
    # 2600 chars split into 2 paragraph blocks <= 1950 chars each
    assert len(abstract_toggle["toggle"]["children"]) == 2
    assert toggles[1]["toggle"]["children"][0]["type"] == "code"
    assert toggles[1]["toggle"]["children"][0]["code"]["language"] == "bibtex"
