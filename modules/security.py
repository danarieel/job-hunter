"""Redact credentials and personally identifiable information.

The helpers in this module are intended for outbound LLM payloads and logs.
They are defense-in-depth controls, not a substitute for data minimization.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

SENSITIVE_KEYS = {
    "key",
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
    "private_key",
    "authorization",
    "proxy_authorization",
    "cookie",
    "set_cookie",
    "session",
    "session_string",
    "telegram_api_hash",
    "telegram_bot_token",
    "openrouter_api_key",
    "hh_access_token",
    "aws_access_key_id",
    "aws_secret_access_key",
    "secret_access_key",
    "api_secret",
    "client_secret",
    "refresh_token",
    "signature",
    "cookie",
    "set_cookie",
}

PII_KEYS = {
    "email",
    "email_address",
    "phone",
    "phone_number",
    "mobile",
    "full_name",
    "first_name",
    "last_name",
    "date_of_birth",
    "birth_date",
    "address",
    "home_address",
    "chat_id",
    "user_id",
    "telegram_id",
    "username",
    "ip_address",
    "client_ip",
    "remote_addr",
    "postal_code",
}

_KEY_NORMALIZER = re.compile(r"[^a-z0-9]")
_SECRET_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/]+=*"),
    re.compile(r"(?i)\b(?:authorization|proxy-authorization|api[-_]?key|x-api-key)\s*[:=]\s*[^\s,;}]+"),
    re.compile(
        r"(?i)\b(?:access[-_]?token|refresh[-_]?token|auth[-_]?token|client[-_]?secret|"
        r"api[-_]?key|api[-_]?secret|aws[-_]?access[-_]?key[-_]?id|aws[-_]?secret[-_]?access[-_]?key|"
        r"secret[-_]?access[-_]?key|password|passwd|secret|token|key|signature|cookie|session)\s*[:=]\s*[^\s,;}]+"
    ),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"(?i)https?://[^\s/@:]+:[^\s/@]+@"),
    re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    ),
)
_EMAIL_PATTERN = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
_PII_LABEL_PATTERNS = (
    re.compile(r"(?i)\b(?:full\s+name|first\s+name|last\s+name|name|фио|имя|фамилия)\s*[:=]\s*[^,\n;|]+"),
    re.compile(r"(?i)\b(?:home\s+address|residential\s+address|mailing\s+address|address|домашний\s+адрес|адрес)\s*[:=]\s*[^\n;|]+"),
    re.compile(r"(?i)\b(?:date\s+of\s+birth|birth\s+date|dob|дата\s+рождения)\s*[:=]\s*[^,\n;|]+"),
)
_PHONE_PATTERN = re.compile(
    r"(?i)(?:\b(?:phone|mobile|tel|telephone|телефон|мобильный)\s*[:=]?\s*|\+)"
    r"\s*\+?\d[\d().\s-]{7,}\d"
    r"|(?<!\w)(?:\(\d{2,4}\)\s*\d{3}[\s.-]\d{2}[\s.-]\d{2}"
    r"|\d{3}[-.]\d{3}[-.]\d{4}"
    r"|8[\s.-]\d{3}[\s.-]\d{3}[\s.-]\d{2}[\s.-]\d{2})(?!\w)"
)


def _normalise_key(key: Any) -> str:
    """Normalise key spelling so snake, kebab, and camel variants match."""
    return _KEY_NORMALIZER.sub("", str(key).casefold())


_NORMALISED_SENSITIVE_KEYS = {_normalise_key(key) for key in SENSITIVE_KEYS | PII_KEYS}


def _mask_phone(match: re.Match[str]) -> str:
    """Mask a phone-like sequence only when it contains 9 to 15 digits."""
    digits = re.sub(r"\D", "", match.group(0))
    return REDACTED if 9 <= len(digits) <= 15 else match.group(0)


def mask_text(text: str) -> str:
    """Redact credential patterns, email addresses, and phone-like PII."""
    if not isinstance(text, str) or not text:
        return text
    masked = text
    for pattern in _SECRET_PATTERNS:
        masked = pattern.sub(REDACTED, masked)
    for pattern in _PII_LABEL_PATTERNS:
        masked = pattern.sub(REDACTED, masked)
    masked = _EMAIL_PATTERN.sub(REDACTED, masked)
    return _PHONE_PATTERN.sub(_mask_phone, masked)


def scrub_payload(obj: Any) -> Any:
    """Recursively redact secret/PII fields and sensitive fragments in text."""
    if isinstance(obj, Mapping):
        return {
            key: REDACTED if _normalise_key(key) in _NORMALISED_SENSITIVE_KEYS else scrub_payload(value)
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [scrub_payload(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(scrub_payload(item) for item in obj)
    if isinstance(obj, bytes):
        return mask_text(obj.decode("utf-8", errors="replace"))
    if isinstance(obj, str):
        return mask_text(obj)
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, (set, frozenset)):
        return [scrub_payload(item) for item in obj]
    return mask_text(str(obj))


def scrub_json(payload: Any) -> str:
    """Serialize a redacted payload as Unicode-preserving JSON."""
    return json.dumps(scrub_payload(payload), ensure_ascii=False)


def extract_sensitive_keys(payload: Any) -> list[str]:
    """Return original names of secret and PII fields found recursively."""
    found: list[str] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, Mapping):
            for key, value in obj.items():
                if _normalise_key(key) in _NORMALISED_SENSITIVE_KEYS:
                    found.append(str(key))
                walk(value)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                walk(item)

    walk(payload)
    return found
