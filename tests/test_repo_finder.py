from __future__ import annotations

import io

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

from server.schemas import PaperMetadata
from server.services.notion_writer import build_dynamic_properties, build_page_blocks
from server.services.repo_finder import (
    extract_repos_from_html,
    normalize_repo_url,
    scan_pdf_bytes_for_repos,
)


def test_normalize_repo_url_filters_and_prioritizes():
    assert normalize_repo_url("https://github.com/SakanaAI/AI-Scientist.git") == (
        "https://github.com/SakanaAI/AI-Scientist",
        15,
    )
    assert normalize_repo_url("https://github.com/karpathy/nanoGPT&#xA;") == (
        "https://github.com/karpathy/nanoGPT",
        15,
    )
    assert normalize_repo_url("https://huggingface.co/datasets/org/bio-data") == (
        "https://huggingface.co/datasets/org/bio-data",
        6,
    )
    # Publisher / boilerplate links must be rejected
    assert normalize_repo_url("https://github.com/nature/something") is None
    assert normalize_repo_url("https://github.com/features/copilot") is None


def test_extract_repos_from_html_prioritizes_code_availability_over_references():
    html = """
    <html>
      <body>
        <section id="Sec1">
          <h2>Methods</h2>
          <p>We built on <a href="https://github.com/karpathy/nanoGPT">nanoGPT</a>.</p>
        </section>
        <section id="code-availability" data-title="Code availability">
          <h2>Code availability</h2>
          <p>Our official source code is available at
            <a href="https://github.com/SakanaAI/AI-Scientist">SakanaAI/AI-Scientist</a>
            and <a href="https://github.com/SakanaAI/AI-Scientist-v2">AI-Scientist-v2</a>.
          </p>
        </section>
        <section id="Bib1" data-title="References">
          <h2>References</h2>
          <ol class="c-article-references">
            <li><a href="https://github.com/paul-gauthier/aider">aider</a></li>
          </ol>
        </section>
      </body>
    </html>
    """
    repos = extract_repos_from_html(html, title="Towards end-to-end automation of AI research (AI Scientist)")
    assert repos[0] == "https://github.com/SakanaAI/AI-Scientist"
    assert "https://github.com/SakanaAI/AI-Scientist-v2" in repos
    # Reference-only link should be dropped when non-reference official repos exist
    assert "https://github.com/paul-gauthier/aider" not in repos


def test_extract_repos_huggingface_fallback():
    html = """
    <html>
      <body>
        <section id="abstract">
          <p>Our model weights and code are publicly available at https://huggingface.co/my-lab/neoantigen-lm.</p>
        </section>
      </body>
    </html>
    """
    repos = extract_repos_from_html(html, title="Neoantigen LM")
    assert repos == ["https://huggingface.co/my-lab/neoantigen-lm"]


def test_scan_pdf_bytes_for_uri_annotation():
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    annot = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(100), NumberObject(20)]),
            NameObject("/A"): DictionaryObject(
                {
                    NameObject("/S"): NameObject("/URI"),
                    NameObject("/URI"): TextStringObject("https://github.com/example-lab/awesome-paper"),
                }
            ),
        }
    )
    page[NameObject("/Annots")] = ArrayObject([annot])
    buf = io.BytesIO()
    writer.write(buf)

    repos = scan_pdf_bytes_for_repos(buf.getvalue(), title="Awesome Paper")
    assert repos == ["https://github.com/example-lab/awesome-paper"]


def test_notion_writer_maps_repo_column_and_callout():
    paper = PaperMetadata(
        title="Towards end-to-end automation of AI research",
        url="https://www.nature.com/articles/s41586-026-10265-5",
        repo_url="https://github.com/SakanaAI/AI-Scientist",
        repo_urls=[
            "https://github.com/SakanaAI/AI-Scientist",
            "https://github.com/SakanaAI/AI-Scientist-v2",
        ],
    )
    url_schema = {"Name": {"type": "title"}, "html": {"type": "url"}, "repo": {"type": "url"}}
    props = build_dynamic_properties(url_schema, paper)
    assert props["repo"]["url"] == "https://github.com/SakanaAI/AI-Scientist"

    text_schema = {"Name": {"type": "title"}, "Code": {"type": "rich_text"}}
    props2 = build_dynamic_properties(text_schema, paper)
    assert "SakanaAI/AI-Scientist-v2" in props2["Code"]["rich_text"][0]["text"]["content"]

    blocks = build_page_blocks(paper)
    callout_text = blocks[0]["callout"]["rich_text"][0]["text"]["content"]
    assert "Repo: https://github.com/SakanaAI/AI-Scientist, https://github.com/SakanaAI/AI-Scientist-v2" in callout_text
