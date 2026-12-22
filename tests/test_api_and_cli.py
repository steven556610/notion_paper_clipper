from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from server.app import create_app
from server.config import Settings
from server.schemas import DatabaseInfo, SummaryResult


def _test_settings(tmp_path: Path, bridge_api_key: str = "") -> Settings:
    return Settings(
        project_root=tmp_path,
        data_dir=tmp_path,
        db_path=tmp_path / "test_clipper.db",
        notion_api_key="ntn_test_fake_key",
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


def test_health_databases_and_save_paper_pipeline(tmp_path: Path, monkeypatch):
    cfg = _test_settings(tmp_path)
    app = create_app(cfg)

    # Mock external calls
    monkeypatch.setattr("server.app.check_llm_connection", lambda _cfg: (True, ["meta/muse-glimmer-1.5"]))
    monkeypatch.setattr(
        app.state.notion_writer,
        "list_databases",
        lambda refresh=False, include_all=False: [
            DatabaseInfo(id="db-1", name="Reading List", properties=["Name", "URL", "Tags"], is_literature=True),
            DatabaseInfo(id="db-2", name="Cancer Vaccine Papers", properties=["Title", "DOI"], is_literature=True),
        ],
    )
    monkeypatch.setattr("server.services.pipeline.enrich_metadata", lambda p, **_kw: p)
    monkeypatch.setattr(
        "server.services.pipeline.summarize_paper",
        lambda paper, settings, user_notes="": SummaryResult(
            tldr="測試一句話摘要",
            suggested_tags=["Cancer Vaccine", "Bioinformatics"],
            markdown="## 一句話重點 (TL;DR)\n測試一句話摘要",
            model=settings.llm_model,
        ),
    )

    created_calls: list[dict] = []

    def _fake_create_page(**kwargs):
        created_calls.append(kwargs)
        return {
            "page_id": "page-123",
            "url": "https://www.notion.so/page-123",
            "database_name": "Cancer Vaccine Papers",
            "duplicate": False,
        }

    monkeypatch.setattr(app.state.notion_writer, "create_paper_page", _fake_create_page)

    notif_calls: list[dict] = []

    def _fake_notify(settings, **kwargs):
        notif_calls.append(kwargs)
        return {"line": kwargs["notify_line"], "email": kwargs["notify_email"]}

    monkeypatch.setattr("server.services.pipeline.notify_paper_saved", _fake_notify)

    client = TestClient(app)

    # 1. Health endpoint
    h = client.get("/health")
    assert h.status_code == 200
    h_data = h.json()
    assert h_data["notion_configured"] is True
    assert h_data["llm_reachable"] is True
    assert h_data["defaults"] == {"notify_line": True, "notify_email": False}

    # 2. Databases endpoint
    dbs = client.get("/databases")
    assert dbs.status_code == 200
    assert len(dbs.json()) == 2

    # 3. Save paper endpoint (TestClient executes BackgroundTasks synchronously)
    res = client.post(
        "/save-paper",
        json={
            "database_id": "db-2",
            "database_name": "Cancer Vaccine Papers",
            "title": "Test Neoantigen Paper",
            "authors": ["Alice Chen"],
            "year": 2026,
            "venue": "Nature",
            "url": "https://www.nature.com/articles/test-1",
            "use_llm": True,
            "notify_line": True,
            "notify_email": False,
        },
    )
    assert res.status_code == 200
    job_id = res.json()["job_id"]

    # 4. Verify job completed & notifications honored defaults
    job_resp = client.get(f"/jobs/{job_id}")
    assert job_resp.status_code == 200
    job_data = job_resp.json()
    assert job_data["status"] == "done"
    assert job_data["notion_url"] == "https://www.notion.so/page-123"
    assert len(created_calls) == 1
    assert len(notif_calls) == 1
    assert notif_calls[0]["notify_line"] is True
    assert notif_calls[0]["notify_email"] is False


def test_bridge_token_protection(tmp_path: Path, monkeypatch):
    cfg = _test_settings(tmp_path, bridge_api_key="super-secret-local-token")
    app = create_app(cfg)
    monkeypatch.setattr(app.state.notion_writer, "list_databases", lambda refresh=False, include_all=False: [])
    client = TestClient(app)

    assert client.get("/databases").status_code == 401
    assert client.get("/databases", headers={"X-Bridge-Token": "wrong"}).status_code == 401
    assert client.get("/databases", headers={"X-Bridge-Token": "super-secret-local-token"}).status_code == 200


def test_list_databases_filters_noise_and_sorts_pinned_literature(tmp_path: Path, monkeypatch):
    import json
    from server.services.notion_writer import NotionWriter

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "pinned_databases.json").write_text(
        json.dumps({"pinned_database_ids": ["aaaaaaaa111122223333444455556666"]}),
        encoding="utf-8",
    )
    cfg = _test_settings(tmp_path)
    writer = NotionWriter(cfg)

    class _FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return {
                "has_more": False,
                "results": [
                    {"id": "1111", "title": [{"plain_text": "New database"}], "properties": {"Name": {}, "Select": {}}},
                    {"id": "2222", "title": [{"plain_text": "Daily Progress Log"}], "properties": {"Name": {}, "Date": {}}},
                    {"id": "3333", "title": [{"plain_text": "Cancer Vaccine literature"}], "properties": {"Name": {}, "html": {}, "journal": {}, "repo": {}}},
                    {"id": "aaaaaaaa-1111-2222-3333-444455556666", "title": [{"plain_text": "Model editing literature"}], "properties": {"Name": {}, "html": {}, "repo": {}}},
                ],
            }

    monkeypatch.setattr("server.services.notion_writer.requests.post", lambda *a, **kw: _FakeResp())

    filtered = writer.list_databases(refresh=True, include_all=False)
    names = [d.name for d in filtered]
    assert "New database" not in names
    assert names[0] == "Model editing literature"
    assert filtered[0].is_pinned is True
    assert names[1] == "Cancer Vaccine literature"
    assert filtered[1].is_literature is True

    all_dbs = writer.list_databases(refresh=False, include_all=True)
    assert any(d.name == "New database" for d in all_dbs)
