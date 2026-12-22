from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from server.app import create_app
from server.config import Settings
from server.services.institution_extractor import scan_pdf_for_institutions
from server.services.repo_finder import scan_pdf_for_repos
from server.services.url_safety import safe_fetch_public_bytes, validate_public_http_url


def _settings(tmp_path: Path, bridge_api_key: str = "") -> Settings:
    return Settings(
        project_root=tmp_path,
        data_dir=tmp_path,
        db_path=tmp_path / "sec_test.db",
        notion_api_key="ntn_test_fake",
        notion_version="2022-06-28",
        bridge_host="127.0.0.1",
        bridge_port=8765,
        bridge_api_key=bridge_api_key,
        llm_base_url="http://127.0.0.1:1234/v1",
        llm_model="meta/muse-glimmer-1.5",
        llm_api_key="lm-studio",
        llm_timeout=600,
        llm_max_tokens=16384,
        papers_download_dir=tmp_path / "Papers",
        default_notify_line=True,
        default_notify_email=False,
        line_channel_access_token="",
        line_user_id="",
        smtp_server="smtp.gmail.com",
        smtp_port=587,
        sender_email="",
        sender_password="",
        receiver_email="",
    )


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:1234/v1/models",
        "http://localhost:8765/databases",
        "http://192.168.1.10/secret.pdf",
        "http://10.0.0.1/internal.pdf",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "/etc/passwd",
    ],
)
def test_validate_public_http_url_blocks_ssrf_and_non_http(bad_url: str):
    with pytest.raises(ValueError):
        validate_public_http_url(bad_url)


def test_safe_fetch_blocks_redirect_to_localhost(monkeypatch):
    monkeypatch.setattr("server.services.url_safety.validate_public_http_url", lambda u: (
        (_ for _ in ()).throw(ValueError("Blocked loopback")) if "127.0.0.1" in u else u
    ))

    class _RedirectResp:
        status_code = 302
        headers = {"Location": "http://127.0.0.1:1234/v1/models"}
        def close(self): pass

    monkeypatch.setattr("server.services.url_safety.requests.get", lambda *a, **kw: _RedirectResp())
    with pytest.raises(ValueError, match="Blocked loopback"):
        safe_fetch_public_bytes("https://example.org/paper.pdf")


def test_pdf_scanners_block_local_files_by_default(tmp_path: Path):
    pdf_path = tmp_path / "local.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    pdf_path.write_bytes(buf.getvalue())

    # Default allow_local_file=False must refuse reading local filesystem paths
    assert scan_pdf_for_repos(str(pdf_path), allow_local_file=False) == []
    assert scan_pdf_for_institutions(str(pdf_path), allow_local_file=False) == []


def test_api_rejects_non_http_urls_and_dns_rebinding_host(tmp_path: Path):
    app = create_app(_settings(tmp_path, bridge_api_key="tok-123"))
    client = TestClient(app)

    # DNS rebinding attempt with evil Host header -> 403
    r_host = client.get("/health", headers={"Host": "evil.attacker.com:8765"})
    assert r_host.status_code == 403

    # Non-http pdf_url in /save-paper -> 422 validation error
    r_bad = client.post(
        "/save-paper",
        headers={"X-Bridge-Token": "tok-123"},
        json={
            "database_id": "db-1",
            "title": "Test",
            "url": "https://arxiv.org/abs/2305.10601",
            "pdf_url": "file:///etc/passwd",
        },
    )
    assert r_bad.status_code == 422
