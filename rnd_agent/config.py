"""Runtime configuration helpers.

The app intentionally avoids framework-specific settings so it can run on a
plain Python installation. Values can be supplied through environment variables
or a local .env file next to app.py.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict


ROOT_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT_DIR / "static"


def load_dotenv(path: Path | None = None) -> None:
    """Load simple KEY=VALUE lines without adding a python-dotenv dependency."""
    env_path = path or (ROOT_DIR / ".env")
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def env() -> Dict[str, str]:
    load_dotenv()
    return {
        "LAW_API_KEY": os.environ.get("LAW_API_KEY", ""),
        "LAW_API_URL": os.environ.get("LAW_API_URL", "https://www.law.go.kr/DRF"),
        "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY", ""),
        "OPENAI_MODEL": os.environ.get("OPENAI_MODEL", "gpt-5.5"),
        "HOST": os.environ.get("HOST", "127.0.0.1"),
        "PORT": os.environ.get("PORT", "8088"),
    }


def public_status() -> Dict[str, object]:
    values = env()
    return {
        "law_api_configured": bool(values["LAW_API_KEY"]),
        "openai_configured": bool(values["OPENAI_API_KEY"]),
        "openai_model": values["OPENAI_MODEL"],
    }

