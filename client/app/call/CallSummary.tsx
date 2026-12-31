"use client";

import { useEffect, useState } from "react";
import { getCallSummary, type CallSummary as Summary } from "@/lib/api";
import { SOURCE_ICON } from "@/lib/evidence";

type Item = Summary["items"][number];

/** What a call came to: each question, its answer, and the sources it cited. */
export default function CallSummary({ slug, children }: { slug: string; children?: React.ReactNode }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let current = true;
    const load = () =>
      getCallSummary(slug).then(
        (s) => current && setSummary(s),
        (e) => current && setError(e instanceof Error ? e.message : String(e)),
      );
    load();
    // The last answer is saved a moment after it is spoken, so look once more.
    const again = setTimeout(load, 4000);
    return () => {
      current = false;
      clearTimeout(again);
    };
  }, [slug]);

  const copy = async () => {
    await navigator.clipboard.writeText(summary?.markdown ?? "");
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  const download = () => {
    const url = URL.createObjectURL(new Blob([summary?.markdown ?? ""], { type: "text/markdown" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `photon-${slug}.md`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const answered = summary?.items.filter((i) => i.answered) ?? [];
  const open = summary?.items.filter((i) => !i.answered) ?? [];

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-3xl px-6 py-14">
        <p className="text-[11px] tracking-[0.28em] uppercase l-t-muted">Call {slug}</p>
        <h1
          className="mt-4 text-[clamp(30px,4vw,44px)] leading-[1.1]"
          style={{ color: "var(--l-ink)", fontFamily: "var(--font-display)", fontStyle: "italic" }}
        >
          {summary?.title ?? "Call summary"}
        </h1>

        {!summary && (
          <p className="mt-6 text-[15px] l-t-2" role={error ? "alert" : "status"}>
            {error ? `Could not load the summary: ${error}` : "Loading the summary…"}
          </p>
        )}

        {summary && (
          <>
            <p className="mt-4 text-[14px] l-t-2">
              {new Date(summary.started_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}
              {summary.minutes > 0 && ` · ${summary.minutes} min`}
              {summary.people.length > 0 && ` · ${summary.people.join(", ")}`}
            </p>
            {summary.items.length === 0 && (
              <p className="mt-10 text-[15px] leading-relaxed l-t-2">
                No questions were asked out loud on this call. Questions typed in the Ask panel stay
                private, so they are not listed here.
              </p>
            )}
            <Section title="Questions and answers" items={answered} />
            <Section title="To follow up" items={open} />
          </>
        )}

        <div className="mt-12 flex flex-wrap items-center gap-3">
          {children}
          {summary && summary.items.length > 0 && (
            <>
              <button onClick={copy} className="l-btn-ghost">
                {copied ? "Copied" : "Copy"}
              </button>
              <button onClick={download} className="l-btn-ghost">
                Download
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function Section({ title, items }: { title: string; items: Item[] }) {
  if (items.length === 0) return null;
  return (
    <section className="mt-12">
      <h2 className="text-[11px] tracking-[0.24em] uppercase l-t-rust">{title}</h2>
      <ul>
        {items.map((item) => (
          <li
            key={`${item.at}${item.question}`}
            className="border-b py-6"
            style={{ borderColor: "var(--l-rule)" }}
          >
            <p className="text-[17px] leading-snug" style={{ color: "var(--l-ink)" }}>
              {item.question}
            </p>
            <p className="mt-1 text-[12px] l-t-muted">{item.asked_by}</p>
            {item.answer && <p className="mt-3 text-[15px] leading-relaxed l-t-2">{item.answer}</p>}
            {item.sources.length > 0 && (
              <ul className="mt-4 flex flex-wrap gap-2">
                {item.sources.map((s) => (
                  <li
                    key={s.locator}
                    className="max-w-full truncate rounded-full px-3 py-1 font-mono text-[12px] l-t-2"
                    style={{ border: "1px solid var(--l-rule)" }}
                    title={s.locator}
                  >
                    {SOURCE_ICON[s.source_type]} {s.locator}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
