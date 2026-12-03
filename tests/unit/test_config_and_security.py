"""Unit tests for configuration, PII redaction, and structured logging."""

import json
import logging
from pathlib import Path

from app.config import Settings
from app.core.logging import JsonRedactingFormatter
from app.core.security import redact_pii


def test_redact_pii_masks_sensitive_tokens() -> None:
    raw = (
        "Customer SSN 123-45-6789 card 4111-2222-3333-4444 "
        "email alice@example.com phone +1-415-555-0199 otp 849201 key AIzaSyDummySecretValue1234567890"
    )
    masked = redact_pii(raw)
    assert "123-45-6789" not in masked
    assert "4111-2222-3333-4444" not in masked
    assert "alice@example.com" not in masked
    assert "415-555-0199" not in masked
    assert "849201" not in masked
    assert "AIzaSyDummySecretValue1234567890" not in masked
    assert "[REDACTED_SSN]" in masked
    assert "[REDACTED_CARD]" in masked
    assert "[REDACTED_EMAIL]" in masked
    assert "[REDACTED_KEY]" in masked


def test_json_redacting_formatter_emits_valid_json_without_pii() -> None:
    formatter = JsonRedactingFormatter()
    record = logging.LogRecord(
        name="voiceguard.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Ingested call with SSN 123-45-6789",
        args=(),
        exc_info=None,
    )
    record.call_id = "call_123"
    formatted = formatter.format(record)
    parsed = json.loads(formatted)
    assert parsed["level"] == "INFO"
    assert parsed["call_id"] == "call_123"
    assert "123-45-6789" not in parsed["message"]
    assert "[REDACTED_SSN]" in parsed["message"]


def test_dotenv_configuration_loads_gemini_key_as_secret_without_exposing_value(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    env_file = tmp_path / ".env"
    sentinel_secret = "AIzaSyTestFakeKeyDoNotLog1234567890"
    env_file.write_text(
        f"GEMINI_API_KEY={sentinel_secret}\nGEMINI_MODEL=gemini-2.5-flash\n",
        encoding="utf-8",
    )
    loaded = Settings(_env_file=env_file)
    assert loaded.gemini_api_key is not None
    assert loaded.gemini_api_key.get_secret_value() == sentinel_secret
    assert sentinel_secret not in repr(loaded)
    assert sentinel_secret not in str(loaded)
    assert sentinel_secret not in redact_pii(f"debug token {sentinel_secret}")
