"""Provider contract, uncertainty policy, failure handling, CLI, and route tests."""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import httpx
import pytest
from pydantic import ValidationError

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from services.support_ticket_classifier import (
    ClassificationError, SupportTicket, classify_ticket,
)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-typesafe-key")
    monkeypatch.setenv("TYPESAFE_MODEL", "jev-test")


@pytest.fixture
def provider_response():
    return {
        "model": "jev-test",
        "answers": {
            "department": {
                "type": "choice", "choice": "technical", "confidence": 0.9,
                "probabilities": {"billing": 0.02, "technical": 0.94, "sales": 0.02, "general": 0.02},
            },
            "is_urgent": {"type": "noul", "noul": 0.95},
            "frustration": {
                "type": "score", "score": 0.1, "confidence": 0.9,
                "probabilities": {"0": 0.9, "1": 0.1, "2": 0.0},
                "legend": {"0": "Calm", "1": "Frustrated", "2": "Very frustrated"},
            },
        },
        "usage": {"input_tokens": 400, "output_tokens": 50},
    }


def call_provider(handler, ticket=None):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await classify_ticket(
                ticket or SupportTicket(message="The service is down. Please help."), client=client,
            )
            assert not client.is_closed  # An injected client is owned by the caller.
            return result
    return asyncio.run(run())


def test_one_request_carries_three_questions_and_keeps_customer_text_in_state(configured, provider_response):
    calls = []
    ticket = SupportTicket(subject="  Service down  ", message="Thanks for looking. No one can log in.")

    def handle(request):
        calls.append(request)
        assert str(request.url) == "https://api.typesafe.ai/v1/systemone"
        assert request.headers["authorization"] == "Bearer test-typesafe-key"
        payload = json.loads(request.content)
        assert payload["model"] == "jev-test"
        assert payload["state"] == {"ticket": {"subject": "Service down", "message": ticket.message}}
        assert {k: v["type"] for k, v in payload["questions"].items()} == {
            "department": "choice", "is_urgent": "noul", "frustration": "score",
        }
        assert ticket.message not in json.dumps(payload["questions"])
        return httpx.Response(200, json=provider_response)

    result = call_provider(handle, ticket)
    assert len(calls) == 1
    assert result.department.label == "technical"
    assert result.urgency.label == "urgent"
    assert result.frustration.label == "calm"
    assert result.usage.input_tokens == 400
    assert result.needs_review is False


def test_angry_ticket_can_be_routine(configured, provider_response):
    provider_response["answers"]["is_urgent"]["noul"] = 0.1
    provider_response["answers"]["frustration"].update(
        score=1.9, confidence=0.9, probabilities={"0": 0.0, "1": 0.1, "2": 0.9},
    )
    result = call_provider(lambda _: httpx.Response(200, json=provider_response))
    assert result.urgency.label == "routine"
    assert result.frustration.label == "very_frustrated"


def test_ambiguous_results_preserve_evidence_and_request_review(configured, provider_response):
    provider_response["answers"]["department"].update(
        choice="general", confidence=0.2,
        probabilities={"billing": 0.25, "technical": 0.2, "sales": 0.2, "general": 0.35},
    )
    provider_response["answers"]["is_urgent"]["noul"] = 0.5
    provider_response["answers"]["frustration"].update(
        score=1, confidence=0.1, probabilities={"0": 0.5, "1": 0.0, "2": 0.5},
    )
    result = call_provider(lambda _: httpx.Response(200, json=provider_response))
    assert result.department.label == "general"
    assert result.department.probabilities["general"] == 0.35
    assert result.urgency.label == "uncertain"
    assert result.frustration.label == "uncertain"
    assert result.frustration.score == 1
    assert result.needs_review and len(result.review_reasons) == 4


@pytest.mark.parametrize("probability,label", [(0, "routine"), (0.2, "routine"), (0.21, "uncertain"),
                                                   (0.79, "uncertain"), (0.8, "urgent"), (1, "urgent")])
def test_urgency_boundaries(configured, provider_response, probability, label):
    provider_response["answers"]["is_urgent"]["noul"] = probability
    result = call_provider(lambda _: httpx.Response(200, json=provider_response))
    assert result.urgency.label == label


@pytest.mark.parametrize("payload", [
    {"message": "   \n "}, {"message": "x" * 12001}, {"message": 123},
    {"message": "Help", "subject": "x" * 201}, {"message": "Help", "model": "user-controlled"},
])
def test_invalid_ticket_is_rejected(payload):
    with pytest.raises(ValidationError):
        SupportTicket(**payload)


