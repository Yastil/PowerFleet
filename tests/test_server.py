"""The HTTP surface the page uses, against the mock (MOCKED: no OpenAI call is made)."""
import pytest
from fastapi.testclient import TestClient

from aura import config

KEY = "sk-test-valid-key-0000"


@pytest.fixture()
def client(openai_mock):
    from aura.server import app

    return TestClient(app)


def test_page_has_the_required_controls(client):
    page = client.get("/").text
    assert 'id="api-key" type="password"' in page and "OpenAI API key" in page
    assert ">Sample Questions<" in page and '"Thinking..."' in page
    assert "prefers-reduced-motion" in page
    assert "localStorage" not in page and "sessionStorage" not in page and "document.cookie" not in page


def test_questions_endpoint_lists_seed_then_additional(client):
    questions = client.get("/api/questions").json()
    assert len(questions) == 20 and [q["id"] for q in questions[:10]] == [f"Q{n}" for n in range(1, 11)]
    assert questions[0]["question"] == "Why is device model PX-200 not reporting trips?"
    assert questions[10]["id"] == "E1"


def test_ask_uses_the_key_from_the_header(client):
    response = client.post("/api/ask", json={"question": "Which 5 assets had the highest idle time on 2026-03-11?"},
                           headers={"X-OpenAI-Api-Key": KEY})
    body = response.json()
    assert response.status_code == 200 and body["kind"] == "answer" and "A110" in body["text"]
    assert KEY not in response.text


def test_missing_and_invalid_keys_give_actionable_errors(client):
    question = {"question": "What does error code E104 mean?"}
    missing = client.post("/api/ask", json=question)
    assert missing.status_code == 401 and missing.json()["error"]["code"] == "missing_api_key"
    invalid = client.post("/api/ask", json=question, headers={"X-OpenAI-Api-Key": "sk-nope-nope-nope"})
    assert invalid.status_code == 401 and invalid.json()["error"]["code"] == "invalid_api_key"
    assert "sk-nope" not in invalid.text and invalid.json()["question"] == question["question"]


def test_clarification_round_trip_over_http(client):
    headers = {"X-OpenAI-Api-Key": KEY}
    first = client.post("/api/ask", json={"question": "Show me the problem assets."}, headers=headers).json()
    assert first["kind"] == "clarification"
    second = client.post("/api/ask", json={"conversation_id": first["conversation_id"],
                                           "reply": "North region assets with zero trips on 2026-03-11"}, headers=headers).json()
    assert second["kind"] == "answer" and second["question"] == "Show me the problem assets."


def test_validation_errors_do_not_echo_the_request(client):
    response = client.post("/api/ask", json={"question": "x" * 3000}, headers={"X-OpenAI-Api-Key": KEY})
    assert response.status_code == 422 and "xxxx" not in response.text and KEY not in response.text


def test_server_binds_to_localhost_only():
    """127.0.0.1 unless a container asks otherwise (the Dockerfile publishes the port to 127.0.0.1 only)."""
    source = (config.ROOT / "aura" / "__main__.py").read_text(encoding="utf-8")
    assert 'os.environ.get("AURA_HOST", "127.0.0.1")' in source
    assert '"127.0.0.1:8000:8000"' in (config.ROOT / "docker-compose.yml").read_text(encoding="utf-8")
