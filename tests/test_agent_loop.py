"""The agent loop's own safeguards: routing, argument validation, text tool calls and model fallback."""

import asyncio

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.errors import GraphRecursionError

from agent import GAVE_UP_REPLY, MAX_MODEL_ATTEMPTS, RECURSION_LIMIT, TEXT_TOOL_CALL_NUDGE, ask, build_graph
from helpers import ScriptedModel, run_turn, tool_call, tool_results

REPO_SCHEMA = {"type": "object", "properties": {"repo": {"type": "string"}}, "required": ["repo"]}


def recording_tool(calls: list) -> StructuredTool:
    """A tool with a JSON Schema input, like the MCP tools, that records the arguments it receives."""

    async def lookup_repo(**kwargs):
        calls.append(kwargs)
        return f"{kwargs['repo']} has 42 stars"

    return StructuredTool(name="lookup_repo", description="Look up a repository.",
                          args_schema=REPO_SCHEMA, coroutine=lookup_repo)


def test_reply_without_tool_calls_ends_the_turn():
    model = ScriptedModel(AIMessage("Paris."))

    messages = run_turn(build_graph(model, [recording_tool([])], MemorySaver()), "Capital of France?")

    assert tool_results(messages) == []
    assert messages[-1].text == "Paris."


def test_tool_results_loop_back_for_multi_step_reasoning():
    calls = []
    model = ScriptedModel(
        tool_call("lookup_repo", {"repo": "a/one"}, call_id="call_1"),
        tool_call("lookup_repo", {"repo": "b/two"}, call_id="call_2"),
        AIMessage("a/one and b/two both have 42 stars."),
    )

    messages = run_turn(build_graph(model, [recording_tool(calls)], MemorySaver()), "Compare a/one and b/two")

    assert calls == [{"repo": "a/one"}, {"repo": "b/two"}]
    assert len(model.prompts) == 3
    assert messages[-1].text == "a/one and b/two both have 42 stars."


@pytest.mark.parametrize("bad_args", [{"repo": "a/b", "state": "open"}, {"repo": 42}, {}])
def test_arguments_outside_the_schema_never_reach_the_tool(bad_args):
    calls = []
    model = ScriptedModel(tool_call("lookup_repo", bad_args), AIMessage("Let me fix that."))

    messages = run_turn(build_graph(model, [recording_tool(calls)], MemorySaver()), "Look up a/b")

    [result] = tool_results(messages)
    assert calls == []
    assert result.status == "error"
    assert "Invalid arguments for lookup_repo" in result.text


def test_tool_call_written_as_text_is_retried():
    model = ScriptedModel(AIMessage('```json\n{"repo": "a/b"}\n```'), AIMessage("a/b has 42 stars."))

    messages = run_turn(build_graph(model, [recording_tool([])], MemorySaver()), "Look up a/b")

    assert messages[-1].text == "a/b has 42 stars."
    retry_prompt = model.prompts[1]
    assert isinstance(retry_prompt[-1], HumanMessage) and retry_prompt[-1].content == TEXT_TOOL_CALL_NUDGE


def test_gives_up_honestly_after_repeated_text_tool_calls():
    model = ScriptedModel(*[AIMessage('{"repo": "a/b"}')] * MAX_MODEL_ATTEMPTS)

    messages = run_turn(build_graph(model, [recording_tool([])], MemorySaver()), "Look up a/b")

    assert messages[-1].text == GAVE_UP_REPLY


def test_step_limit_leaves_history_the_next_turn_can_use():
    model = ScriptedModel(*[tool_call("lookup_repo", {"repo": "a/b"}, call_id=f"call_{i}") for i in range(100)])
    graph = build_graph(model, [recording_tool([])], MemorySaver())
    config = {"configurable": {"thread_id": "looping"}, "recursion_limit": RECURSION_LIMIT}

    with pytest.raises(GraphRecursionError):
        asyncio.run(graph.ainvoke({"messages": [HumanMessage("Never stop")]}, config))

    last = graph.get_state(config).values["messages"][-1]
    assert not (isinstance(last, AIMessage) and last.tool_calls)


@pytest.mark.parametrize("leaked", ["\ue200cite\ue202turn0search1\ue201", " citeturn0search1turn1news2", "\ue203"])
def test_leaked_citation_markers_are_removed_from_answers(leaked):
    model = ScriptedModel(AIMessage(f"MCP is an open standard.{leaked}"))
    graph = build_graph(model, [], MemorySaver())

    answer = asyncio.run(ask(graph, "What is MCP?", session_id="citations"))

    assert answer == "MCP is an open standard."


def test_fallback_model_answers_when_primary_times_out():
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    primary = ScriptedModel(openai.APITimeoutError(request=request), model_name="primary")
    fallback = ScriptedModel(AIMessage("Answered by the fallback model."), model_name="fallback")

    messages = run_turn(build_graph(primary, [], MemorySaver(), fallback_llm=fallback), "Hello")

    assert messages[-1].text == "Answered by the fallback model."