def test_missing_key_does_not_make_a_request(monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    def unexpected(_):
        pytest.fail("No request should be sent without credentials")
    with pytest.raises(ClassificationError, match="TYPESAFE_API_KEY") as error:
        call_provider(unexpected)
    assert error.value.status_code == 503


@pytest.mark.parametrize("status,expected", [(401, 503), (403, 503), (429, 503), (529, 503), (503, 503),
                                              (400, 502), (500, 502), (302, 502)])
def test_upstream_errors_are_sanitized_and_not_retried(configured, status, expected):
    calls = []
    def handle(request):
        calls.append(request)
        return httpx.Response(status, text="private ticket and test-typesafe-key", headers={"location": "https://example.com"})
    with pytest.raises(ClassificationError) as error:
        call_provider(handle)
    assert error.value.status_code == expected
    assert "private ticket" not in str(error.value)
    assert "test-typesafe-key" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize("exception,expected", [(httpx.ReadTimeout, 504), (httpx.ConnectError, 503)])
def test_transport_errors_are_actionable(configured, exception, expected):
    def fail(request):
        raise exception("sensitive transport details", request=request)
    with pytest.raises(ClassificationError) as error:
        call_provider(fail)
    assert error.value.status_code == expected
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize("path,value", [
    (("answers", "department", "choice"), "invented"),
    (("answers", "department", "choice"), "billing"),
    (("answers", "department", "probabilities"), {"technical": 1.0}),
    (("answers", "department", "confidence"), -0.1),
    (("answers", "is_urgent", "noul"), "0.9"),
    (("answers", "is_urgent", "noul"), True),
    (("answers", "is_urgent", "noul"), 1.01),
    (("answers", "frustration", "score"), 1.8),
    (("answers", "frustration", "probabilities"), {"0": 0.0, "1": 0.0, "2": 0.0}),
    (("answers", "frustration", "legend"), {}),
    (("answers", "is_urgent", "type"), "score"),
    (("answers",), {}),
    (("usage", "input_tokens"), -1),
])
def test_malformed_provider_answers_fail_closed(configured, provider_response, path, value):
    data = deepcopy(provider_response)
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ClassificationError, match="invalid classification"):
        call_provider(lambda _: httpx.Response(200, json=data))


@pytest.mark.parametrize("body", [b"not JSON", b'{"answers": {"is_urgent": {"noul": NaN}}}'])
def test_invalid_json_is_handled(configured, body):
    with pytest.raises(ClassificationError, match="invalid classification"):
        call_provider(lambda _: httpx.Response(200, content=body))


@pytest.fixture
def api(monkeypatch):
    # Exercise the real auth dependency, without loading local secrets or the full app's schedulers.
    monkeypatch.setenv("CERBYL_NO_ENV_FILES", "1")
    monkeypatch.setenv("SECRET_KEY", "support-classifier-test-secret")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import support
    app = FastAPI()
    app.include_router(support.router)
    with TestClient(app) as client:
        yield app, client, support


def test_endpoint_requires_authentication(api, monkeypatch):
    app, client, support = api
    async def unexpected(_):
        pytest.fail("Unauthenticated requests must not reach TypeSafe")
    monkeypatch.setattr(support, "classify_ticket", unexpected)
    for headers in ({}, {"Authorization": "Bearer invalid-token"}):
        response = client.post("/api/support/classify", json={"message": "Help"}, headers=headers)
        assert response.status_code in (401, 403)


def test_endpoint_validates_and_returns_classification(api, configured, provider_response, monkeypatch):
    app, client, support = api
    app.dependency_overrides[support.get_current_user] = lambda: object()
    calls = []
    result = call_provider(lambda _: httpx.Response(200, json=provider_response))
    async def classify(ticket):
        calls.append(ticket)
        return result
    monkeypatch.setattr(support, "classify_ticket", classify)
    assert client.post("/api/support/classify", json={"message": "  "}).status_code == 422
    assert calls == []
    response = client.post("/api/support/classify", json={"message": "Cannot log in"})
    assert response.status_code == 200
    assert response.json() == result.model_dump()
    assert len(calls) == 1
    assert "/api/support/classify" in app.openapi()["paths"]


def test_endpoint_surfaces_configuration_error(api, monkeypatch):
    app, client, support = api
    app.dependency_overrides[support.get_current_user] = lambda: object()
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    response = client.post("/api/support/classify", json={"message": "Help"})
    assert response.status_code == 503
    assert "TYPESAFE_API_KEY" in response.json()["detail"]


def test_endpoint_uses_ai_rate_limit_tier(api):
    from middleware.rate_limiter import _classify
    assert _classify("POST", "/api/support/classify") == "ai_light"


def test_cli_dry_run_and_missing_key():
    env = {**os.environ, "CERBYL_NO_ENV_FILES": "1", "TYPESAFE_API_KEY": ""}
    command = [sys.executable, str(BACKEND / "scripts/classify_support_ticket.py")]
    preview = subprocess.run(command + ["--dry-run"], input="Cannot log in", text=True,
                             capture_output=True, env=env, check=True)
    data = json.loads(preview.stdout)
    assert data["dry_run"] is True
    assert data["request"]["state"]["ticket"]["message"] == "Cannot log in"
    failure = subprocess.run(command + ["--text", "Cannot log in"], text=True, capture_output=True, env=env)
    assert failure.returncode == 1
    assert "TYPESAFE_API_KEY" in failure.stderr
    assert failure.stdout == ""
    invalid = subprocess.run(command + ["--text", "   "], text=True, capture_output=True, env=env)
    assert invalid.returncode == 1 and "Invalid ticket" in invalid.stderr
