"use client";

import { use } from "react";
import Link from "next/link";
import AuthGuard from "../../../AuthGuard";
import CallSummary from "../../CallSummary";

/** The summary of an earlier call, opened from the dashboard. */
export default function SummaryPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  return (
    <AuthGuard>
      <main className="l-landing flex min-h-dvh flex-col">
        <CallSummary slug={slug}>
          <Link href="/dashboard" className="l-btn">
            Dashboard
          </Link>
        </CallSummary>
      </main>
    </AuthGuard>
  );
}
