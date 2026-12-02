"""Security helpers for LLM payloads and logs.

Goals:
* Never leak secrets (API keys, tokens, passwords) into LLM prompts/logs.
* Never hard-code secrets — everything comes from env vars / `.env` (ignored by git).
* Use `.gitignore` for `.env`, `job_hunter.sqlite`, `.tg_session`.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Keys that *must never* travel inside LLM payloads as raw values.
SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "token",
    "auth_token",
    "access_token",
    "bearer_token",
    "client_secret",
    "refresh_token",
    "key",
}

# Patterns found inside free-form text (e.g. resume / vacancy description)
# that look like credentials and must be redacted before hitting the LLM.
SECRET_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9_.\-+/=]{10,}", re.IGNORECASE),
    re.compile(r"(?:Authorization|Api-Key|X-Api-Key)\s*:\s*[^\s,;}]+", re.IGNORECASE),
    re.compile(r"(?:token|secret|key|password)\s*[:=]\s*[^\s,;}]{8,}", re.IGNORECASE),
]


def mask_text(text: str) -> str:
    """Redact credential-looking fragments inside a free-form string."""
    if not text:
        return text
    masked = text
    for pat in SECRET_PATTERNS:
        masked = pat.sub("[REDACTED]", masked)
    return masked


def scrub_payload(obj: Any) -> Any:
    """Recursively scrub sensitive dict keys from JSON payloads bound for an LLM."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if str(k).lower() in SENSITIVE_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = scrub_payload(v)
        return out
    if isinstance(obj, list):
        return [scrub_payload(item) for item in obj]
    if isinstance(obj, str):
        return mask_text(obj)
    return obj


def scrub_json(payload: dict) -> str:
    """Return JSON-safe string with sensitive keys redacted (for debugging logs)."""
    return json.dumps(scrub_payload(payload), ensure_ascii=False)


def extract_sensitive_keys(payload: dict) -> list[str]:
    """Return names of sensitive keys detected in a payload (for audit)."""
    found: list[str] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in SENSITIVE_KEYS:
                    found.append(str(k))
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(payload)
    return found
