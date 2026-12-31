"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { listSpokenMeetings, type Meeting } from "@/lib/api";

const SHOWN = 5;

/** The latest calls where something was said, each linking to its summary. */
export default function RecentCalls() {
  const [calls, setCalls] = useState<Meeting[]>([]);

  useEffect(() => {
    listSpokenMeetings().then(setCalls, () => {
      /* the rest of the dashboard already reports an unreachable server */
    });
  }, []);

  if (calls.length === 0) return null;

  return (
    <section className="mt-20">
      <h2 className="text-[11px] tracking-[0.24em] uppercase l-t-muted">Recent calls</h2>
      <ul className="mt-6">
        {calls.slice(0, SHOWN).map((call) => (
          <li key={call.id} className="border-b" style={{ borderColor: "var(--l-rule)" }}>
            <Link
              href={`/call/${call.slug}/summary`}
              className="flex items-baseline justify-between gap-6 py-5 transition-opacity hover:opacity-70"
            >
              <span className="min-w-0 truncate text-[15px]" style={{ color: "var(--l-ink)" }}>
                {call.title || call.slug}
              </span>
              <span className="shrink-0 text-[13px] l-t-muted">
                {new Date(`${call.created_at}Z`).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
