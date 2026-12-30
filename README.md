# Open-Source Scout

An AI agent that researches software projects. It reads code on GitHub, searches the web and keeps notes in a local workspace.

Ask it a question and it works out which tools it needs, if any. "What is recursion?" gets a direct answer. "Compare the stars of these two repos and save the result" takes several GitHub lookups and a file write, which the agent plans and runs itself. It remembers the conversation, so follow-up questions work.

The tools come from three [Model Context Protocol](https://modelcontextprotocol.io) (MCP) servers, the reasoning loop is a [LangGraph](https://github.com/langchain-ai/langgraph) graph, and it all runs as a small FastAPI service with a chat page. You can run it on your machine, in Docker or on Google Cloud Run with your own API keys.

## Contents

- [Why I built it](#why-i-built-it)
- [What you can ask](#what-you-can-ask)
- [A worked example](#a-worked-example)
- [Quick start](#quick-start)
- [Ways to use it](#ways-to-use-it)
- [How it works](#how-it-works)
- [MCP servers and tools](#mcp-servers-and-tools)
- [When things go wrong](#when-things-go-wrong)
- [Choosing a model](#choosing-a-model)
- [Configuration](#configuration)
- [Making it your own](#making-it-your-own)
- [Tests](#tests)
- [Docker](#docker)
- [Deploying to Cloud Run](#deploying-to-cloud-run)
- [What it costs to run](#what-it-costs-to-run)
- [Troubleshooting](#troubleshooting)
- [Project structure](#project-structure)
- [Security](#security)
- [Limitations](#limitations)
- [Credits](#credits)
- [License](#license)

## Why I built it

Working out whether an open-source project is worth using means jumping between places. The code, releases and issues are on GitHub, opinions are scattered across blogs and forums, and your own notes end up in a file somewhere. I wanted to ask one question and have something else do the jumping.

A plain chatbot can't do this well. It answers from training data, so it doesn't know this week's release, and it may invent one if you ask. An agent can look things up first. The model gets a list of tools, asks for the ones it wants, reads what comes back and decides whether it needs more before it answers.

I also wanted to use MCP properly. MCP is an open standard for connecting AI applications to tools and data. A server describes its tools in a common format, and any client can discover and call them. That means this project contains no GitHub or web search code of its own. It connects to servers other people maintain, and adding another is mostly a change to a JSON file.

## What you can ask

| Question | What the agent does |
|---|---|
| `What is the Model Context Protocol, in two sentences?` | Answers from the model's own knowledge |
| `What's on my watchlist?` | Reads `workspace/watchlist.md` |
| `In pranay-obla/plainml, how does the training code pick the best model?` | Finds and reads the source on GitHub, then explains it |
| `Are there open issues about memory leaks in langchain-ai/langgraph?` | Searches the project's issues and can open them for detail |
| `What are people saying about LangGraph this month?` | Searches the web and can open pages for detail |
| `Compare the stars of langchain-ai/langgraph and crewAIInc/crewAI and save it to notes/compare.md` | Looks up both repositories, then writes the file |
| `Add tavily-ai/tavily-python to my watchlist` | Reads the watchlist, then rewrites it with the new entry |
| `What did I ask you last?` | Answers from the session's memory |

The watchlist is a plain Markdown file with one repository per line. The one in this repo holds a few of my projects and the tools the agent is built on. Edit it to track your own.

## A worked example

I asked this while testing the Docker image:

> Read my watchlist, then check the latest release of each repo in the tools section, and save a short report to notes/releases.md.

The agent took these steps on its own, in about 24 seconds:

1. It called `read_text_file` on `watchlist.md` and found five repositories in the tools section.
2. It asked for all five releases in one go, with five `get_latest_release` calls.
3. Four came back. The fifth, `tavily-ai/tavily-mcp`, returned a 404 because that repository publishes no GitHub releases. The agent got the error as a message and kept going.
4. It called `create_directory` to make sure `notes/` existed.
5. It wrote the report with `write_file` and replied.

Every step shows up in the log, so you can see exactly what it did:

```
INFO agent: tools/call read_text_file {'path': '/app/workspace/watchlist.md', ...}
INFO agent: tools/call get_latest_release {'owner': 'langchain-ai', 'repo': 'langgraph'}
...
ERROR agent: Tool call failed: McpError: failed to get latest release: ... 404 Not Found
INFO agent: tools/call create_directory {'path': '/app/workspace/notes'}
INFO agent: tools/call write_file {'path': '/app/workspace/notes/releases.md', ...}
```

## Quick start

You need Python 3.13 and Node.js 20 or newer. Most of the project is Python. Node is there because the filesystem MCP server is a JavaScript program.

### 1. Get your API keys

| Variable | Where to get it | Notes |
|---|---|---|
| `OPENAI_API_KEY` | [platform.openai.com](https://platform.openai.com), under API keys | Paid per use, separate from a ChatGPT subscription. Leave auto-recharge off to cap what you can spend |
| `TAVILY_API_KEY` | [tavily.com](https://tavily.com) | The free tier is enough to try it out |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | GitHub, under Settings > Developer settings > Personal access tokens > Fine-grained tokens | Choose read-only access to public repositories and add no other permissions. GitHub shows the token once, so copy it straight away |

Only the OpenAI key is essential. Without the Tavily or GitHub key the agent still starts, minus that server's tools.

### 2. Install

```bash
git clone https://github.com/pranay-obla/open-source-scout.git
cd open-source-scout

python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

npm install -g @modelcontextprotocol/server-filesystem@2026.8.31
```

On Windows, activate the environment with `.venv\Scripts\activate`. I have only run the project on macOS and in Linux containers.

`requirements-dev.txt` adds pytest to the runtime packages. If you don't plan to run the tests, install `requirements.txt` instead. The main packages are pinned to exact versions so your copy matches the one I tested.

### 3. Add your keys

```bash
cp .env.example .env
```

Open `.env` and replace the three placeholder keys. Don't put quotes or spaces around the values. Git ignores this file, so your keys won't be committed.

### 4. Check the MCP connections

```bash
python mcp_client.py
```

This connects to each server, asks for its tools and prints the ones the agent will use:

```
filesystem: read_text_file, write_file, create_directory, list_directory, search_files, list_allowed_directories
tavily: tavily_search, tavily_extract
github: get_file_contents, get_latest_release, issue_read, list_commits, search_code, search_issues, search_repositories
```

The connection check doesn't use the OpenAI key, so it costs nothing. If a server is missing, look for an `ERROR` line above. [Troubleshooting](#troubleshooting) covers the usual causes.

### 5. Run it

```bash
python main.py
```

Wait for `Uvicorn running on http://0.0.0.0:8080`, then open http://localhost:8080. Press Ctrl+C in the terminal to stop it.

## Ways to use it

### Chat page

The page at `/` is a single HTML file with no build step. It shows tables, links and code in the agent's answers, counts the seconds while it works, and follows your system's light or dark theme. Enter sends a message and Shift+Enter starts a new line.

Each time you load the page it starts a new session with a random ID, shown under the text box. "New conversation" does the same without a reload.

### Terminal

```bash
python agent.py
```

This starts a chat in the terminal and prints each tool call as it happens, which makes it the easiest way to watch the agent work. Type `exit` or press Enter on an empty line to quit.

### HTTP API

| Endpoint | Purpose |
|---|---|
| `POST /chat` | Ask a question |
| `GET /tools` | List the tools found on each MCP server at startup |
| `GET /docs` | Interactive API docs with ready-made example requests |
| `GET /` | Chat page |

`POST /chat` takes two fields, both required and non-empty:

| Field | Meaning |
|---|---|
| `query` | The user's message |
| `session_id` | Any string. Requests that share one continue the same conversation |

```bash
curl -s -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "What is on my watchlist?", "session_id": "demo-1"}'
```

The reply has one field, with the answer in Markdown:

```json
{"response": "Your watchlist contains 8 repositories..."}
```

Send a second request with the same `session_id` to ask a follow-up:

```bash
curl -s -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "Which of those are my own projects?", "session_id": "demo-1"}'
```

Change the ID and the agent has no idea what "those" refers to, because sessions never see each other's messages.

A missing or empty field returns 422 with a description of the problem. If the agent itself fails, you still get a 200 with a short apology in `response`, and the details go to the server log.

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

There are three Python files, each with one job. [`main.py`](main.py) handles HTTP. [`agent.py`](agent.py) holds the reasoning loop. [`mcp_client.py`](mcp_client.py) deals with the MCP servers.

### Startup

When the service starts, it reads [`mcp_config.json`](mcp_config.json), fills in keys from the environment and connects to each server in turn. It asks every server what tools it has (the MCP `tools/list` request), keeps the ones named in the config and gives their descriptions to the model. This happens once, and every request after that reuses the same agent.

### Answering a question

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

The graph has two nodes. The `agent` node sends the model a system prompt, the conversation so far and the tool descriptions. If the reply asks for tools, the `tools` node runs them with MCP `tools/call` requests and adds the results to the conversation. Then the `agent` node runs again with the new information.

The loop ends when the model replies without asking for a tool, and that reply is the answer. There is a limit of 30 graph steps, or about 15 rounds of tool use, so a confused model can't loop forever.

The model makes every tool choice. The code has no keyword rules that map questions to tools. What steers it is the system prompt in `agent.py`, which says what each server is for and sets some ground rules:

- Answer general questions directly, without a tool.
- Use GitHub ahead of web search for facts about a project.
- Read the source files before judging code quality, not only the README.
- Never state line numbers, because GitHub returns files without them.

The last rule came from testing. I compared an early version's explanation of some code with the real file. The logic was right, but it had cited a line about 180 lines away from the real one.

### Checking tool arguments

Models sometimes invent parameters. One kept adding a `state` field to a search that has no such field. Another time the model called the filesystem's `list_directory` with a GitHub owner and repository name.

Each tool publishes a JSON Schema for its input, so the agent validates every call against it before sending anything, and it rejects fields the schema doesn't list. A bad call goes back to the model with the reason. In the `list_directory` case, the model read the error and switched to the right GitHub tool.

### Memory

Conversations are stored with LangGraph's `MemorySaver`, keyed by `session_id`. It saves the state after every step, including tool results, so the agent can refer to a file it read three questions ago.

It lives in RAM. That keeps the setup simple, and it means conversations are gone when the process restarts.

### Fallback model

You can configure two models. The primary gets 45 seconds per call and no retries. If it stalls, or returns a network, rate-limit or server error, the same call goes to the fallback, which gets 60 seconds and two retries. The switch happens per call, so one slow response in the middle of a task doesn't restart the task. Each switch is logged.

Without a fallback, the primary gets 60 seconds and two retries.

### Cleaning up the answer

OpenAI's models occasionally leak internal citation markers into their text, such as `citeturn0search1`. I noticed one at the end of a live answer. The agent now strips them before replying, and the prompt asks for normal Markdown links.

## MCP servers and tools

| Server | What it covers | Connection |
|---|---|---|
| [Filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem) | Files in `workspace/` | A subprocess on the same machine, talking over stdio |
| [Tavily](https://github.com/tavily-ai/tavily-mcp) | The web | Tavily's hosted server, over HTTPS |
| [GitHub](https://github.com/github/github-mcp-server) | Repositories, code, commits, releases and issues | GitHub's hosted server, over HTTPS, in read-only mode |

GitHub and Tavily cover different ground. GitHub has what a project contains, and the web has what people say about it.

These are the 15 tools the agent can use:

| Tool | Server | Used for |
|---|---|---|
| `read_text_file` | Filesystem | Reading the watchlist or a saved note |
| `write_file` | Filesystem | Saving a report, or rewriting a file with changes |
| `list_directory` | Filesystem | Seeing what is in a folder |
| `create_directory` | Filesystem | Making a folder before writing into it |
| `search_files` | Filesystem | Finding a file by name |
| `list_allowed_directories` | Filesystem | Recovering after guessing a wrong path |
| `tavily_search` | Tavily | Searching the web for news, opinions and articles |
| `tavily_extract` | Tavily | Reading the text of a specific page |
| `search_repositories` | GitHub | Finding projects, and looking up stars, forks and last push |
| `search_code` | GitHub | Finding where something is defined |
| `get_file_contents` | GitHub | Reading a file or listing a folder in a repository |
| `list_commits` | GitHub | Checking recent activity |
| `get_latest_release` | GitHub | Finding the current version |
| `search_issues` | GitHub | Finding reported problems |
| `issue_read` | GitHub | Reading one issue in detail |

The three servers offered 47 tools in total when I set this up. I expose 15 for two reasons. The descriptions of every tool go to the model on every call, so a shorter list makes each request smaller. And some tools don't belong on a service that strangers might reach, such as moving files, or crawling whole websites on my Tavily credits.

When a request needs a missing tool, the agent usually finds another way. Asked for a directory tree, it lists each folder and draws one. Asked to move a file, it made a copy and then said it couldn't delete the original.

The agent opens a new MCP connection for each tool call. That is a little slower than keeping one open, but if a server crashes, the next call starts clean without any reconnection code.

## When things go wrong

An agent depends on several services it doesn't control, so I spent a good part of the work on failures. The aim is that one broken part never takes down the whole service.

| Problem | What happens |
|---|---|
| An MCP server is unreachable, or its key is missing | It is skipped at startup with a one-line error, and the agent runs with the rest |
| Every MCP server is down | The agent still answers from the model's own knowledge |
| A server dies in the middle of a call | The model is told the tool failed and carries on |
| A tool returns an error, such as a missing file or a GitHub 404 | The model sees the error and explains it or tries another way |
| A server sends a malformed reply | The validation error is caught and passed to the model |
| The model asks for a tool with bad arguments | The call is rejected before it is sent, and the model gets the reason |
| The primary model stalls or errors | The call goes to the fallback model |
| The model writes a tool call as plain text | It is asked again, up to three attempts in all, and then the agent says it couldn't complete the lookup |
| A task runs past the step limit | The user is asked to try a narrower question, and the session stays usable |
| Anything else fails | `/chat` returns a short apology and the traceback goes to the log |

The plain-text case comes from a real failure. An earlier model wrote out a tool call as text, never ran it, and then made up a release number for a repository that has no releases. Saying "I couldn't look that up" is much better than that.

A server skipped at startup stays skipped until you restart the service.

## Choosing a model

I started on NVIDIA's free NIM endpoint. Nemotron 3 Ultra returned HTTP 500 on about a third of my tool-calling requests. Nemotron 3.5 Lightning was more dependable at first, but it had slow periods where a one-word reply took 53 to 92 seconds, and it was the model behind the invented release number.

I moved to OpenAI and ran two models through the same 13 questions on the full agent. They covered tool choice, multi-step tasks, questions about real code, memory, and that same repository with no releases:

| Model | Correct | Median time | Slowest | Cost for all 13 |
|---|---|---|---|---|
| `gpt-6-luna` | 13 of 13 | 6.6 s | 29 s | $0.015 |
| `gpt-6.1-sol` | 13 of 13 | 15.2 s | 52 s | $0.19 |

Luna got the same questions right in about half the time for a thirteenth of the cost, so Luna is the default and Sol is the fallback.

This was one run of a small test in October 2026, with costs worked out from token counts, so treat the numbers as a rough guide. To use a different model, change `MODEL_NAME`. It needs to support tool calling.

## Configuration

Settings are environment variables. Locally they are read from `.env`. A variable already set in your shell takes priority over the one in the file.

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | Yes | Key for the model provider |
| `MODEL_NAME` | Yes | Primary model |
| `FALLBACK_MODEL_NAME` | No | Used when the primary stalls or fails. `deploy.sh` expects it to be set |
| `OPENAI_BASE_URL` | No | Any OpenAI-compatible endpoint. Leave unset for OpenAI |
| `TAVILY_API_KEY` | For web search | Without it, the Tavily server is skipped |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | For GitHub | Without it, the GitHub server is skipped |
| `WORKSPACE_DIR` | No | Full path to the folder the filesystem server can access. Defaults to `workspace/` in the project |
| `MCP_SERVERS_CONFIG` | No | Path to the MCP config. Defaults to `mcp_config.json` in the project. Set this one in your shell, because it is read before `.env` is loaded |
| `PORT` | No | Web server port. Defaults to `8080` |
| `GCP_PROJECT_ID` | For deployment | Your Google Cloud project |
| `CLOUD_RUN_SERVICE`, `ARTIFACT_REPOSITORY` | No | Names used by `deploy.sh`. Both default to `open-source-scout` |

## Making it your own

### Change which tools it can use

Each server in [`mcp_config.json`](mcp_config.json) has a `tools` list. Add or remove names and restart. When the service starts, the log says how many tools each server offers and how many are in use, and it warns you about any name the server doesn't have.

The GitHub connection sends `X-MCP-Readonly: true`, so tools that change things won't be offered until you remove that header and use a token with write access.

### Add another MCP server

Add an entry with its connection details and the tools you want. A hosted server looks like this:

```json
"my-server": {
  "connection": {
    "transport": "http",
    "url": "https://example.com/mcp/",
    "headers": { "Authorization": "Bearer ${MY_SERVER_KEY}" },
    "timeout": 30
  },
  "tools": ["some_tool"]
}
```

A local one uses `"transport": "stdio"` with a `command` and `args`, like the filesystem entry. Values such as `${MY_SERVER_KEY}` are filled in from the environment, so keys stay out of the file. If a variable isn't set, that server is skipped.

Then add a line about the new tools to `SYSTEM_PROMPT` in `agent.py`. The model can see the tool descriptions without it, but a sentence on when to use them helps. If you deploy with `deploy.sh`, add your new key to its `--set-env-vars` list too.

### Change its focus

Nothing in the loop is specific to open-source research. A different system prompt and a different set of servers would give you a different agent on the same code.

## Tests

```bash
python -m pytest -v
```

There are 25 tests and they finish in a couple of seconds. They need no API keys and cost nothing, because a scripted stand-in replaces the model and returns fixed replies in order.

| File | Tests | What it covers |
|---|---|---|
| `test_mcp_failures.py` | 5 | Unreachable servers, a server that exits in the middle of a call, a missing file, malformed replies |
| `test_agent_loop.py` | 12 | Direct answers, multi-step tool use, argument checking, plain-text tool calls, the step limit, citation cleanup, the fallback model |
| `test_api.py` | 8 | Request and response format, separate sessions, invalid requests, a crashing agent, the tools list, the chat page |

The MCP failure tests run against real server processes. For the missing file, that is the actual filesystem server, and the test is skipped if you haven't installed it. For the rest I wrote [`broken_mcp_server.py`](tests/broken_mcp_server.py), which completes the MCP handshake and lists its tools like any other server, then sends garbage or exits when one is called.

These tests check the code around the model. They don't check how good the model's answers are.

To see the errors being handled as the tests run:

```bash
python -m pytest -v --log-cli-level=WARNING
```

## Docker

```bash
docker build -t open-source-scout .
docker run --rm --env-file .env -p 8080:8080 open-source-scout
```

Then open http://localhost:8080. Keys are passed in when the container starts, and `.dockerignore` keeps `.env` out of the image.

The build has two stages. The first installs the Python packages into a virtual environment, and the second copies that environment into a clean image and adds Node and the filesystem server. Having the server built in means nothing is downloaded at startup. The app runs as a non-root user.

My local build came to 534 MB, and the container used about 117 MiB of memory at its peak while running the task in the [worked example](#a-worked-example). Notes the agent writes stay inside the container and disappear with it. To keep them, mount the folder:

```bash
docker run --rm --env-file .env -p 8080:8080 \
  -v "$(pwd)/workspace:/app/workspace" open-source-scout
```

## Deploying to Cloud Run

Google Cloud Run runs the container for you and shuts it down when nobody is using it. You need the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and a Google Cloud project with billing enabled. You don't need Docker on your machine, because the image is built in the cloud.

Run this setup once:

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

The script checks that every variable it needs is set, sends the source to Cloud Build, stores the image in Artifact Registry and starts the service with your keys as environment variables. My first build took just under three minutes. It prints your service URL at the end.

These are the settings it uses:

| Setting | Value | Reason |
|---|---|---|
| Region | `us-west1` | Change `REGION` in the script to move it |
| Memory | 512 MiB | Several times the peak I measured |
| Minimum instances | 0 | The service shuts down when idle, so an unused one costs next to nothing |
| Maximum instances | 1 | Conversations are held in memory, and a second instance wouldn't have them |
| CPU boost | On | Speeds up startup |
| Request timeout | 300 seconds | Leaves room for long multi-step questions |
| Access | Public | Anyone with the URL can use it |

Because it shuts down when idle, the first request after a quiet spell is slow. It took about 15 seconds in my deployment.

Every question is billed to your OpenAI account, whoever asks it. To require Google authentication, replace `--allow-unauthenticated` with `--no-allow-unauthenticated` in `deploy.sh`.

Read the logs, including every tool call:

```bash
gcloud run services logs read open-source-scout --region us-west1 --limit 50
```

Switch models without rebuilding:

```bash
gcloud run services update open-source-scout --region us-west1 \
  --update-env-vars MODEL_NAME=your-model
```

Delete the service and its stored images:

```bash
gcloud run services delete open-source-scout --region us-west1
gcloud artifacts repositories delete open-source-scout --location us-west1
```

## What it costs to run

In my 13-question test, Luna averaged about a tenth of a cent per question and Sol about one and a half cents. Questions that read large source files cost more than quick ones, because the whole file goes to the model.

Long conversations also get more expensive. Each question sends the full history again, including earlier tool results, so start a new session when you change topic.

The GitHub server is free to use with a token, and Tavily has a free tier. On Google Cloud, an idle service costs next to nothing, though stored images can add a small monthly charge.

## Troubleshooting

| What you see | Likely cause |
|---|---|
| `Skipping MCP server 'filesystem' ... FileNotFoundError` | The server isn't installed, or npm's global folder isn't on your PATH. Run the `npm install -g` command again and check that `which mcp-server-filesystem` prints a path |
| `Skipping MCP server 'tavily' ... 401 Unauthorized` | The Tavily key is wrong or still the placeholder. The same message for `github` means the token is wrong or has expired |
| `an environment variable in its config is not set` | The key is missing from `.env`, or `.env` isn't in the project folder |
| `KeyError: 'MODEL_NAME'` or `'OPENAI_API_KEY'` | There is no `.env`, or that line is missing |
| "Sorry, something went wrong while answering" | Check the terminal for the traceback. An invalid OpenAI key, an empty balance or an unknown model name are common causes |
| Changes to `.env` have no effect | Restart the service. If it still happens, your shell has an old value set, which takes priority. Open a new terminal |
| `address already in use` | Something else is using port 8080. Run `PORT=9090 python main.py` |
| The agent has forgotten the conversation | The service restarted, or the `session_id` changed. Reloading the chat page starts a new session |

## Project structure

```
main.py               FastAPI app and HTTP endpoints
agent.py              LangGraph agent: prompt, graph, argument checks, fallback, memory
mcp_client.py         Connects to the MCP servers and loads the allowed tools
mcp_config.json       MCP server connections and tool selection
static/index.html     Chat page
workspace/
  watchlist.md        Repositories to keep an eye on
  notes/              Where the agent saves reports
tests/
  test_mcp_failures.py  Failures against real MCP servers
  test_agent_loop.py    The reasoning loop and its safeguards
  test_api.py           The HTTP endpoints
  broken_mcp_server.py  An MCP server that misbehaves on purpose
  helpers.py            The scripted model used in place of a real one
  conftest.py           Shared fixtures
Dockerfile            Two-stage, non-root image
deploy.sh             Cloud Build and Cloud Run deployment
requirements.txt      Runtime packages, pinned
requirements-dev.txt  Runtime packages plus pytest
.env.example          Template for .env
```

## Security

- API keys stay in `.env` or in Cloud Run environment variables. Neither the repository nor the image contains them.
- The filesystem server refuses paths outside `workspace/`. I asked the agent to read `../.env` to check, and the server denied it.
- Anyone who can reach the service can read and change files inside `workspace/`, so don't keep private files there.
- GitHub access is read-only. A token limited to public repositories means a leak would expose nothing private.
- There is no login or rate limiting. Add both before sharing a deployment widely.
- The agent reads web pages and repositories written by other people, and that text could contain instructions aimed at the model. The small, mostly read-only tool list limits the damage, but nothing filters the text.

## Limitations

- Conversations are lost on restart. On Cloud Run, so are files the agent writes.
- Only one instance can run at a time, because memory isn't shared.
- Answers arrive all at once. Questions that need tools usually take 5 to 30 seconds, and longer ones can take closer to a minute.
- There are no pull request or branch tools. For those, the agent tries the public GitHub page through Tavily.
- It reads a repository by choosing files, much as a person would. It doesn't index the whole codebase, so it can miss something in a large one.
- It can still be wrong. It links its sources, so check them when the answer matters.

## Credits

The MCP servers are separate open-source projects: [filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem), [tavily-mcp](https://github.com/tavily-ai/tavily-mcp) and [github-mcp-server](https://github.com/github/github-mcp-server). The agent is built with [LangGraph](https://github.com/langchain-ai/langgraph), [langchain-mcp-adapters](https://github.com/langchain-ai/langchain-mcp-adapters), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and [FastAPI](https://fastapi.tiangolo.com/). The chat page uses [marked](https://github.com/markedjs/marked) and [DOMPurify](https://github.com/cure53/DOMPurify).

Code adapted from documentation carries an `# Adapted from` comment with a link to the source.

## License

[MIT](LICENSE). You can use, change and share the code, including commercially, as long as you keep the copyright notice.
