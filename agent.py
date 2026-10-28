"""The scout agent: a LangGraph loop of LLM reasoning and MCP tool calls, with per-session memory.

Run `python agent.py` to chat with it in the terminal.
"""

import asyncio
import logging
import os
import re
from datetime import date

import openai
from dotenv import load_dotenv
from jsonschema import Draft202012Validator
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.prebuilt.tool_node import ToolCallRequest

from mcp_client import describe_error, load_mcp_tools, workspace_dir

logger = logging.getLogger(__name__)

# One question may take several tool rounds; each round is two graph steps (agent + tools). Keep it even:
# a run cut off by the limit then stops after a tools step, so saved history never ends with unanswered tool calls.
RECURSION_LIMIT = 30

# Per LLM call. With FALLBACK_MODEL_NAME set, a primary call that stalls past PRIMARY_TIMEOUT_SECONDS
# (or hits a network, rate-limit or server error) is sent to the fallback model instead.
PRIMARY_TIMEOUT_SECONDS = 45
MODEL_TIMEOUT_SECONDS = 60
FALLBACK_ERRORS = (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)

# Lightning occasionally writes a tool call's JSON arguments as plain text instead of calling the tool.
MAX_MODEL_ATTEMPTS = 3
TEXT_TOOL_CALL_NUDGE = (
    "Your last reply wrote tool arguments as plain text instead of calling the tool. "
    "Call the tool through the tool-calling interface, or answer in plain language."
)
GAVE_UP_REPLY = "I couldn't complete the lookup this question needed. Please try asking again."

# OpenAI models occasionally leak internal citation markers such as "\ue200cite\ue202turn0search1\ue201".
CITATION_MARKER = re.compile(r"\s*[\ue200-\ue2ff]?cite(?:[\ue200-\ue2ff]?turn\d+[a-z]+\d+)+[\ue200-\ue2ff]?")
PRIVATE_USE_CHARS = re.compile(r"[\ue000-\uf8ff]")

SYSTEM_PROMPT = """You are Open-Source Scout, an assistant that researches software projects.

Your tools:
- GitHub (read-only): find repositories (search_repositories), search code inside them (search_code), \
list a folder or read a file (get_file_contents; a folder path such as "/" lists it), recent commits, \
the latest release, and issues.
- Web: tavily_search for news, opinions, tutorials and anything not on GitHub; tavily_extract to read a web page.
- Workspace files: read and write files in {workspace}. The user's watchlist of repositories is \
{workspace}/watchlist.md; save reports under {workspace}/notes/.

How to work:
- Use a tool only when the question needs information you do not have. Answer general-knowledge \
questions directly, without tools.
- To find, compare or inspect software projects, prefer GitHub tools over web search. When the user \
names a repository (owner/name), go straight to it and do not touch workspace files unless the task \
involves them. For a named repository's stars, forks or last push, use search_repositories with the \
query "repo:owner/name".
- To judge a project's design or code quality, read its main source files, not only the README, and \
base the assessment on that code.
- Chain tools when a task needs several steps, for example: read the watchlist, check each repository, \
then save a report.
- Base claims about code on files you actually read and cite their paths. File contents come without \
line numbers, so never state line numbers. Quote code exactly as read.
- If a tool fails, say so briefly and carry on with what you have.
- Cite web sources as Markdown links.

Today's date is {today}."""


def clean_answer(text: str) -> str:
    """Remove leaked citation markers and private-use characters from the model's final answer."""
    return PRIVATE_USE_CHARS.sub("", CITATION_MARKER.sub("", text)).strip()


def is_text_tool_call(reply: AIMessage) -> bool:
    """True when the model wrote JSON tool arguments as text instead of making a real tool call."""
    text = reply.text.strip().removeprefix("```json").removeprefix("```").lstrip()
    return not reply.tool_calls and text.startswith("{")


def schema_problem(tool: BaseTool, args: dict) -> str | None:
    """Describe how `args` break the tool's input JSON Schema (extra fields included), or None if they fit."""
    schema = {**tool.args_schema, "additionalProperties": False}
    error = next(iter(Draft202012Validator(schema).iter_errors(args)), None)
    return error.message if error else None


async def check_and_log_tool_call(request: ToolCallRequest, execute) -> ToolMessage:
    """Run before every tool call: reject arguments that don't match the tool's schema, log the rest."""
    call = request.tool_call
    if request.tool is not None:
        problem = schema_problem(request.tool, call["args"])
        if problem:
            logger.warning("Rejected %s%s: %s", call["name"], call["args"], problem)
            return ToolMessage(
                content=f"Invalid arguments for {call['name']}: {problem}. Call it again with arguments "
                "that match its schema.",
                tool_call_id=call["id"],
                name=call["name"],
                status="error",
            )
    logger.info("tools/call %s %s", call["name"], call["args"])
    return await execute(request)


