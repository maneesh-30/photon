"use client";

import { useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";
import { getToken } from "@/lib/api";

const neverChanges = () => () => {};

/** Client-side route guard.
 *
 * Deliberately NOT Next 16's proxy.ts (renamed from middleware): the token
 * lives in localStorage, which the server cannot read, so a proxy check
 * would have nothing to check. The real protection is server-side anyway —
 * every /api route requires the bearer token and workspace membership
 * (server/tests/test_tenancy.py). This only decides which screen to show.
 */
export default function AuthGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  // The server has no localStorage, so it always renders the blank screen.
  const signedIn = useSyncExternalStore(neverChanges, () => Boolean(getToken()), () => false);

  useEffect(() => {
    if (!getToken()) router.replace("/login");
  }, [router, signedIn]);

  if (!signedIn) return <div className="min-h-screen bg-neutral-950" />;
  return <>{children}</>;
}
