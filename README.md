# Photon

[![tests](https://github.com/maneesh-30/photon/actions/workflows/ci.yml/badge.svg)](https://github.com/maneesh-30/photon/actions/workflows/ci.yml)

> Maintained by maneesh-30.

**An AI engineer that joins your customer calls and answers out loud, from your
own code, docs and tickets, with a source behind every claim.**

![Photon answering a customer's question during a live call](docs/images/call.jpg)

**[Watch the two-minute demo](docs/photon-demo.mp4)**

## The problem

A customer asks *"if our server is down, does your webhook retry?"* Only the
engineer who wrote it knows. So engineers sit in calls, or the customer hears
"let me get back to you".

A chatbot does not fix this. It cannot join a call, and when it does not know, it
makes something up. In front of a customer, a confident wrong answer is worse
than none.

## What Photon does

| | |
|---|---|
| **Joins the call and speaks** | A voice in the room, with live captions. Interrupt it and it stops. |
| **Proves every answer** | Each claim links to a file and line, commit, ticket or message. |
| **Says "I don't know"** | No evidence, no answer. A claim that cites nothing real is removed before it is spoken. |
| **Explains why, not just what** | `explain_why` follows code → commit → ticket → the discussion that decided it. |
| **Sees the shared screen** | Reads an error message off a customer's screen and uses it as evidence. |
| **Speaks four languages** | English, Hindi, Telugu and Tamil, detected as people talk. |
| **Whispers** | In someone else's meeting, it sends answers privately to your team only. |
| **Remembers** | Follow-up questions work, and earlier calls can be cited. |
| **Sums up the call** | Hang up and see every question, its answer and its sources, with what still needs a follow-up. |

| Why does this exist? Every hop is shown | It reads the customer's screen |
|---|---|
| ![The chain from code to commit behind an answer](docs/images/provenance.jpg) | ![A shared checkout page showing an error](docs/images/screen-share.jpg) |
| **It refuses to guess** | **Whisper: only your team sees this** |
| ![Photon declining to answer a question it has no source for](docs/images/abstain.jpg) | ![A private suggested answer with its sources](docs/images/whisper.jpg) |

## How it works

```mermaid
flowchart LR
    caller([People on a call]) <-->|voice, video, screen| lk[LiveKit]
    lk <--> agent["call-agent<br/>speech in and out"]
    web["client<br/>Next.js website"] <--> lk
    agent -->|question| brain
    web -->|question| brain
    subgraph brain["server · FastAPI"]
        plan[Plan] --> tools["Search<br/>19 tools, in parallel"] --> compose[Write the answer] --> verify["Verify<br/>every citation"]
    end
    tools --> q[(Qdrant<br/>meaning)]
    tools --> n[(Neo4j<br/>code structure)]
    tools --> p[(Postgres<br/>accounts, calls)]
    src["GitHub · Slack · Jira · Notion<br/>Linear · Datadog · your docs"] -->|Celery worker| q
```

One question goes through four steps:

1. **Plan.** The model picks which tools to call. Code-only questions follow fixed
   rules instead, which saves a round trip of about 1.7 s.
2. **Search.** Tools run in parallel. Code search takes 20 candidates by meaning,
   then a reranker reads each one against the question.
3. **Write.** The model answers using only the evidence it was given.
4. **Verify.** Plain code, not AI, checks each citation against the evidence that
   was really fetched, removes what fails and lowers the confidence.

### Design decisions

| Decision | Why |
|---|---|
| The verifier is ordinary code | A model checking a model can be wrong in the same way twice. |
| Workspace ids are set by the server, never by the model | A bad guess must not be able to read another customer's data. |
| The answer engine knows nothing about calls | `server/app/agent` has no voice or video imports, so the same code serves a call, the website and the tests. |
| The voice worker is a separate process | Its libraries conflict with the server's, and a crash there cannot take the server down. |
| Every outside service can fail | See the next table. |

### When something breaks

| If this fails | Photon does this |
|---|---|
| The embedding service refuses | Searches by keyword, and still indexes new files |
| The AI model is down or out of quota | Tries a backup provider, then points to the closest source and says it cannot explain it right now |
| Every search fails | Says the search failed, instead of "nothing found" |
| The reranker fails | Keeps the original order |
| The voice service is slow | Races a second request, then switches method |
| The voice worker dies | Restarts by itself in seconds |

## Results

Measured by the accuracy check in [`server/evals`](server/evals) on a fictional
company's code, docs, tickets and chat, with the default model
(`gemini-3.5-flash-lite`). Other models score differently.

| Measure | Result |
|---|---|
| Standard questions: right tool, right facts, abstains when it should, real citations | **24 / 24** |
| Hard questions | **15 / 16** |
| Time to write an answer (speech adds to this) | **2.1 s** median, 2.2 s at the 90th percentile |
| Right code ranked first, before → after reranking | 2 of 8 → **6 of 8** |

Every question scored is in the repo, and the check can be rerun with one command
(see [Testing](#testing)). The model varies between runs: most score 24, and
the log records some as low as 20.

## Security

- Every workspace is separate. Someone who is not a member gets "not found",
  never a hint that it exists. [`test_tenancy.py`](server/tests/test_tenancy.py)
  and [`test_signed_out_access.py`](server/tests/test_signed_out_access.py) try to
  break this over real HTTP.
- Guests wait outside a call until a member lets them in, checked on the server.
- Only the voice worker can write a call's transcript. It proves itself with a key that
  fits one call, so knowing the call's code is not enough.
- Connector credentials are encrypted, and are never sent back by the API.
- Production refuses to start without a real `SECRET_KEY`.

## Try it

**Prerequisites**: Docker, Python 3.12 (not 3.13 — `voyageai` has no 3.13
wheel), Node 20.9+.

```bash
# 1. Data stores
docker compose up -d

# 2. Server (brain-api)
cd server
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in the keys below
uvicorn app.main:app --reload --port 8000

# 3. Celery worker (ingestion/sync jobs) — separate terminal, same venv
cd server && source .venv/bin/activate
celery -A app.tasks.celery_app worker --loglevel=info
# macOS note: use --pool=solo. The default forking pool can segfault
# (an Objective-C fork-safety crash in a native library) the first time
# it parses a TypeScript file during ingestion.

# 4. Client (console)
cd client
npm install
cp .env.local.example .env.local
npm run dev   # http://localhost:3000

# 5. Call agent (voice worker) — only needed for live calls
cd call-agent
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 worker.py dev
```

**On Windows**, create the virtual environments with `py -3.12 -m venv .venv`
and activate them with `.venv\Scripts\activate`. After the one-time installs and
`.env` files above, start and stop everything with one command:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1        # start
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 stop
```

Then open http://localhost:3000 and create an account. **No accounts to connect?**
Press *Try with mock data* on the dashboard. It loads small samples, clearly marked
`[MOCK]`, through the same code a real connection uses.

You need free keys from [LiveKit](https://livekit.io), [Deepgram](https://deepgram.com),
[OpenRouter](https://openrouter.ai) and [Voyage AI](https://voyageai.com).

<details>
<summary><b>All settings</b></summary>

**`server/.env`**

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Signs logins and encrypts connector credentials. Any long random text; required in production |
| `POSTGRES_*` / `REDIS_URL` / `QDRANT_HOST` / `QDRANT_PORT` | Data store connections |
| `VOYAGE_API_KEY` | Embeddings and reranking. Without it, search falls back to keywords |
| `OPENROUTER_API_KEY` | All text/vision LLM calls (plan, compose, vision) |
| `BACKUP_LLM_API_KEY` | Optional. A second provider (Groq by default), used only when OpenRouter refuses |
| `GITHUB_TOKEN` | Fallback token for public-repo cloning |
| `GITHUB_APP_ID` / `GITHUB_APP_SLUG` / `GITHUB_APP_CLIENT_ID` / `GITHUB_APP_CLIENT_SECRET` / `GITHUB_APP_PRIVATE_KEY` | GitHub App (sign-in + private-org repo access) — bootstrap via `/dev/github-app/new` (dev-only route) |
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | LiveKit Cloud project. The secret must match `call-agent/.env`: it also proves requests come from the voice worker |
| `DEEPGRAM_API_KEY`, `SARVAM_API_KEY` | Voice stack credentials (used by `call-agent/`, not the server itself) |
| `REPOS_STORAGE_PATH` | Local clone storage — set this; the default gets wiped on reboot |

**`client/.env.local`**

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_BRAIN_API_URL` | Where the console calls the server |
| `NEXT_PUBLIC_LIVEKIT_URL` | Public LiveKit URL (browser-side) |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | Server-side only — the token-minting route needs these; never sent to the browser |

**`call-agent/.env`**

| Variable | Purpose |
|---|---|
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | Same LiveKit project as the server |
| `BRAIN_API_URL` | Where the voice worker calls the server |
| `DEEPGRAM_API_KEY` | Default voice stack (STT: nova-3, TTS: aura-2) |
| `VOICE_STACK` | `deepgram` (default) or `sarvam` — switches STT **and** TTS together |
| `SARVAM_API_KEY` / `SARVAM_TTS_MODEL` / `SARVAM_TTS_SPEAKER` / `SARVAM_STT_MODEL` | Only used when `VOICE_STACK=sarvam` (Telugu/Tamil/Hindi/English). Without a key, multilingual calls run in English |

</details>

## Testing

```bash
cd server && .venv/bin/pytest -q          # the API must be running for the HTTP tests
cd call-agent && .venv/bin/pytest -q
cd client && npm run lint && npx tsc --noEmit

# Accuracy check: run before trusting a change to the model or the prompts
cd server && .venv/bin/python evals/agent_eval.py <model> [trials]
HARD=1 .venv/bin/python evals/agent_eval.py <model> [trials]
```

The same tests run on GitHub for every push.

## Project layout

```
client/        Next.js website: sign-in, dashboard, call page, whisper
server/app/
  agent/       Plan, search, write, verify
  tools/       The 19 tools the agent can use, and the evidence format
  core/        Embedding, keyword search, code graph, parsing, access checks
  routers/     HTTP API
  services/    GitHub, Slack, Jira and other connectors, whisper
  tasks/       Background import of repositories
server/evals/  Accuracy checks
call-agent/    Voice worker: hears, speaks, watches the shared screen
scripts/       Start and stop everything with one command
```

## Deployment

- **`client/`** deploys to Vercel (root directory `client`), with the
  four `NEXT_PUBLIC_*`/`LIVEKIT_*` variables above set as project env vars.
- **`server/`** and **`call-agent/`** are long-running processes (FastAPI
  + Celery worker + LiveKit worker) — they need a host that supports
  that, not a serverless platform. `call-agent/` in particular must stay
  connected to LiveKit Cloud for the duration of any call.
- `server/app/routers/dev_github_setup.py` and `dev_slack_setup.py` are
  **dev-only bootstrap routes** (App/manifest creation) — mounted only
  outside production and never linked from the product UI.

## Limits today

- Whisper works on Photon's own calls and on pasted text. Joining Google Meet, Zoom
  or Teams needs an account with a meeting-bot provider.
- Customer accounts and logs are sample data; no CRM is connected yet.
- `find_usages` and `trace_symbol` work from imports and search, not a full call graph.

## More

- [FEATURES.md](FEATURES.md): each feature and the problem behind it
- [TODOS.md](TODOS.md): what is done, half done and not started
- [CLAUDE.md](CLAUDE.md): engineering log, with measurements and failed experiments
