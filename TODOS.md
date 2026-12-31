# Photon — TODOs

Status of every feature, honestly. Written 2026-09-12.

**Legend:** `[x]` done and verified · `[~]` half done · `[ ]` not started

**Score:** 45 done · 6 half · 30 not started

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
- [x] Summary after each call — questions, answers, sources, what to follow up
- [x] Text-input fallback if audio fails
- [x] Per-call source selection and persona
- [x] Refuses to join a call with no sources connected
- [ ] Google Calendar conferencing add-on (Photon in "Add conferencing")
- [ ] Outlook add-in
- [ ] Scheduling page ("book a support call")
- [ ] Dial-in fallback

## D. Whisper mode (works on any meeting platform)

- [~] Bot joins Meet / Teams / Zoom silently, streams real-time transcript —
      **everything but the vendor account is done**: `POST /sessions/{id}/bot`
      dispatches, `POST /whisper/webhooks/{id}/{secret}` receives, and a
      vendor-shaped transcript was driven end to end into a real cited
      suggestion. Remaining: a key + a public URL (see "Needs you" below)
- [x] Knows who is the client and who is us — `speaker_user_id` on Photon's
      own calls, name-vs-member matching everywhere else
- [x] "Whisper this call" button on the call page
- [x] Private Photon thread per team member, invisible to the client —
      enforced by `user_id` on the row, not by the UI
- [x] Unprompted suggested answers when the client asks something
- [x] Warnings on suggestions — internal-only, mixed sources, low confidence,
      abstained, escalation. *("not on the roadmap" is NOT implemented: it
      needs issue status in the evidence item, which the tool contract
      doesn't carry — see the known defect below)*
- [~] Slack as an alternative whisper surface — written and DMs the member by
      verified email, but **needs the `chat:write` scope**, which the app
      deliberately does not request today (the Slack connection is read-only)
- [ ] Desktop capture — whisper with no bot visible in the client's meeting.
      A vendor bot can never do this (it appears in the participant list by
      definition). Best route is a Chrome extension capturing Meet tab audio
      and POSTing to the same webhook — no native app, nothing else changes
- [x] Threads persist after the call — ending a session stops ingest and
      leaves every thread and message in place

### Whisper — needs you

1. [ ] **A meeting-bot vendor key** (`RECALL_API_KEY`) **and a public URL**
       the vendor can reach (`PUBLIC_BASE_URL` — ngrok is enough). That is
       the only thing between here and whisper working on a real Meet call;
       no code remains. `POST /api/whisper/sessions/{id}/bot` currently
       returns 501 naming exactly this.
2. [ ] **Slack `chat:write`** — re-install the Slack app with the scope
       added. Deliberately a decision, not a silent upgrade: it is the first
       write permission Photon would hold on your Slack, and the connection
       being read-only is a property a reviewer can check today.

### Whisper — next, in value order

1. [ ] **Issue status on connector evidence.** Add `status` to Jira/Linear
       evidence items; that is the one missing input for the "not on the
       roadmap" warning, which is deliberately not faked today.
2. [ ] **SSE instead of 2.5s polling** for the thread. A suggestion arriving
       2.5s late is survivable; during a live objection it is not. The trace
       panel already has the pattern to copy.
3. [ ] **Chrome extension for tab capture** — the realistic answer to "no bot
       visible", and it reuses the whole ingest path unchanged.
4. [ ] **Per-call whisper toggle in the pre-call screen**, so whisper is a
       call setting rather than a button pressed mid-call.
5. [ ] **Suggestion feedback** — mark a suggestion used / wrong, so there is
       ever any data on whether the gate's looseness is right.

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

- [x] ~~**Deleting a repo leaves its chunks searchable.**~~ Fixed — both delete
      routes (`repos.py`, `mock.py`) now call `purge_repo_index()`, which clears
      Qdrant and Neo4j before the Postgres row goes. Ingestion does the same on
      exit if its repo was deleted mid-run. Not covered: chunks orphaned by
      deletes made before this fix, and the clone under `REPOS_STORAGE_PATH`.
- [x] ~~**Real relevance score is discarded.**~~ Fixed — evidence carries the
      search or reranker score.
- [x] ~~**Re-ingest leaves stale chunks.**~~ Fixed — ingest now calls
      `delete_repo_chunks()` before writing, so a re-ingest is authoritative
      rather than additive. Found live: `drillController.ts` held 50 chunks
      with duplicate ranges and one claiming L1-L1315 while holding 72 lines,
      still being cited. Already-embedded ones are rejected at read time by
      `_overclaims_its_range()`.
- [ ] **Chunk overlap and misleading line ranges.** A class and its methods are
      both chunked; non-symbol chunks span line ranges they don't contain.
- [ ] **`find_usages` / `trace_symbol` don't do what they claim** — vector search
      over a phrase, and a file-level import graph, not a call graph.
- [x] ~~No Qdrant payload index on `repo_id` / `workspace_id`.~~ Added.
- [x] ~~`vector_search` with neither id set searches every tenant.~~ It now refuses.
- [x] ~~Logins were signed with a default key from the source.~~ Fixed — the key
      comes from `SECRET_KEY`, and production will not start without one.
- [x] ~~`/api/query`'s no-evidence path answers from general knowledge.~~ Fixed —
      it now says that nothing matched.
- [x] ~~`POST /api/agent/ask(/stream)` is unauthenticated.~~ Fixed — naming a
      workspace or repo needs membership. Guests in a call still ask with the
      call's code. The tools, files, graph, jobs, notes and query routes check too.
- [x] ~~A refused search was reported as "nothing found", and a repo indexed
      while Voyage was refusing lost those files.~~ Fixed — keyword search
      stands in (`app/core/embedding/keyword.py`).
- [ ] **A suggestion cannot say "not on the roadmap".** The evidence item
      (Section 4) carries source_type, locator, snippet and score — but not an
      issue's STATE, so a Jira/Linear hit cannot be distinguished between
      shipped, in progress and rejected. Every other whisper warning is
      derived from the answer contract; this one would have to be inferred
      from prose, and a warning that is itself a guess trains people to
      ignore the label. Needs `status` on connector evidence first.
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

1. [~] Whisper — private thread, suggestions, warnings and persistence all
       done and tested; what remains is a vendor account so a bot can join
       Meet/Teams/Zoom, or a native capture app.
2. [x] Suggested answers in that thread when the client asks something.
3. [ ] Real customer record — one CRM or help-desk source replacing the fixtures.
4. [ ] Ticket layer — Photon's work identity, tickets raised from calls.
5. [ ] Calendar add-on and scheduling page, so Photon's own meeting link is easy
       to send for speak mode.
