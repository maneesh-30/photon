"use client";

/** Whisper mode.
 *
 * Two panes on purpose. Left is the MEETING — what was actually said, shared,
 * the thing the client can also hear. Right is YOURS — suggestions and your
 * own questions, which the client cannot see and which the server enforces by
 * user_id, not by this component hiding anything.
 *
 * It polls rather than subscribing: there is no room connection here, because
 * the meeting is usually on a platform we have no session with. That is the
 * whole premise of whisper mode.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import AuthGuard from "../AuthGuard";
import {
  addWhisperLine,
  askInWhisperThread,
  createWhisperSession,
  endWhisperSession,
  listWhisperLines,
  listWhisperSessions,
  myWhisperThread,
  whisperMessages,
  type WhisperLine,
  type WhisperMessage,
  type WhisperSession,
} from "../../lib/api";
import { stripCitations } from "../../lib/evidence";

const POLL_MS = 2500;

function Warnings({ items }: { items: WhisperMessage["warnings"] }) {
  if (!items?.length) {
    return (
      <div className="mt-2 text-xs text-emerald-700 dark:text-emerald-400">
        ✅ Safe to say as-is — grounded in client-safe sources.
      </div>
    );
  }
  return (
    <div className="mt-2 space-y-1">
      {items.map((w) => (
        <div key={w.code} className="text-xs text-amber-800 dark:text-amber-300">
          <span className="font-semibold">⚠️ {w.label}</span>
          <span className="opacity-80"> — {w.detail}</span>
        </div>
      ))}
    </div>
  );
}

function Suggestion({ m }: { m: WhisperMessage }) {
  const mine = m.role === "member";
  return (
    <div
      className={`rounded-lg border p-3 text-sm ${
        mine
          ? "ml-8 border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800"
          : "border-indigo-200 bg-indigo-50/60 dark:border-indigo-900 dark:bg-indigo-950/40"
      }`}
    >
      {m.trigger_text && (
        <div className="mb-2 border-l-2 border-slate-300 pl-2 text-xs italic opacity-70 dark:border-slate-600">
          client asked: {m.trigger_text}
        </div>
      )}
      {/* Markers stripped for display — the evidence they point at is
          listed below as its own row, so the bracket is noise here. */}
      <p className="whitespace-pre-wrap">{stripCitations(m.text)}</p>
      {!mine && <Warnings items={m.warnings} />}
      {!mine && m.evidence?.length ? (
        <div className="mt-2 flex flex-wrap gap-1">
          {m.evidence.slice(0, 6).map((e) => (
            <span
              key={e.id}
              title={e.snippet?.slice(0, 300)}
              className="rounded bg-white px-1.5 py-0.5 text-[10px] text-slate-600 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-700"
            >
              {e.source_type} · {e.locator.slice(0, 40)}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function WhisperPage() {
  const [sessions, setSessions] = useState<WhisperSession[]>([]);
  const [active, setActive] = useState<WhisperSession | null>(null);
  const [lines, setLines] = useState<WhisperLine[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<WhisperMessage[]>([]);
  const [title, setTitle] = useState("");
  const [draft, setDraft] = useState("");
  const [heard, setHeard] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await listWhisperSessions());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refreshSessions();
  }, [refreshSessions]);


  const open = useCallback(async (s: WhisperSession) => {
    setActive(s);
    setError(null);
    const thread = await myWhisperThread(s.id);
    setThreadId(thread.id);
    setLines(await listWhisperLines(s.id));
    setMessages(await whisperMessages(thread.id));
  }, []);

  // ?session=<id> — how the call page's "whisper" button lands you straight
  // in the right thread rather than on a list you then have to read.
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current || !sessions.length) return;
    const wanted = new URLSearchParams(window.location.search).get("session");
    if (!wanted) return;
    const found = sessions.find((s) => s.id === wanted);
    if (found) {
      opened.current = true;
      void open(found);
    }
  }, [sessions, open]);

  // Poll while a session is open. Suggestions arrive because the CLIENT
  // spoke, not because this tab did anything, so there is nothing to react
  // to locally.
  useEffect(() => {
    if (!active || !threadId) return;
    const t = setInterval(async () => {
      try {
        const [l, m] = await Promise.all([listWhisperLines(active.id), whisperMessages(threadId)]);
        setLines(l);
        setMessages(m);
      } catch {
        /* a dropped poll is not worth surfacing — the next one will tell us */
      }
    }, POLL_MS);
    return () => clearInterval(t);
  }, [active, threadId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const create = async () => {
    setBusy(true);
    try {
      const s = await createWhisperSession({ title: title.trim() || "Untitled meeting" });
      setTitle("");
      await refreshSessions();
      await open(s);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const ask = async () => {
    if (!draft.trim() || !threadId) return;
    const question = draft.trim();
    setDraft("");
    setBusy(true);
    try {
      await askInWhisperThread(threadId, question);
      setMessages(await whisperMessages(threadId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  /** Paste what the client said. This is the manual stand-in for a capture
   *  source — the same endpoint a meeting bot or a desktop capture posts to,
   *  which is what makes whisper testable with no vendor at all. */
  const feed = async (isClient: boolean) => {
    if (!heard.trim() || !active) return;
    const text = heard.trim();
    setHeard("");
    try {
      await addWhisperLine(active.id, {
        speaker_name: isClient ? "Client" : "Us",
        text,
        is_client: isClient,
      });
      setLines(await listWhisperLines(active.id));
      if (threadId) setMessages(await whisperMessages(threadId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="mx-auto max-w-6xl p-6">
      <header className="mb-5">
        <h1 className="text-xl font-semibold">Whisper</h1>
        <p className="text-sm opacity-70">
          Photon listens to a meeting and answers only to you. The client sees nothing.
        </p>
      </header>

      {error && (
        <div className="mb-4 rounded border border-red-300 bg-red-50 p-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          {error}
        </div>
      )}

      {!active ? (
        <div className="space-y-4">
          <div className="flex gap-2">
            <input
              className="flex-1 rounded border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              placeholder="Meeting name (e.g. Acme renewal call)"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && void create()}
            />
            <button
              onClick={() => void create()}
              disabled={busy}
              className="rounded bg-indigo-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              Start whispering
            </button>
          </div>
          <ul className="divide-y rounded border dark:divide-slate-800 dark:border-slate-800">
            {sessions.map((s) => (
              <li key={s.id}>
                <button
                  onClick={() => void open(s)}
                  className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  <span>
                    {s.title || "Untitled"}{" "}
                    <span className="opacity-60">· {s.line_count} lines</span>
                  </span>
                  <span className={s.status === "live" ? "text-emerald-600" : "opacity-50"}>
                    {s.status}
                  </span>
                </button>
              </li>
            ))}
            {!sessions.length && (
              <li className="px-3 py-6 text-center text-sm opacity-60">
                No whisper sessions yet.
              </li>
            )}
          </ul>
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <section className="flex h-[70vh] flex-col rounded border dark:border-slate-800">
            <div className="flex items-center justify-between border-b px-3 py-2 text-sm dark:border-slate-800">
              <span className="font-medium">In the meeting</span>
              <div className="flex items-center gap-2">
                <button onClick={() => setActive(null)} className="text-xs underline opacity-70">
                  back
                </button>
                {active.status === "live" && (
                  <button
                    onClick={async () => {
                      await endWhisperSession(active.id);
                      await refreshSessions();
                      setActive({ ...active, status: "ended" });
                    }}
                    className="text-xs underline opacity-70"
                  >
                    end
                  </button>
                )}
              </div>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto p-3 text-sm">
              {lines.map((l) => (
                <div key={l.id} className={l.is_client ? "" : "opacity-60"}>
                  <span className={l.is_client ? "font-medium text-indigo-700 dark:text-indigo-300" : "font-medium"}>
                    {l.speaker_name}:
                  </span>{" "}
                  {l.text}
                </div>
              ))}
              {!lines.length && (
                <p className="opacity-60">
                  Nothing captured yet. Paste what you hear below — a meeting bot or a desktop
                  capture posts to the same endpoint.
                </p>
              )}
            </div>
            {active.status === "live" && (
              <div className="flex gap-2 border-t p-2 dark:border-slate-800">
                <input
                  className="flex-1 rounded border px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
                  placeholder="What was just said…"
                  value={heard}
                  onChange={(e) => setHeard(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && void feed(true)}
                />
                <button onClick={() => void feed(true)} className="rounded bg-indigo-600 px-2 py-1 text-xs text-white">
                  client
                </button>
                <button onClick={() => void feed(false)} className="rounded border px-2 py-1 text-xs dark:border-slate-700">
                  us
                </button>
              </div>
            )}
          </section>

          <section className="flex h-[70vh] flex-col rounded border border-indigo-200 dark:border-indigo-900">
            <div className="border-b border-indigo-200 px-3 py-2 text-sm font-medium dark:border-indigo-900">
              Your private thread
              <span className="ml-2 text-xs font-normal opacity-60">only you can see this</span>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-3">
              {messages.map((m) => (
                <Suggestion key={m.id} m={m} />
              ))}
              {!messages.length && (
                <p className="text-sm opacity-60">
                  Suggestions appear here when the client asks something. You can also ask Photon
                  anything privately.
                </p>
              )}
              <div ref={bottom} />
            </div>
            <div className="flex gap-2 border-t border-indigo-200 p-2 dark:border-indigo-900">
              <input
                className="flex-1 rounded border px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
                placeholder="Ask Photon privately…"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && void ask()}
              />
              <button
                onClick={() => void ask()}
                disabled={busy}
                className="rounded bg-indigo-600 px-3 py-1 text-sm text-white disabled:opacity-50"
              >
                {busy ? "…" : "Ask"}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}

export default function Page() {
  return (
    <AuthGuard>
      <WhisperPage />
    </AuthGuard>
  );
}
