# Photon — TODOs

Status of every feature, honestly. Written 2026-09-12.

**Legend:** `[x]` done and verified · `[~]` half done · `[ ]` not started

**Score:** 39 done · 4 half · 31 not started

The done half is the hard half (grounded retrieval, citations, voice). The
missing half is mostly plumbing: whisper mode, distribution, a real customer
record, and the ticket layer.

---

## A. Answer engine

- [x] Planner picks which sources to search per question, runs them in parallel
- [x] 19 tools across code, docs, tickets, Slack, Jira, Notion, Linear, Datadog,
      past calls
- [x] Evidence contract — source type, locator, snippet, score on every item
- [x] Verifier strips any claim not backed by real evidence
- [x] Abstains instead of guessing
- [x] Confidence returned with every answer
- [x] `explain_why` — code → commit → ticket → PR → the Slack thread that decided it
- [x] `check_conflict` — flags docs disagreeing with code
- [x] Multi-repo disambiguation across a workspace
- [x] ~2s answers, measured (median 2065ms, p90 2181ms)
- [x] Accuracy eval harness — base 24/24, hard 15/16
- [x] Memory across turns in one conversation — follow-ups resolve against the
      last 6 turns (`app/agent/history.py`), on the voice and text paths both
- [x] Memory across calls — `search_past_calls` cites earlier calls' transcripts

## B. Voice and call presence

- [x] Joins a live call, hears the caller, speaks the answer
- [x] Multilingual voice — Telugu, Tamil, Hindi, English, detected per utterance
- [x] Small-talk gate — greetings 0ms, ambient chatter ignored
- [x] Poke-to-address on multi-party calls
- [x] Wake word as fallback
- [x] Reads the client's shared screen as citable evidence
- [x] Citation markers stripped from speech, kept in the UI

## C. Photon's own meeting (speak mode)

- [x] Shareable meeting codes
- [x] Waiting room with admit/deny, verified server-side
- [x] Video tiles, mic, camera, screen share
- [x] Captions split by speaker
- [x] Live evidence panel — citation chips, provenance strip, source cards
- [x] Live trace panel — tool running now, latency per step
- [x] Shared transcript per call, exportable as markdown
- [x] Text-input fallback if audio fails
- [x] Per-call source selection and persona
- [x] Refuses to join a call with no sources connected
- [ ] Google Calendar conferencing add-on (Photon in "Add conferencing")
- [ ] Outlook add-in
- [ ] Scheduling page ("book a support call")
- [ ] Dial-in fallback

## D. Whisper mode (works on any meeting platform)

- [ ] Bot joins Meet / Teams / Zoom silently, streams real-time transcript
- [ ] Private Photon thread per team member, invisible to the client
- [ ] Unprompted suggested answers when the client asks something
- [ ] Warnings on suggestions ("not on the roadmap", "internal source only")
- [ ] Slack as an alternative whisper surface
- [ ] Desktop capture — whisper with no bot visible in the client's meeting
- [ ] Threads persist after the call

## E. Sources

- [x] GitHub App — private-org repos, user picks which to import
- [x] Ingest ~17s regardless of repo size, with time estimates
- [x] Slack, including thread replies
- [x] Jira
- [x] Notion, Linear, Datadog
- [x] Document upload
- [~] Customer record — **demo fixtures only**, no real CRM or billing source
      (`get_account`, `list_accounts`, `get_account_logs`, `get_incidents`)
- [ ] Help-desk history (Zendesk, Intercom, Freshdesk)
- [ ] Meeting transcripts from existing notetakers
- [ ] Sentry
- [ ] Microsoft Teams and Confluence (larger companies)

## F. Action layer

- [ ] Photon's own work identity in Jira / Linear / help desk
- [ ] Raises tickets from calls with transcript, citations and account attached
- [ ] Detects commitments ("we'll fix it by Friday") and turns them into work
- [ ] Assigns to the right owner from the org's project/component map
- [ ] Links to a similar existing issue instead of creating a duplicate
- [ ] Post-call follow-up email drafted with sources
- [ ] Notifies rep/client when the ticket resolves

## G. Knowledge that maintains itself

- [ ] Extracts questions and answers from calls into the knowledge base
- [ ] Human approval before an extracted answer becomes knowledge
- [ ] Gap report — questions Photon couldn't answer
- [~] Docs-vs-code drift alerts — engine exists (`check_conflict`), no digest
- [ ] "What changed this week that support should know" digest
- [ ] "Who knows this" expert routing

## H. Workspace, trust and control

- [x] Workspaces, invites, roles, individual vs team
- [x] Email/password and GitHub sign-in
- [x] Credentials encrypted at rest (Fernet)
- [x] Tenant isolation enforced in code, never chosen by the model
- [ ] Client-safe vs internal-only labels per source
- [ ] Access mirroring — can't reveal what the user couldn't open themselves
- [ ] Review log of everything Photon said out loud
- [ ] SSO and audit trail

---

## Known defects (from the `server/app/core/` review)

- [ ] **Deleting a repo leaves its chunks searchable.** `delete_repo`
      (`routers/repos.py:188`) removes only the Postgres row;
      `delete_repo_chunks` (`embedder.py:144`) is never called. Workspace-wide
      `search_code` keeps citing deleted repos. Neo4j nodes leak too.
- [ ] **Real relevance score is discarded.** `embedder.py:127` keeps only
      `hit.payload`; `tools/code.py:21` fakes a score from rank order. No
      threshold is possible, so a code question never comes back empty.
- [ ] **Re-ingest leaves stale chunks.** Chunk ids are position-based, so a file
      that shrinks keeps its old tail chunks.
- [ ] **Chunk overlap and misleading line ranges.** A class and its methods are
      both chunked; non-symbol chunks span line ranges they don't contain.
- [ ] **`find_usages` / `trace_symbol` don't do what they claim** — vector search
      over a phrase, and a file-level import graph, not a call graph.
- [ ] No Qdrant payload index on `repo_id` / `workspace_id`.
- [ ] `vector_search` with neither id set searches every tenant — guarded only by
      callers, not by core.
- [ ] `/api/query`'s no-evidence path tells the LLM to answer from general
      knowledge, contradicting the abstain rule (legacy console route only).
- [ ] `POST /api/agent/ask(/stream)` is still unauthenticated; `workspace_id` is
      client-asserted (documented demo-scope decision).
- [ ] **A source group added later is invisible to every existing call.**
      `Meeting.enabled_sources` freezes the toggles as they stood when the call
      was set up, and a stored list cannot distinguish "the user turned this
      off" from "it did not exist yet" — so a new group is silently off
      forever. Found live when `past_calls` was off for every pre-existing
      meeting; backfilled once in `database.py`, but the next source group hits
      the same wall. The fix is to record what was OFFERED, not just what was
      enabled.

## Cut list — remove so the feature set stops reading as a bluff

- [ ] Drop Datadog, Notion, Linear connectors (nobody in the target personas
      needs them; keep Jira)
- [ ] Drop the learning-path feature
- [ ] Keep the Meridian demo corpus for sales demos only, never in a real
      workspace (already gated off by default)

## Next five, in order

1. [ ] Whisper via a meeting bot — real-time transcript in, private thread out.
       Works on Meet, Teams and Zoom with no output problem to solve.
2. [ ] Suggested answers in that thread when the client asks something.
3. [ ] Real customer record — one CRM or help-desk source replacing the fixtures.
4. [ ] Ticket layer — Photon's work identity, tickets raised from calls.
5. [ ] Calendar add-on and scheduling page, so Photon's own meeting link is easy
       to send for speak mode.
