import pytest

from aushadhi_relay.config import Settings


def test_defaults_are_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("OPENROUTER_API_KEY", "LLM_BUDGET_USD", "DEMO_MODE"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.demo_mode is True
    assert s.llm_budget_usd == 2.0
    assert s.openrouter_api_key is None


def test_api_key_is_never_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-super-secret")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert "super-secret" not in repr(s)
    assert "super-secret" not in str(s)
    assert s.openrouter_api_key is not None
    assert s.openrouter_api_key.get_secret_value() == "sk-or-super-secret"
