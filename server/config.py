from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

# Load project .env without overriding already-set process environment variables
load_dotenv(dotenv_path=ENV_PATH, override=False)


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    project_root: Path
    data_dir: Path
    db_path: Path

    # Notion
    notion_api_key: str
    notion_version: str

    # Bridge server
    bridge_host: str
    bridge_port: int
    bridge_api_key: str

    # Local LLM (LM Studio)
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    llm_timeout: int
    llm_max_tokens: int

    # PDF storage (CLI downloads)
    papers_download_dir: Path

    # Notification defaults & credentials
    default_notify_line: bool
    default_notify_email: bool
    line_channel_access_token: str
    line_user_id: str
    smtp_server: str
    smtp_port: int
    sender_email: str
    sender_password: str
    receiver_email: str

    @property
    def notion_configured(self) -> bool:
        placeholders = {"", "ntn_your_api_key_here", "your_notion_api_key_here"}
        return self.notion_api_key.strip() not in placeholders


def load_settings() -> Settings:
    load_dotenv(dotenv_path=ENV_PATH, override=False)
    data_dir = PROJECT_ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    papers_dir_raw = os.getenv("PAPERS_DOWNLOAD_DIR", "~/Downloads/Papers").strip() or "~/Downloads/Papers"
    papers_download_dir = Path(papers_dir_raw).expanduser()

    return Settings(
        project_root=PROJECT_ROOT,
        data_dir=data_dir,
        db_path=data_dir / "clipper.db",
        notion_api_key=(os.getenv("NOTION_API_KEY") or os.getenv("NOTION_TOKEN") or "").strip(),
        notion_version=os.getenv("NOTION_VERSION", "2022-06-28").strip(),
        bridge_host=os.getenv("BRIDGE_HOST", "127.0.0.1").strip(),
        bridge_port=int(os.getenv("BRIDGE_PORT") or 8765),
        bridge_api_key=(os.getenv("BRIDGE_API_KEY") or "").strip(),
        llm_base_url=os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:1234/v1").strip().rstrip("/"),
        llm_model=os.getenv("LOCAL_LLM_MODEL", "meta/muse-glimmer-1.5").strip(),
        llm_api_key=os.getenv("LOCAL_LLM_API_KEY", "lm-studio").strip(),
        llm_timeout=int(os.getenv("LOCAL_LLM_TIMEOUT") or 600),
        llm_max_tokens=int(os.getenv("LOCAL_LLM_MAX_TOKENS") or 16384),
        papers_download_dir=papers_download_dir,
        default_notify_line=_parse_bool(os.getenv("DEFAULT_NOTIFY_LINE"), True),
        default_notify_email=_parse_bool(os.getenv("DEFAULT_NOTIFY_EMAIL"), False),
        line_channel_access_token=(
            os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
            or os.getenv("LINE_ACCESS_TOKEN")
            or os.getenv("LINE_ASSESS_TOKEN")
            or ""
        ).strip(),
        line_user_id=(os.getenv("LINE_USER_ID") or os.getenv("USER_ID") or "").strip(),
        smtp_server=os.getenv("SMTP_SERVER", "smtp.gmail.com").strip(),
        smtp_port=int(os.getenv("SMTP_PORT") or 587),
        sender_email=(os.getenv("SENDER_EMAIL") or "").strip(),
        sender_password=(os.getenv("SENDER_PASSWORD") or "").strip(),
        receiver_email=(os.getenv("RECEIVER_EMAIL") or "").strip(),
    )
