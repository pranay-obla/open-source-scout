"""Test helpers: a scripted stand-in for the LLM, plus small message builders."""

import asyncio

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


class ScriptedModel:
    """Stands in for ChatOpenAI: returns (or raises) scripted replies in order and records each prompt.

    A reply may be a message, an exception to raise, or a function of the prompt.
    """

    def __init__(self, *replies, model_name: str = "scripted-model"):
        self.replies = list(replies)
        self.prompts = []
        self.model_name = model_name

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, prompt):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply(prompt) if callable(reply) else reply


def tool_call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    """A model reply that asks for one tool call."""
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def tool_results(messages: list) -> list[ToolMessage]:
    return [message for message in messages if isinstance(message, ToolMessage)]


def run_turn(graph, text: str, session_id: str = "test-session") -> list:
    """Send one user message through a compiled agent graph and return the session's messages."""
    config = {"configurable": {"thread_id": session_id}, "recursion_limit": 30}
    return asyncio.run(graph.ainvoke({"messages": [HumanMessage(text)]}, config))["messages"]
