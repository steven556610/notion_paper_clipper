from __future__ import annotations

from server.schemas import PaperMetadata
from server.services.html_parser import parse_paper_html
from server.services.institution_extractor import normalize_institutions
from server.services.notion_writer import build_dynamic_properties, build_page_blocks


def test_normalize_institutions_canonical_and_fallback():
    raw = [
        "Google DeepMind, London, UK",
        "Department of Computer Science, Stanford University, Stanford, CA, USA",
        "Sakana AI, Tokyo, Japan",
        "Massachusetts Institute of Technology, Cambridge, MA",
        "Department of Biology, Custom Biotech Institute, Taipei, Taiwan",
    ]
    out = normalize_institutions(raw)
    assert out == [
        "Google DeepMind",
        "Stanford University",
        "Sakana AI",
        "MIT",
        "Custom Biotech Institute",
    ]
    # Must not falsely duplicate Google Research when only Google DeepMind appears
    assert "Google Research" not in out


def test_parse_paper_html_extracts_institutions():
    html = """
    <html>
      <head>
        <meta name="citation_title" content="Test AI Science Paper" />
        <meta name="citation_author" content="Chris Lu" />
        <meta name="citation_author_institution" content="Sakana AI, Tokyo, Japan" />
        <meta name="citation_author_institution" content="University of Oxford, Oxford, UK" />
      </head>
      <body></body>
    </html>
    """
    meta = parse_paper_html(html, url="https://www.nature.com/articles/test")
    assert meta.institutions == ["Sakana AI", "University of Oxford"]


def test_notion_writer_maps_institution_column_and_callout():
    paper = PaperMetadata(
        title="Test AI Science Paper",
        url="https://www.nature.com/articles/test",
        institutions=["Sakana AI", "University of Oxford"],
    )
    schema = {
        "Name": {"type": "title"},
        "institution": {"type": "multi_select"},
    }
    props = build_dynamic_properties(schema, paper)
    assert [x["name"] for x in props["institution"]["multi_select"]] == ["Sakana AI", "University of Oxford"]

    blocks = build_page_blocks(paper)
    assert "Institutions: Sakana AI, University of Oxford" in blocks[0]["callout"]["rich_text"][0]["text"]["content"]
