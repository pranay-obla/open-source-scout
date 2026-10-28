"""The HTTP contract: POST /chat {query, session_id} -> {response}, per-session memory, no crashes."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

import main
from agent import build_graph
from helpers import ScriptedModel


def count_user_turns(prompt) -> AIMessage:
    """Reply with how many user messages the model can see, which exposes what memory restored."""
    return AIMessage(f"user turns seen: {sum(isinstance(message, HumanMessage) for message in prompt)}")


@pytest.fixture
def make_client(monkeypatch):
    """Start the real FastAPI app with the agent's LLM replaced by a scripted model."""

    def make(*replies) -> TestClient:
        graph = build_graph(ScriptedModel(*replies), [], MemorySaver())

        async def fake_create_agent():
            return graph, {"fake_server": ["fake_tool"]}

        monkeypatch.setattr(main, "create_agent", fake_create_agent)
        return TestClient(main.app)

    return make


def chat(client: TestClient, query: str, session_id: str):
    return client.post("/chat", json={"query": query, "session_id": session_id})


def test_chat_follows_the_request_response_contract(make_client):
    with make_client(count_user_turns) as client:
        response = chat(client, "hi", "session-a")

    assert response.status_code == 200
    assert response.json() == {"response": "user turns seen: 1"}


def test_memory_persists_within_a_session_and_is_isolated_between_sessions(make_client):
    with make_client(*[count_user_turns] * 3) as client:
        chat(client, "first", "session-a")
        second = chat(client, "second", "session-a")
        other = chat(client, "hello", "session-b")

    assert second.json()["response"] == "user turns seen: 2"
    assert other.json()["response"] == "user turns seen: 1"


@pytest.mark.parametrize("body", [{"query": "hi"}, {"session_id": "a"}, {"query": "", "session_id": "a"}])
def test_invalid_requests_get_a_validation_error_not_a_crash(make_client, body):
    with make_client() as client:
        response = client.post("/chat", json=body)

    assert response.status_code == 422


def test_agent_failure_returns_a_friendly_answer(make_client):
    with make_client(RuntimeError("model exploded")) as client:
        response = chat(client, "hi", "session-a")

    assert response.status_code == 200
    assert response.json()["response"].startswith("Sorry, something went wrong")


def test_tools_endpoint_reports_what_discovery_found(make_client):
    with make_client() as client:
        assert client.get("/tools").json() == {"fake_server": ["fake_tool"]}


def test_chat_page_is_served_at_the_root(make_client):
    with make_client() as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "Open-Source Scout" in response.text
