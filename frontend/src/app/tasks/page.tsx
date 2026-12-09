"use client";

import { Suspense, useCallback, useEffect } from "react";
import { useRouter } from "next/navigation";
import AppShell from "@/components/AppShell";
import { LoadingBlock } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { invalidate } from "@/lib/data";
import { TasksView } from "./_components/TasksView";

function TasksPage() {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent("/tasks")}`);
  }, [loading, user, router]);

  // A task added from the top bar belongs on this list straight away.
  const onTaskCreated = useCallback(() => {
    void invalidate("/api/tasks", "/api/cases");
  }, []);

  if (loading || !user) return <LoadingBlock label="Opening your tasks…" className="min-h-screen" />;

  return (
    <AppShell onTaskCreatedFromVoice={onTaskCreated}>
      <TasksView />
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<LoadingBlock label="Opening your tasks…" className="min-h-screen" />}>
      <TasksPage />
    </Suspense>
  );
}
