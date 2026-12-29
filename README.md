# Open-Source Scout

An AI agent that researches software projects. It reads code on GitHub, searches the web and keeps notes in a local workspace.

Ask it a question and it works out which tools it needs, if any. "What is recursion?" gets a direct answer. "Compare the stars of these two repos and save the result" takes several GitHub lookups and a file write, which the agent plans and runs itself. It remembers the conversation, so follow-up questions work.

The tools come from three [Model Context Protocol](https://modelcontextprotocol.io) (MCP) servers, the reasoning loop is a [LangGraph](https://github.com/langchain-ai/langgraph) graph, and the whole thing runs as a small FastAPI service with a chat page. You can run it on your machine, in Docker or on Google Cloud Run with your own API keys.

## Contents

- [What you can ask](#what-you-can-ask)
- [Quick start](#quick-start)
- [Using the API](#using-the-api)
- [How it works](#how-it-works)
- [MCP servers and tools](#mcp-servers-and-tools)
- [When things go wrong](#when-things-go-wrong)
- [Choosing a model](#choosing-a-model)
- [Configuration](#configuration)
- [Tests](#tests)
- [Docker](#docker)
- [Deploying to Cloud Run](#deploying-to-cloud-run)
- [Project structure](#project-structure)
- [Security and limitations](#security-and-limitations)
- [Credits](#credits)
- [License](#license)

## What you can ask

| Question | What the agent does |
|---|---|
| `What is the Model Context Protocol, in two sentences?` | Answers from the model's own knowledge |
| `What's on my watchlist?` | Reads `workspace/watchlist.md` |
| `In pranay-obla/plainml, how does the training code pick the best model?` | Finds and reads the source on GitHub, then explains it |
| `What are people saying about LangGraph this month?` | Searches the web and can open pages for detail |
| `Compare the stars of langchain-ai/langgraph and crewAIInc/crewAI and save it to notes/compare.md` | Looks up both repositories, then writes the file |
| `Check the latest release of every repo on my watchlist` | Reads the watchlist, then queries GitHub for each entry |
| `What did I ask you last?` | Answers from the session's memory |

The watchlist is a plain Markdown file. Edit it to track your own repositories, or ask the agent to add one.

## Quick start

You need Python 3.13 and Node.js 20 or newer. Node runs the filesystem MCP server.

### 1. Get your API keys

| Variable | Where to get it | Notes |
|---|---|---|
| `OPENAI_API_KEY` | [platform.openai.com](https://platform.openai.com), under API keys | Paid per use. Leave auto-recharge off to cap what you can spend |
| `TAVILY_API_KEY` | [tavily.com](https://tavily.com) | The free tier is enough to try it out |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | GitHub, under Settings > Developer settings > Fine-grained tokens | Choose read-only access to public repositories and add no other permissions |

### 2. Install

```bash
git clone https://github.com/pranay-obla/open-source-scout.git
cd open-source-scout

python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

npm install -g @modelcontextprotocol/server-filesystem@2026.8.31
```

### 3. Add your keys

```bash
cp .env.example .env
```

Open `.env` and fill in the three keys. Git ignores this file.

### 4. Check the MCP connections

```bash
python mcp_client.py
```

The last lines list the tools found on each server:

```
filesystem: read_text_file, write_file, create_directory, list_directory, search_files, list_allowed_directories
tavily: tavily_search, tavily_extract
github: get_file_contents, get_latest_release, issue_read, list_commits, search_code, search_issues, search_repositories
```

If a server is missing, look for an `ERROR` line above. It gives the reason, usually a wrong or missing key.

### 5. Run it

```bash
python main.py
```

Open http://localhost:8080 for the chat page. If you prefer the terminal, `python agent.py` starts a chat there and logs each tool call as it happens.

## Using the API

| Endpoint | Purpose |
|---|---|
| `POST /chat` | Ask a question |
| `GET /tools` | List the tools found on each MCP server at startup |
| `GET /docs` | Interactive API docs with ready-made example requests |
| `GET /` | Chat page |

```bash
curl -s -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "What is on my watchlist?", "session_id": "demo-1"}'
```

The reply is `{"response": "..."}`, with the answer in Markdown. `session_id` can be any string. Requests that share one continue the same conversation, and different sessions never see each other's messages. A request with a missing or empty field gets a 422.

## How it works

```mermaid
flowchart TB
    user(["User<br/>browser / curl"])

    subgraph container["Web service (one container)"]
        api["FastAPI app (main.py)<br/>POST /chat · GET /tools · GET /"]
        subgraph lg["LangGraph StateGraph (agent.py)"]
            agentnode["agent node<br/>call_model, with model fallback"]
            toolsnode["tools node<br/>ToolNode + JSON Schema argument check"]
        end
        memory[("MemorySaver checkpointer<br/>thread_id = session_id")]
        client["MCP client wrapper (mcp_client.py)<br/>langchain-mcp-adapters MultiServerMCPClient"]
        fs["filesystem MCP server<br/>@modelcontextprotocol/server-filesystem<br/>stdio subprocess, root = workspace/"]
    end

    llm["OpenAI chat completions<br/>primary + fallback model"]
    tavily["Tavily search MCP server<br/>mcp.tavily.com (remote)"]
    github["GitHub MCP server<br/>api.githubcopilot.com (remote, read-only)"]

    user -->|"POST /chat {query, session_id}"| api
    api -->|"{response}"| user
    api -.->|"at startup: discover tools (tools/list)"| client
    api <-->|"run graph / final answer"| agentnode
    lg <-->|"restore and checkpoint state after every step"| memory
    agentnode <-->|"prompt + tool schemas / reply"| llm
    agentnode -->|"tool_calls"| toolsnode
    toolsnode -->|"ToolMessages (results or errors)"| agentnode
    toolsnode <-->|"call tool / result"| client
    client <-->|"tools/call and result, JSON-RPC over stdio"| fs
    client <-->|"tools/call and result, JSON-RPC over HTTPS"| tavily
    client <-->|"tools/call and result, JSON-RPC over HTTPS"| github
```

At startup the service connects to each MCP server, asks what tools it has (`tools/list`) and gives the allowed ones to the model. Each question then runs through a two-node graph in [`agent.py`](agent.py):

```mermaid
flowchart TD
    query["User query<br/>POST /chat"] --> entry["Agent entry<br/>restore the session's messages from MemorySaver"]
    entry --> reason["LLM reasoning step (agent node)<br/>system prompt + history + tool schemas<br/>fallback model if a call stalls past 45 s"]
    reason --> decide{"Reply contains<br/>tool_calls?"}
    decide -->|"yes"| select["Tool selection<br/>the model picked tool name + arguments;<br/>tools node checks them against the JSON Schema"]
    select -->|"arguments invalid"| rejected["Error ToolMessage<br/>(never reaches the server)"]
    select -->|"arguments valid"| mcpcall["MCP tools/call request<br/>MultiServerMCPClient → filesystem / Tavily / GitHub"]
    mcpcall --> response["MCP server response<br/>result, tool error or transport failure → ToolMessage"]
    response -->|"loop back: reason again with the results"| reason
    rejected -->|"loop back: model corrects the call"| reason
    decide -->|"no"| synth["LLM synthesis step<br/>the reply without tool calls is the answer"]
    synth --> final["Final response<br/>{response}, with leaked citation markers stripped"]
```

The `agent` node sends the conversation and the tool schemas to the model. If the reply asks for tools, the `tools` node runs them through MCP and passes the results back, and the model decides what to do next. The loop ends when it replies without a tool call, or after 30 graph steps. The model makes every tool choice; no keyword rules are involved.

Tool arguments are checked before they leave the process. Models sometimes invent fields, so each call is validated against the tool's JSON Schema with extra properties disallowed. A bad call goes back to the model with the reason, and it can correct itself.

Memory uses LangGraph's `MemorySaver`, keyed by `session_id`, which saves the conversation after every step. It lives in RAM and clears when the process restarts.

Two models are configured. The primary gets 45 seconds per call, and if it stalls or returns a network, rate-limit or server error, that same call goes to the fallback model.

## MCP servers and tools

| Server | Connection | Tools the agent can use |
|---|---|---|
| [Filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem) | Local subprocess over stdio | `read_text_file`, `write_file`, `list_directory`, `create_directory`, `search_files`, `list_allowed_directories` |
| [Tavily](https://github.com/tavily-ai/tavily-mcp) | Hosted, over HTTPS | `tavily_search`, `tavily_extract` |
| [GitHub](https://github.com/github/github-mcp-server) | Hosted, over HTTPS, read-only | `search_repositories`, `search_code`, `get_file_contents`, `list_commits`, `get_latest_release`, `search_issues`, `issue_read` |

GitHub and Tavily cover different ground. GitHub has a project's actual code, commits, releases and issues, while the web has what people say about it.

These servers offered 47 tools when I set this up, and the agent gets 15 of them. Every tool schema is sent with every model call, so a shorter list keeps requests smaller. It also leaves out tools I don't want on a public endpoint, such as moving files or crawling whole sites on my Tavily credits. When a request needs something that isn't there, the agent usually finds another route (it builds a directory tree by listing folders) or says it can't.

To change the selection, edit the `tools` lists in [`mcp_config.json`](mcp_config.json). To add another MCP server, add an entry with its connection details and a `tools` list. Values such as `${TAVILY_API_KEY}` are filled in from the environment.

## When things go wrong

| Problem | What happens |
|---|---|
| An MCP server is unreachable, or its key is missing | It is skipped at startup with a one-line error, and the agent runs with the rest |
| A server dies in the middle of a call | The model is told the tool failed and carries on |
| A tool returns an error, such as a missing file or a GitHub 404 | The model sees the error and explains it or tries another way |
| A server sends a malformed reply | The validation error is caught and passed to the model |
| The primary model stalls or errors | The call goes to the fallback model |
| The model writes a tool call as plain text | It is asked again, up to three attempts in all, and then the agent says it couldn't complete the lookup |
| Anything else fails | `/chat` returns a short apology and the traceback goes to the log |

The plain-text case comes from a real failure. An earlier model wrote out a tool call as text, never ran it, and then made up a release number for a repository that has no releases.

## Choosing a model

I started on NVIDIA's free NIM endpoint. Nemotron 3 Ultra returned HTTP 500 on about a third of my tool-calling requests, and Nemotron 3.5 Lightning had slow periods where a one-word reply took 53 to 92 seconds. I moved to OpenAI and ran two models through the same 13 questions, covering tool choice, multi-step tasks, code questions and memory:

| Model | Correct | Median time | Slowest | Cost for all 13 |
|---|---|---|---|---|
| `gpt-6-luna` | 13 of 13 | 6.6 s | 29 s | $0.015 |
| `gpt-6.1-sol` | 13 of 13 | 15.2 s | 52 s | $0.19 |

Luna is the default and Sol is the fallback. This was one run of a small test in October 2026, with costs worked out from token counts, so treat the numbers as a rough guide.

## Configuration

All settings are environment variables, read from `.env` when you run locally.

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | Yes | Key for the model provider |
| `MODEL_NAME` | Yes | Primary model |
| `FALLBACK_MODEL_NAME` | No | Used when the primary stalls or fails. `deploy.sh` expects it to be set |
| `OPENAI_BASE_URL` | No | Any OpenAI-compatible endpoint. Leave unset for OpenAI |
| `TAVILY_API_KEY` | For web search | Without it, the Tavily server is skipped |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | For GitHub | Without it, the GitHub server is skipped |
| `WORKSPACE_DIR` | No | Folder the filesystem server can access. Defaults to `./workspace` |
| `MCP_SERVERS_CONFIG` | No | Path to the MCP config. Defaults to `./mcp_config.json` |
| `PORT` | No | Web server port. Defaults to `8080` |
| `GCP_PROJECT_ID` | For deployment | Your Google Cloud project |
| `CLOUD_RUN_SERVICE`, `ARTIFACT_REPOSITORY` | No | Names used by `deploy.sh`. Both default to `open-source-scout` |

## Tests

```bash
python -m pytest -v
```

There are 25 tests. They need no API keys and cost nothing, because a scripted stand-in replaces the model. The failure tests run against real MCP server processes, including [`tests/broken_mcp_server.py`](tests/broken_mcp_server.py), which completes the handshake and then sends malformed replies or exits in the middle of a call. The rest cover argument checking, the model fallback, per-session memory and the HTTP API.

## Docker

```bash
docker build -t open-source-scout .
docker run --rm --env-file .env -p 8080:8080 open-source-scout
```

The image has Node and the filesystem server built in and runs as a non-root user. `.dockerignore` keeps `.env` out of it. In my test the container used about 117 MiB of memory at its peak.

## Deploying to Cloud Run

You need the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and a Google Cloud project with billing enabled. Run this setup once:

```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
gcloud artifacts repositories create open-source-scout --repository-format=docker --location=us-west1
```

Set `GCP_PROJECT_ID` in `.env`, then deploy:

```bash
./deploy.sh
```

```mermaid
flowchart TB
    subgraph local["Your machine"]
        envfile[".env (never committed)<br/>your own API keys + GCP_PROJECT_ID"]
        dev["python main.py / python agent.py<br/>load_dotenv() reads .env"]
        docker["docker build + docker run --env-file .env"]
        deploy["./deploy.sh<br/>loads .env into the shell"]
    end

    build["Cloud Build<br/>builds the Docker image"]
    registry["Artifact Registry<br/>REGION-docker.pkg.dev/YOUR_PROJECT/REPO/IMAGE"]
    service["Cloud Run service<br/>512 MiB · min 0 / max 1 instance"]
    url(["Your service URL"])
    apis["OpenAI · Tavily · GitHub"]

    envfile --> dev
    envfile --> docker
    envfile --> deploy
    deploy -->|"gcloud builds submit (.env excluded)"| build
    build -->|"push image"| registry
    registry -->|"pull image"| service
    deploy -->|"gcloud run deploy --set-env-vars (keys)"| service
    service --> url
    dev -.->|"HTTPS"| apis
    docker -.->|"HTTPS"| apis
    service -.->|"HTTPS"| apis
```

The script prints your service URL when it finishes. The service scales to zero when idle, so the first request after a quiet spell took about 15 seconds in my deployment. It is limited to one instance because conversations are held in memory.

The deployed service is public by default, and every question is billed to your OpenAI account. To require Google authentication, replace `--allow-unauthenticated` with `--no-allow-unauthenticated` in `deploy.sh`.

To take it down:

```bash
gcloud run services delete open-source-scout --region us-west1
```

## Project structure

```
main.py               FastAPI app and HTTP endpoints
agent.py              LangGraph agent: prompt, graph, argument checks, fallback, memory
mcp_client.py         Connects to the MCP servers and loads the allowed tools
mcp_config.json       MCP server connections and tool selection
static/index.html     Chat page
workspace/            The agent's files: watchlist.md and notes/
tests/                Test suite, including a deliberately broken MCP server
Dockerfile            Multi-stage, non-root image
deploy.sh             Cloud Build and Cloud Run deployment
.env.example          Template for .env
```

## Security and limitations

- API keys stay in `.env` or in Cloud Run environment variables. Neither the repository nor the image contains them.
- The filesystem server refuses paths outside `workspace/`. Anyone who can reach the service can read and write files inside it, so don't keep private files there.
- GitHub access is read-only. Use a token limited to public repositories.
- There is no login or rate limiting. Add both before sharing a deployment widely.
- Conversations are lost on restart, and so are files the agent writes on Cloud Run.
- The agent has no pull request or branch tools. For those it tries the public GitHub page through Tavily.
- Questions that need tools usually take 5 to 30 seconds.

## Credits

The MCP servers are separate open-source projects: [filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem), [tavily-mcp](https://github.com/tavily-ai/tavily-mcp) and [github-mcp-server](https://github.com/github/github-mcp-server). The agent is built with [LangGraph](https://github.com/langchain-ai/langgraph), [langchain-mcp-adapters](https://github.com/langchain-ai/langchain-mcp-adapters), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and [FastAPI](https://fastapi.tiangolo.com/). The chat page uses [marked](https://github.com/markedjs/marked) and [DOMPurify](https://github.com/cure53/DOMPurify).

Code adapted from documentation carries an `# Adapted from` comment with a link to the source.

## License

[MIT](LICENSE)
