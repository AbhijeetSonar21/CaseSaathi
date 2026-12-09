"use client";

import { Suspense, useCallback, useEffect } from "react";
import { useRouter } from "next/navigation";
import AppShell from "@/components/AppShell";
import { CasesHome } from "@/components/cases/CasesHome";
import { invalidateCaseIndex } from "@/components/shell/CommandPalette";
import { LoadingBlock } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { invalidate } from "@/lib/data";

function CasesPage() {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  // A task added from the top bar changes the counts and the "This week" panel on this page.
  const onTaskCreated = useCallback(() => {
    invalidateCaseIndex();
    void invalidate("/api/cases", "/api/tasks");
  }, []);

  if (loading || !user) return <LoadingBlock label="Opening your cases…" className="min-h-screen" />;

  return (
    <AppShell onTaskCreatedFromVoice={onTaskCreated}>
      <CasesHome />
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<LoadingBlock label="Opening your cases…" className="min-h-screen" />}>
      <CasesPage />
    </Suspense>
  );
}
