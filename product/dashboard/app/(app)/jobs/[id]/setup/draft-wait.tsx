"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** Refresh the page every 4 seconds while the AI drafts the rubric. */
export function DraftWait() {
  const router = useRouter();
  useEffect(() => {
    const t = setInterval(() => router.refresh(), 4000);
    return () => clearInterval(t);
  }, [router]);
  return null;
}