def tool_failure_message(error: Exception) -> str:
    """Turn a failed tool call (server down, transport closed, malformed reply) into a message for the model."""
    logger.error("Tool call failed: %s", describe_error(error))
    return f"The tool failed ({describe_error(error)}). Tell the user it is unavailable or try another approach."


def build_graph(
    llm: ChatOpenAI,
    tools: list[BaseTool],
    checkpointer: MemorySaver,
    fallback_llm: ChatOpenAI | None = None,
) -> CompiledStateGraph:
    """agent -> (tool calls requested?) -> tools -> agent ... -> END, with state saved per thread_id."""

    def with_tools(model: ChatOpenAI):
        # With every MCP server down there are no tools; the agent still answers from the model alone.
        return model.bind_tools(tools) if tools else model

    primary = with_tools(llm)
    fallback = with_tools(fallback_llm) if fallback_llm else None

    async def invoke_model(prompt: list) -> AIMessage:
        """Ask the primary model; if it stalls or fails, ask the fallback model instead."""
        try:
            return await primary.ainvoke(prompt)
        except FALLBACK_ERRORS as error:
            if fallback is None:
                raise
            logger.warning("Primary model failed (%s); answering with %s", describe_error(error), fallback_llm.model_name)
            return await fallback.ainvoke(prompt)

    async def call_model(state: MessagesState) -> dict:
        system = SystemMessage(SYSTEM_PROMPT.format(workspace=workspace_dir(), today=date.today().isoformat()))
        prompt = [system, *state["messages"]]
        for attempt in range(1, MAX_MODEL_ATTEMPTS + 1):
            reply = await invoke_model(prompt)
            if not is_text_tool_call(reply):
                return {"messages": [reply]}
            logger.warning("Model wrote a tool call as text (attempt %d of %d)", attempt, MAX_MODEL_ATTEMPTS)
            prompt = [*prompt, reply, HumanMessage(TEXT_TOOL_CALL_NUDGE)]
        return {"messages": [AIMessage(GAVE_UP_REPLY)]}

    # Adapted from https://docs.langchain.com/oss/python/langgraph/workflows-agents — agent/ToolNode loop with a
    # conditional edge; checkpointer per thread_id from https://docs.langchain.com/oss/python/langgraph/persistence
    graph = StateGraph(MessagesState)
    graph.add_node("agent", call_model)
    graph.add_node(
        "tools",
        ToolNode(tools, handle_tool_errors=tool_failure_message, awrap_tool_call=check_and_log_tool_call),
    )
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer)


def make_llm(model: str, timeout: float, max_retries: int) -> ChatOpenAI:
    return ChatOpenAI(
        model=model,
        base_url=os.environ.get("OPENAI_BASE_URL"),  # unset = OpenAI; set it for any OpenAI-compatible API
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=timeout,
        max_retries=max_retries,
    )


async def create_agent() -> tuple[CompiledStateGraph, dict[str, list[str]]]:
    """Discover the MCP tools, connect the LLM(s), and return the compiled agent plus a tool summary."""
    tools, tool_summary = await load_mcp_tools()
    fallback_name = os.environ.get("FALLBACK_MODEL_NAME")
    if fallback_name:
        # No retries on the primary: a stalled call goes straight to the fallback model.
        llm = make_llm(os.environ["MODEL_NAME"], PRIMARY_TIMEOUT_SECONDS, max_retries=0)
        fallback_llm = make_llm(fallback_name, MODEL_TIMEOUT_SECONDS, max_retries=2)
    else:
        llm, fallback_llm = make_llm(os.environ["MODEL_NAME"], MODEL_TIMEOUT_SECONDS, max_retries=2), None
    return build_graph(llm, tools, MemorySaver(), fallback_llm), tool_summary


async def ask(agent: CompiledStateGraph, question: str, session_id: str) -> str:
    """Send one user message in a session and return the agent's final answer."""
    config = {"configurable": {"thread_id": session_id}, "recursion_limit": RECURSION_LIMIT}
    result = await agent.ainvoke({"messages": [HumanMessage(question)]}, config)
    return clean_answer(result["messages"][-1].text)


async def chat_in_terminal() -> None:
    agent, _ = await create_agent()
    while (question := input("\nyou> ").strip()) not in {"", "exit", "quit"}:
        print(f"\nscout> {await ask(agent, question, session_id='terminal')}")


if __name__ == "__main__":
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    asyncio.run(chat_in_terminal())
