"""Read a secret: environment variable first, then Streamlit secrets, then the local secrets file.

Placeholders from the template ("paste-…") count as missing. Values are never logged.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

SECRETS_PATH = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"
PLACEHOLDER_PREFIX = "paste-"


def read_secret(name: str, path: Path | None = None) -> str | None:
    path = path or SECRETS_PATH          # looked up at call time so tests can point it elsewhere
    value = os.environ.get(name)
    if not value:
        try:
            import streamlit as st

            value = st.secrets.get(name)
        except Exception:
            value = None
    if not value and path.exists():
        try:
            value = tomllib.loads(path.read_text(encoding="utf-8")).get(name)
        except Exception:
            value = None
    value = value.strip() if isinstance(value, str) else ""
    return None if not value or value.startswith(PLACEHOLDER_PREFIX) else value
