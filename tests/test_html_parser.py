from __future__ import annotations

from pathlib import Path

from server.services.html_parser import fetch_and_parse_source, parse_paper_html
from server.services.metadata_enricher import generate_bibtex


def test_parse_highwire_journal_html():
    html = """
    <html>
      <head>
        <meta name="citation_title" content="Neoantigen mRNA Vaccines in Solid Tumors" />
        <meta name="citation_author" content="Alice Chen" />
        <meta name="citation_author" content="Bob Lin" />
        <meta name="citation_publication_date" content="2025/04/12" />
        <meta name="citation_journal_title" content="Nature Medicine" />
        <meta name="citation_doi" content="https://doi.org/10.1038/s41591-025-00001-x" />
        <meta name="citation_pdf_url" content="/articles/s41591-025-00001-x.pdf" />
        <meta name="citation_abstract" content="Personalized neoantigen vaccines elicit durable T-cell responses." />
      </head>
      <body><h1>Fallback</h1></body>
    </html>
    """
    meta = parse_paper_html(html, url="https://www.nature.com/articles/s41591-025-00001-x")
    assert meta.title == "Neoantigen mRNA Vaccines in Solid Tumors"
    assert meta.authors == ["Alice Chen", "Bob Lin"]
    assert meta.year == 2025
    assert meta.venue == "Nature Medicine"
    assert meta.paper_type == "Journal"
    assert meta.doi == "10.1038/s41591-025-00001-x"
    assert meta.pdf_url == "https://www.nature.com/articles/s41591-025-00001-x.pdf"
    assert "durable T-cell responses" in meta.abstract

    bib = generate_bibtex(meta)
    assert "@article{chen2025neoantigen," in bib
    assert "doi = {10.1038/s41591-025-00001-x}" in bib


def test_parse_arxiv_html():
    html = """
    <html>
      <head>
        <meta name="citation_title" content="Tree of Thoughts: Deliberate Problem Solving" />
        <meta name="citation_author" content="Yao, Shunyu" />
        <meta name="citation_date" content="2023/05/17" />
        <meta name="citation_arxiv_id" content="2305.10601" />
      </head>
      <body>
        <blockquote class="abstract">Abstract: Language models are increasingly being deployed for reasoning.</blockquote>
      </body>
    </html>
    """
    meta = parse_paper_html(html, url="https://arxiv.org/abs/2305.10601")
    assert meta.arxiv_id == "2305.10601"
    assert meta.venue == "arXiv"
    assert meta.paper_type == "Preprint"
    assert meta.pdf_url == "https://arxiv.org/pdf/2305.10601.pdf"
    assert meta.abstract.startswith("Language models are increasingly")


def test_parse_local_html_file(tmp_path: Path):
    html_file = tmp_path / "sample_paper.html"
    html_file.write_text(
        """
        <html>
          <head>
            <link rel="canonical" href="https://pubmed.ncbi.nlm.nih.gov/38123456/" />
            <meta name="citation_title" content="Immunopeptidomics for MHC-I Prediction" />
            <meta name="citation_author" content="Jane Doe" />
            <meta name="citation_journal_title" content="Bioinformatics" />
            <meta name="citation_publication_date" content="2024-09-01" />
          </head>
          <body>
            <div id="eng-abstract">Deep learning improves MHC class I peptide presentation prediction across alleles.</div>
          </body>
        </html>
        """,
        encoding="utf-8",
    )
    meta = fetch_and_parse_source(str(html_file))
    assert meta.title == "Immunopeptidomics for MHC-I Prediction"
    assert meta.pmid == "38123456"
    assert meta.year == 2024
    assert "MHC class I" in meta.abstract
