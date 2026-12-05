"""Regression tests for credential and PII redaction."""
from __future__ import annotations

import json

from modules.security import extract_sensitive_keys, mask_text, scrub_json, scrub_payload


def test_scrub_payload_redacts_normalized_secret_and_pii_keys() -> None:
    payload = {
        "api_key": "api-secret",
        "OPENROUTER_API_KEY": "provider-secret",
        "client-secret": "client-secret",
        "Authorization": "Bearer credential",
        "emailAddress": "person@example.test",
        "phone_number": "+1 202 555 0142",
        "nested": [{"telegram_api_hash": "hash-value", "safe": "hello"}],
    }

    scrubbed = scrub_payload(payload)

    assert scrubbed["api_key"] == "[REDACTED]"
    assert scrubbed["OPENROUTER_API_KEY"] == "[REDACTED]"
    assert scrubbed["client-secret"] == "[REDACTED]"
    assert scrubbed["Authorization"] == "[REDACTED]"
    assert scrubbed["emailAddress"] == "[REDACTED]"
    assert scrubbed["phone_number"] == "[REDACTED]"
    assert scrubbed["nested"][0]["telegram_api_hash"] == "[REDACTED]"
    assert scrubbed["nested"][0]["safe"] == "hello"


def test_mask_text_redacts_credentials_and_contact_pii() -> None:
    text = (
        "Bearer abcdefghijklmnop "
        "api_key=abcdefgh123456 "
        "Authorization: Basic dXNlcjpwYXNz "
        "bot=123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef "
        "mail person@example.test phone +1 (202) 555-0142"
    )

    masked = mask_text(text)

    for secret in (
        "abcdefghijklmnop",
        "abcdefgh123456",
        "dXNlcjpwYXNz",
        "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef",
        "person@example.test",
        "+1 (202) 555-0142",
    ):
        assert secret not in masked
    assert masked.count("[REDACTED]") >= 6


def test_mask_text_redacts_url_credentials_jwt_and_private_key() -> None:
    text = (
        "proxy=https://operator:supersecret@proxy.example.test:8080 "
        "jwt=eyJabcdefghijk.abcdefghijk.abcdefghijk "
        "-----BEGIN PRIVATE KEY-----\nprivate-material\n-----END PRIVATE KEY-----"
    )

    masked = mask_text(text)

    assert "operator:supersecret" not in masked
    assert "eyJabcdefghijk" not in masked
    assert "private-material" not in masked


def test_scrub_payload_preserves_safe_types_and_masks_tuple_values() -> None:
    payload = {"count": 3, "enabled": True, "items": ("contact person@example.test", None)}
    scrubbed = scrub_payload(payload)

    assert scrubbed["count"] == 3
    assert scrubbed["enabled"] is True
    assert scrubbed["items"][0] == "contact [REDACTED]"
    assert scrubbed["items"][1] is None


def test_extract_sensitive_keys_normalizes_names_recursively() -> None:
    payload = {
        "API-Key": "x",
        "safe": {"phoneNumber": "x", "nested": [{"access_token": "x"}]},
    }

    assert extract_sensitive_keys(payload) == ["API-Key", "phoneNumber", "access_token"]


def test_scrub_json_is_valid_json_and_contains_no_raw_contact_data() -> None:
    result = scrub_json({"email": "person@example.test", "note": "call +1 202 555 0142"})
    parsed = json.loads(result)

    assert parsed["email"] == "[REDACTED]"
    assert "[REDACTED]" in parsed["note"]
    assert "person@example.test" not in result



def test_mask_text_redacts_labeled_identity_without_hiding_salary_ranges() -> None:
    text = (
        "Name: Synthetic Candidate; Address: 10 Example Street, Example City, LT; "
        "Date of birth: 01.02.1990; Salary range 100 000 - 200 000 RUB"
    )

    masked = mask_text(text)

    assert "Synthetic Candidate" not in masked
    assert "10 Example Street" not in masked
    assert "Example City" not in masked
    assert "01.02.1990" not in masked
    assert "100 000 - 200 000 RUB" in masked



def test_scrub_payload_masks_bytes_and_non_json_objects() -> None:
    class SyntheticPayload:
        def __str__(self) -> str:
            return "Authorization: Bearer synthetic-credential"

    scrubbed = scrub_payload({
        "bytes": b"contact person@example.test",
        "object": SyntheticPayload(),
    })

    assert "person@example.test" not in scrubbed["bytes"]
    assert "synthetic-credential" not in scrubbed["object"]
    assert scrubbed["object"].startswith("[REDACTED]")



def test_mask_text_redacts_local_phone_and_labeled_ip_without_masking_salary() -> None:
    text = (
        "phone 202-555-0142; IP address: 203.0.113.10; "
        "Salary range: 100 000 - 200 000 RUB"
    )

    masked = mask_text(text)

    assert "202-555-0142" not in masked
    assert "203.0.113.10" not in masked
    assert "100 000 - 200 000 RUB" in masked



def test_mask_text_redacts_signed_url_and_session_credentials() -> None:
    text = (
        "X-Amz-Signature=synthetic-signature; "
        "session=synthetic-session-value; cookie=synthetic-cookie-value"
    )

    masked = mask_text(text)

    assert "synthetic-signature" not in masked
    assert "synthetic-session-value" not in masked
    assert "synthetic-cookie-value" not in masked
