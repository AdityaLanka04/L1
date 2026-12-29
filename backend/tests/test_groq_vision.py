from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@pytest.mark.parametrize("budget,expected", [(400, 5903), (6000, 10000)])
def test_qwen_reserves_for_photo_inputs_and_output(monkeypatch, budget, expected):
    from services.ai_utils import UnifiedAIClient
    from services.api_key_pool import ApiKeyPoolExhausted

    def reserve(value):
        assert value == expected
        raise ApiKeyPoolExhausted("Not enough room for a full batch", provider="groq")

    pool = SimpleNamespace(enabled=True, entries=[SimpleNamespace(daily_limit=10000)], reserve=reserve)
    client = UnifiedAIClient(groq_key_pool=pool)
    with pytest.raises(ApiKeyPoolExhausted):
        client.generate_with_images("Read photos.", [{"data": b"image", "mime_type": "image/jpeg"}] * 3,
                                    max_tokens=budget)


def test_groq_vision_uses_multimodal_model_and_data_url(monkeypatch):
    from services.ai_utils import UnifiedAIClient

    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="A person is sitting indoors.")
                    )
                ],
                usage=None,
            )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    client = UnifiedAIClient(
        groq_client=fake_client,
    )
    monkeypatch.setattr(client, "_log_usage", lambda *args, **kwargs: None)

    answer = client.generate_with_images(
        "Describe the image.",
        [{"data": b"image-bytes", "mime_type": "image/jpeg"}],
        max_tokens=300,
        temperature=0.2,
    )

    assert answer == "A person is sitting indoors."
    assert captured["model"] == "qwen/qwen3.8-27b"
    content = captured["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "Describe the image."}
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("operation", ["vision", "questions", "chat"])
def test_groq_preserves_pool_reset_instead_of_defaulting_to_midnight(operation):
    from services.ai_utils import UnifiedAIClient
    from services.api_key_pool import ApiKeyPoolExhausted

    error = ApiKeyPoolExhausted(
        "All groq API keys are over daily quota", provider="groq", reset_after_seconds=47
    )

    def reserve(_):
        raise error

    pool = SimpleNamespace(enabled=True, entries=[object()], reserve=reserve)
    client = UnifiedAIClient(groq_key_pool=pool)
    with pytest.raises(ApiKeyPoolExhausted) as caught:
        if operation == "vision":
            client.generate_with_images("read", [{"data": b"scan", "mime_type": "image/png"}])
        elif operation == "questions":
            client.generate_json("extract")
        else:
            client.generate("summarize")
    assert caught.value is error
    assert caught.value.reset_after_seconds == 47


def test_groq_throttle_respects_retry_after_without_inventing_daily_reset():
    from services.ai_utils import UnifiedAIClient
    from services.api_key_pool import ApiKeyPoolExhausted

    def create(**kwargs):
        exc = RuntimeError("busy")
        exc.status_code = 429
        exc.response = SimpleNamespace(headers={"retry-after": "11.4"})
        raise exc

    groq = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    client = UnifiedAIClient(groq_client=groq)
    with pytest.raises(ApiKeyPoolExhausted) as caught:
        client.generate_with_images("read", [{"data": b"scan", "mime_type": "image/png"}])
    assert caught.value.reset_after_seconds == 12
    assert caught.value.provider == "groq"
