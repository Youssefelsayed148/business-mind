"""OPENAI_BASE_URL points the AI client at an OpenAI-compatible endpoint
(e.g. OpenRouter); unset keeps the OpenAI default. No network call is made."""
import uuid
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services import ai_service


class _Capture:
    kwargs = None

    def __init__(self, **kwargs):
        type(self).kwargs = kwargs
        reply = SimpleNamespace(message=SimpleNamespace(content="hi"))
        self.chat = SimpleNamespace(completions=SimpleNamespace(
            create=lambda **_: SimpleNamespace(choices=[reply])))


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(settings, "AI_ENABLED_GLOBAL", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "k")
    monkeypatch.setattr(ai_service, "OpenAI", _Capture)
    monkeypatch.setattr(ai_service, "build_cold_dm_system_prompt", lambda *a, **k: "sys")
    monkeypatch.setattr(ai_service, "build_conversation_history", lambda *a, **k: [])
    _Capture.kwargs = None

    def go():
        name = next(n for n in dir(ai_service) if n.startswith("generate") and callable(getattr(ai_service, n)))
        return getattr(ai_service, name)(None, None, None, uuid.uuid4())

    return go


def test_default_has_no_base_url(run, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_BASE_URL", "")
    assert run().success is True
    assert "base_url" not in _Capture.kwargs


def test_base_url_is_passed(run, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    assert run().success is True
    assert _Capture.kwargs["base_url"] == "https://openrouter.ai/api/v1"
