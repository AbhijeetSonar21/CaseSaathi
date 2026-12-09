"use client";

import { Suspense, useEffect } from "react";
import { useRouter } from "next/navigation";
import AppShell from "@/components/AppShell";
import { LoadingBlock } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { TemplatesView } from "./_components/TemplatesView";

function TemplatesPage() {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent("/templates")}`);
  }, [loading, user, router]);

  if (loading || !user) return <LoadingBlock label="Opening court formats…" className="min-h-screen" />;

  return (
    <AppShell>
      <TemplatesView />
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<LoadingBlock label="Opening court formats…" className="min-h-screen" />}>
      <TemplatesPage />
    </Suspense>
  );
}
