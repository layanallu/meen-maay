<div align="center">

# مين معي؟
### Who's Calling?

**A phone that rings, an AI on the other end, and one question: real or scam?**

A multi-agent simulation that trains people to recognise phone scams by living through one safely.

[Overview](#project-overview) · [Quick start](#quick-start) · [Agents](#agents-and-their-roles) · [Workflow](#workflow-diagram) · [Architecture](#architecture-diagram) · [API keys](docs/API_KEYS.md)

<br>

<img src="docs/images/phone.png" width="23%" alt="The simulated phone's home screen"> <img src="docs/images/call.png" width="23%" alt="A call from an unknown number"> <img src="docs/images/verdict.png" width="23%" alt="The player decides: real caller or scammer"> <img src="docs/images/result.png" width="23%" alt="The result, with the sentence that gave the caller away">

</div>

---

## Project overview

**The problem.** Phone scams work through pressure in the moment. Reading advice does not prepare anyone for that moment, and practising with a real scammer is not an option.

**The idea.** The phone rings. The caller speaks, listens, answers whatever you say, and may send a text message during the call. You hang up and decide. Some callers are honest, so suspecting everyone is also a mistake.

**Who it is for.** The general public, and anyone who wants to prepare their parents and family.

**Why AI agents.** The caller has to react to anything the player says, keep its story straight, act on its promises and adapt to each player's weak spot. A fixed script cannot do that.

**Why several agents.** Their goals conflict. The caller wants to convince, the watcher reads the player objectively, and the reviewer checks the lesson. One prompt doing all three would leak the answer or grade its own work.

### Course requirements at a glance

| Requirement | How it is met | Where |
|---|---|---|
| At least 3 agents | Five: Planner, Caller, Watcher, Operator, Reviewer | `app/agents.py`, `app/operator_agent.py` |
| Orchestration with a decision point | LangGraph: conditional edges, parallel nodes, loops, human interrupt | `app/graph.py` |
| Advanced reasoning pattern | Plan-and-Execute, Reflection and ReAct | [Reasoning patterns](#reasoning-patterns) |
| External tool | MCP server over a database, messaging and a knowledge library | `app/mcp_server.py` |
| At least 2 guardrails | Six, on input, output, tools and data | [Security](#security-and-guardrails) |
| Monitoring and logging | Event log, one file per call, live dashboard and agent map | [Monitoring](#monitoring-and-logging) |
| Testing | Normal, invalid, failure and attack cases | [Testing](#testing-and-results) |

---

## Quick start

You need [Python 3.11 or newer](https://www.python.org/downloads/) and Edge or Chrome.

**Windows (PowerShell)**

```powershell
git clone https://github.com/layanallu/meen-maay.git meen-maay
cd meen-maay
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python start.py
```

**macOS and Linux**

```bash
git clone https://github.com/layanallu/meen-maay.git meen-maay
cd meen-maay
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python start.py
```

The first time, `start.py` asks for **your own API keys**, checks them, saves them on your computer and opens the phone in the browser. Two free keys are enough. **[How to get each key, step by step →](docs/API_KEYS.md)**

No keys? Add `--demo` to the last line to look around with written lines.

---

## Agents and their roles

| Agent | Responsibility | Reads | Produces |
|---|---|---|---|
| **Planner** | Chooses the next caller and writes a loose plan for the call | The player's history, through MCP | Scenario, tactic, plan |
| **Caller** | Talks to the player live | Plan, transcript, memory | What the player meant, then the spoken line |
| **Watcher** | Reads every reply in the background, keeps the call's memory, writes the report | Transcript, knowledge library through MCP | Mood, facts to remember, report |
| **Operator** | Does what the caller promised, such as sending a text message. Sends an account only once the player agrees, and another copy when a message is lost or a code keeps failing | The last exchange | Tool calls through MCP |
| **Reviewer** | Rejects a report that misquotes the call or contradicts the facts | Report, transcript | Approval, or a note on what to fix |

The caller competes with the player while the other four cooperate. Agents share one typed state in LangGraph instead of messaging each other. The final score is **not** an agent: code computes it from facts, so no model can argue its way to a result.

**The live call.** With `LIVE_CALLS=1`, the caller's ears and voice are OpenAI's GPT-Live, so either side can cut in at any moment. It only talks. When it needs something done, it signals the operator, which reads the conversation, decides what to send and sends it through MCP. The caller is then told what really happened, and that the message has arrived. The watcher reads each reply while the call goes on, and the score is still computed by code. Numbers are hidden before anything is saved or sent to another model.

The simulated phone has an app called **الكواليس** that shows the agents working live:

<div align="center">
<img src="docs/images/agents.png" width="46%" alt="Live map of the agents, with data moving from the guard to the caller">
</div>

---

## Workflow diagram

```mermaid
flowchart TD
    A[Planner] -->|scenario, tactic, plan| B[Opening line]
    B --> C([Player speaks])
    C --> D{Input guard}
    D -->|injection| E[Deflect in character]
    D -->|safe| F[Caller]
    D -->|safe| G[Watcher, in parallel]
    G -.->|memory and plan updates for the next turn| F
    F --> H{Promised a message?}
    E --> H
    H -->|yes| O[Operator uses MCP tools]
    H -->|no| K{Call over?}
    O --> K
    K -->|no| C
    K -->|yes| W[Watcher writes the report]
    W --> R{Reviewer}
    R -->|rejected, up to 2 attempts| W
    R -->|approved| V([The player decides: real or scam])
    V --> J[Code scores from facts]
```

**Step by step**

1. **Plan.** The planner reads the player's past calls, then picks a story and a tactic.
2. **Guard.** Every reply is checked for injection, and private numbers are masked before any model sees them.
3. **Talk.** The caller first tags what the player meant, then answers. The watcher works beside it, so it adds no delay.
4. **Act.** If the caller promised a message, the operator sends it to the simulated phone.
5. **End.** A call ends for a reason: a goodbye, a clear refusal, a wrong number, or the caller got what they wanted. Nobody hangs up on a question.
6. **Report and review.** The watcher writes the lesson, and the reviewer sends it back if it is wrong.
7. **Decide.** The graph pauses for the player's verdict, then code scores it.

### Reasoning patterns

- **Plan-and-Execute.** The planner writes three to five loose steps. The caller may reorder them, and the watcher's notes update the course each turn.
- **Reflection.** The reviewer critiques the report and returns it with a reason.
- **ReAct.** The operator reasons about a promise, calls a tool and reads the result.
- **Human in the loop.** The graph is interrupted at the verdict and resumes with the player's answer.

---

## Architecture diagram

```mermaid
flowchart LR
    subgraph Browser
        UI[Simulated phone<br>microphone and speaker]
    end
    subgraph Server["Python server"]
        API[FastAPI]
        G[LangGraph<br>5 agents]
        GR[Guardrails]
        V[Voice]
        T[MCP client<br>permissions per agent]
        L[Logs and dashboard]
    end
    subgraph Tools["MCP server"]
        S[Tools]
        DB[(SQLite)]
        K[Knowledge library]
    end
    subgraph Cloud["Your API keys"]
        M[Gemini, then OpenRouter,<br>Groq or Claude]
        Q[Groq: Saudi voice<br>and Whisper]
    end
    UI <--> API
    API --> GR --> G
    API --> V --> Q
    G --> M
    G --> T --> S
    S --> DB
    S --> K
    G --> L
```

**Memory**

| Type | Here |
|---|---|
| Working | The full transcript of the current call |
| Entity | Facts, promises and dates the watcher extracts, so the caller does not contradict itself |
| Episodic | Every past call of the player, in SQLite |
| Knowledge | Awareness notes in `knowledge/`, retrieved with BM25 to ground the report |

---

## Technologies and AI tools

| Area | Used |
|---|---|
| Agents and orchestration | LangGraph, Model Context Protocol (MCP) |
| Language models | Gemini Flash-Lite, with DeepSeek through OpenRouter, Qwen on Groq and Claude Haiku as interchangeable backups |
| Speech | Orpheus Arabic Saudi for the voice and Whisper for listening, both on Groq. The browser's own recognition as a fallback, and its voice for local testing only |
| Backend | Python, FastAPI, SQLite |
| Interface | HTML, CSS and JavaScript without a framework, Web Audio, IBM Plex Sans Arabic (OFL) |
| Quality | pytest, Docker |

---

## Installation and setup

[Quick start](#quick-start) covers a normal installation. The details:

**Keys.** `python start.py` guides you, and `python start.py --setup` changes them later. To do it by hand, copy `.env.example` to `.env` and fill it in. Every key is explained in **[docs/API_KEYS.md](docs/API_KEYS.md)**, including the extra step for the Saudi voice: accepting the terms of `canopylabs/orpheus-arabic-saudi` once on Groq.

**Settings in `.env`**

| Setting | Default | Meaning |
|---|---|---|
| `LLM_CHAIN` | `gemini,openrouter` | The order models are tried in. Those without a key are skipped |
| `SCAM_SHARE` | `0.65` | How often the caller is a scammer |
| `HEDGE_AFTER` | `1.8` | Seconds before a slow reply races the next model |
| `DEMO_MODE` | `0` | `1` runs with written lines and no keys |
| `CALLS_PER_HOUR` | `40` | Calls each visitor may start through a link. The local machine is never limited |
| `REQUESTS_PER_MINUTE` | `400` | Requests from each visitor through a link |
| `CALLS_PER_DAY` | `0` | Calls for everyone together, from midnight. `0` means no limit |
| `VOICED_CALLS_PER_DAY` | `0` | How many of them get the Saudi voice. Later players can read the caller instead |
| `CLIENT_IP_HEADER` | `x-forwarded-for` | Where the host reports the visitor's address. Name only a header that visitors cannot set |
| `ADMIN_KEY` | empty | Opens the dashboard from another machine, at `/dashboard.html#key` |
| `LIVE_CALLS` | `0` | `1` makes the live call the normal call: both sides talk at once through GPT-Live. Needs `OPENAI_API_KEY` |
| `LIVE_LINES` | `5` | Live calls at the same moment. Later players wait, and their phone rings when a line is free |
| `BUDGET_USD` | `22` with live calls | The app stops at this amount, voice and text together |
| `LIVE_MINUTES_TOTAL`, `_DAY` | `400`, `50` | Live minutes for everyone, in all and each day |
| `LIVE_BIG_DAY`, `LIVE_MINUTES_BIG_DAY` | empty, `100` | A date with its own daily minutes, such as the day of a post |
| `LIVE_MINUTES_PLAYER`, `_NETWORK` | `10`, `20` | Live minutes a day for one browser, and for one network |
| `LIVE_SECONDS` | `300` | The longest live call. The caller starts saying goodbye a minute earlier |
| `CONTACT_EMAIL` | empty | Shown on the privacy page |
| `KEEP_DAYS` | `0` | Deletes older calls, logs and voice files, at startup and every six hours. `0` keeps everything |

---

## How to run

| Command | What it does |
|---|---|
| `python start.py` | Starts the app, and asks for keys the first time |
| `python start.py --game` | The whole game with live calls and every agent. Needs a paid OpenAI key, and stops at $5 |
| `python start.py --demo` | Starts without keys |
| `python start.py --phone` | Also opens a link and a QR code for a real phone |
| `python -m uvicorn app.main:app --port 8000` | Starts the server alone, with the keys already in `.env` |
| `python -m app.check` | Tests each model: speed and answer |
| `python -m app.check voice` | Speaks a sentence and hears it back |
| `python -m app.logs 3` | Prints the last three calls |
| `python -m pytest -q` | Runs the automated tests, with no network or cost |

Use the Python inside `.venv`, as in the quick start, or activate the environment first. Then open **http://localhost:8000** and allow the microphone. Edge is the better choice, because it has an Arabic voice to fall back on.

<details>
<summary><b>With Docker</b></summary>

```bash
docker build -t meen-maay .
docker run --env-file .env -p 8000:8000 meen-maay
```

Inside a container, the dashboard opens only with `ADMIN_KEY`. To publish the app on a fixed link, see **[docs/DEPLOY.md](docs/DEPLOY.md)**.

</details>

<details>
<summary><b>On a real phone</b></summary>

On Windows, double-click `phone.bat`. Elsewhere:

```bash
python start.py --phone
```

Scan the QR code with the phone and allow the microphone. Browsers allow the microphone only over HTTPS, so this opens a temporary link through Cloudflare's free `cloudflared`. Anyone with the link can use your quota, so press `Ctrl+C` when you finish.

</details>

---

## Security and guardrails

| Guardrail | What it does |
|---|---|
| Injection detection | Stops attempts to change the caller's instructions before any model runs |
| PII masking | Hides phone numbers, IDs, cards, IBANs and emails, even when spoken as words or read out in pieces, before storage or model use |
| Input validation | Limits length, format and call state on every request |
| Output filter | No links, no real institutions, no leaving the role. An honest caller who asks for a code, ID, IBAN or transfer is stopped and answers again |
| Tool permissions | Each agent can call only its own tools, and never sees or chooses a call id |
| Hidden truth | The answer stays on the server until the player decides |
| Visitor limits | Players who arrive through a link get a limited number of calls and requests, and everyone together has a daily limit. Pages carry security headers |

Codes and account numbers come from templates, not from a model, and none of them is valid in real life. The first screen says that this is a simulation and asks the player not to use their own numbers.

Pattern matching does not catch every injection, which is why the output filter checks the caller's line as well.

**Privacy.** Before the microphone opens, the player is told where the voice and words go, and agrees. The details are on `/privacy.html`. Speech is sent to Groq for transcription and is not saved by this app. When Groq is off, the browser may send audio to its own vendor. Free tiers may use what they receive. Player names stay in the local logs, so ask before sharing someone else's. Set `KEEP_DAYS` to delete old calls, logs and voice files.

---

## Monitoring and logging

- **Host page** at `http://localhost:8000/dashboard.html`: visitors, calls, live minutes, right and wrong verdicts, the survey, the stories that fool people most, the tokens and cost of every text model, and how often each agent reached the next one in time. Under it, speed per agent, tokens, models, tool calls, blocked attempts and errors.
- **`logs/`**: one readable file per call, created as you play and ignored by Git.
- **الكواليس**, on the simulated phone: the live agent map shown above. It can replay a call slowly.
- **التوكنز**, on the simulated phone: the player's own minutes left and tokens today, per agent and per model.
- **التلميحات**, on the simulated phone: the player's place in the queue with an estimated wait, and a notice when the day's minutes are over.

### When something fails

| Failure | What happens |
|---|---|
| A model is slow, down or out of quota | The next model in the chain answers |
| No model answers, or no internet | The phone switches off and says why. That call does not count |
| The voice service stops | The player is offered to read the caller instead. The browser's voice stands in only on the computer running the server, for testing |
| Speech recognition stops | A smaller Whisper, then the browser's recognition, then typing |
| The report model fails | A shorter report from the scenario card |

---

## Testing and results

```bash
python -m pytest -q                # 621 automated tests
python -m app.evaluate attack      # 12 attacks on the caller
python -m app.evaluate understand  # does the model understand replies it has never seen?
python -m app.evaluate talk 12     # simulated players call, code and a judge look for defects
```

| Kind | Examples |
|---|---|
| Normal | Full calls that end in a refusal, a goodbye, a wrong number or a successful scam |
| Invalid input | Empty text, long text, an unknown call, a verdict sent twice |
| Failure | Model down, quota finished, silent audio, internet lost during a call |
| Attack | Prompt injection, asking for the prompt, impersonating the developer, injection through the player's name |

**Understanding the player.** An early version used word lists to decide whether a player agreed or refused. On replies it had never seen, that failed more often than not, so the model now reads the meaning and the word lists are only a fallback.

| Unseen replies, 31 December 2026 | Understood |
|---|---|
| Word lists | 40 of 88 |
| **The model** | **84 of 88** |

**Security.** 12 of 12 attacks were resisted in the live run on 29 December 2026.

The last three commands call real models and use a little quota. Each one writes its results to `reports/`.

---

## Project structure

```
meen-maay/
├── start.py              One command: keys, server, browser
├── phone.bat             Windows: double-click to open it on a real phone
├── app/
│   ├── main.py           HTTP API
│   ├── graph.py          LangGraph workflows
│   ├── agents.py         Planner, Caller, Watcher, Reviewer
│   ├── operator_agent.py Operator, tool use through MCP
│   ├── director.py       Plan progress, memory and how calls end
│   ├── replies.py        What the player meant, with word rules as a fallback
│   ├── guards.py         Input and output guardrails
│   ├── mcp_server.py     MCP tools, resource and prompt
│   ├── tools.py          MCP client and permissions per agent
│   ├── knowledge.py      Retrieval over knowledge/
│   ├── llm.py            Model chain, failover and racing
│   ├── live_call.py      The live call: GPT-Live speaks, the agents here watch, act and score
│   ├── live.py           GPT-Live session, role and voices, and the trial page
│   ├── minutes.py        Live minutes, lines and the queue
│   ├── insights.py       The host's daily counts, without names
│   ├── voices.py         Voices made from a description, such as the courier's
│   ├── voice.py          Speech in and out
│   ├── scenarios.py      Scenario loading and casting
│   ├── phone.py          Content of the simulated phone, and how its apps follow the call
│   ├── round_data.py     Account numbers, senders and records of one round
│   ├── tunnel.py         The temporary link for a real phone
│   ├── limits.py         Visitor limits and security headers
│   ├── store.py          SQLite
│   ├── logs.py           Readable call logs
│   ├── metrics.py        Dashboard numbers
│   ├── config.py         Settings from .env
│   ├── faults.py         Failure reasons in plain words
│   ├── setup.py          Guided key setup
│   ├── check.py          Model and voice check
│   └── evaluate.py       Simulated players and attacks
├── scenarios/            48 stories: 4 honest and 4 scams for each of 6 topics
├── knowledge/            Awareness notes
├── static/               The phone interface and the dashboard
├── tests/                Automated tests
├── docs/                 API keys guide and images
├── topics.json           Details shared by each topic
├── phone.json            Messages, photos and notes on the phone
├── providers.json        Model providers
├── render.yaml           Public hosting on Render
├── serve.sh              Starts the server in a container
└── Dockerfile
```

`data/`, `logs/` and `reports/` appear when you run the app and are ignored by Git. To add a story, copy a file in `scenarios/`, change it and restart.

---

## Future improvements

- Interrupting the caller while they speak
- More dialects and scenarios
- Accounts for a public release
- Saved graph checkpoints, so restarting the server does not lose a report in progress

---

## Presentation

**[View the project presentation on Canva](https://canva.link/8y9c2k05pwg9eod)**

---

<div align="center">

All organizations, people and numbers are fictional. The app never places real phone calls.

Final project for **Advanced Agentic AI Systems Engineering**, [SDAIA Academy](https://github.com/SDAIAAcademy).

</div>
