"""HTTP entry point: POST /chat talks to the scout agent; GET / serves a small chat page."""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import uvicorn
from dotenv import load_dotenv
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from agent import ask, create_agent

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
for noisy in ("httpx", "httpx2", "mcp"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

CHAT_PAGE = Path(__file__).resolve().parent / "static" / "index.html"

API_DESCRIPTION = """Ask questions about software projects. The agent decides which tools to call on three MCP servers:

- **GitHub** (read-only): repositories, code, commits, releases and issues
- **Tavily**: web search and reading web pages
- **Filesystem**: the workspace, including `watchlist.md` and saved notes

Memory is kept per `session_id` while the service runs. Prefer a chat window? Open the [chat page](/)."""

OPENAPI_TAGS = [
    {"name": "Agent", "description": "Talk to the scout agent."},
    {"name": "MCP", "description": "What the agent discovered on its MCP servers."},
]

SWAGGER_UI_PARAMETERS = {
    "defaultModelsExpandDepth": -1,  # hide the schema list under the endpoints
    "tryItOutEnabled": True,
    "displayRequestDuration": True,
}


def chat_example(summary: str, query: str) -> dict:
    return {"summary": summary, "value": {"query": query, "session_id": "demo-session"}}


CHAT_EXAMPLES = {
    "watchlist": chat_example("Read the workspace watchlist", "What's on my watchlist?"),
    "code": chat_example("Answer from a repository's code",
                         "In pranay-obla/plainml, how does the training code pick the best model?"),
    "web": chat_example("Search the web", "What are people saying about LangGraph this month?"),
    "chain": chat_example("Chain tools: GitHub, then save a file",
                          "Find the most-starred LangGraph repository and save its name to notes/top.md."),
    "memory": chat_example("Follow-up that needs memory", "What did I ask you last?"),
    "no_tool": chat_example("General knowledge, no tools", "What is the Model Context Protocol, in two sentences?"),
}


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, description="The user's message.")
    session_id: str = Field(min_length=1, description="Any string; requests with the same session_id share memory.")


class ChatResponse(BaseModel):
    response: str = Field(description="The agent's final answer, in Markdown.")


# Adapted from https://fastapi.tiangolo.com/advanced/events/ — build the agent once at startup via lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.agent, app.state.tools = await create_agent()
    yield


app = FastAPI(
    title="Open-Source Scout",
    summary="A LangGraph agent with GitHub, Tavily and filesystem MCP servers",
    description=API_DESCRIPTION,
    version="1.0.0",
    openapi_tags=OPENAPI_TAGS,
    swagger_ui_parameters=SWAGGER_UI_PARAMETERS,
    lifespan=lifespan,
)


@app.get("/", include_in_schema=False)
async def chat_page() -> FileResponse:
    return FileResponse(CHAT_PAGE)


@app.get(
    "/tools",
    tags=["MCP"],
    summary="List the tools discovered on each MCP server",
    description="The result of `tools/list` on every server at startup, filtered to the tools allowed in "
    "`mcp_config.json`. A server that was unreachable at startup is missing from the list.",
)
async def tools(request: Request) -> dict[str, list[str]]:
    return request.app.state.tools


@app.post(
    "/chat",
    tags=["Agent"],
    summary="Ask the agent a question",
    description="Runs the agent loop: the model reasons, calls MCP tools as needed (possibly several in a row) and "
    "answers. Requests with the same `session_id` continue the same conversation. Questions that need tools "
    "usually take 5–30 seconds.",
    response_description="The agent's final answer",
)
async def chat(body: Annotated[ChatRequest, Body(openapi_examples=CHAT_EXAMPLES)], request: Request) -> ChatResponse:
    try:
        answer = await ask(request.app.state.agent, body.query, body.session_id)
    except GraphRecursionError:
        logger.warning("Session %s hit the step limit", body.session_id)
        answer = "That took more steps than I'm allowed. Try a narrower question."
    except Exception:
        logger.exception("Chat request failed for session %s", body.session_id)
        answer = "Sorry, something went wrong while answering. Please try again."
    return ChatResponse(response=answer)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
