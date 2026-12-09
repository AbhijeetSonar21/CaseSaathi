"use client";

import { Suspense, useEffect } from "react";
import { useParams, useRouter } from "next/navigation";
import AppShell from "@/components/AppShell";
import { CaseWorkspace } from "@/components/case/CaseWorkspace";
import { useAuth } from "@/context/AuthContext";
import { LoadingBlock } from "@/components/ui";

function CasePage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(`/cases/${params.id}`)}`);
  }, [loading, user, router, params.id]);

  if (loading || !user) return <LoadingBlock label="Opening case…" className="min-h-screen" />;

  return (
    <AppShell flush>
      <CaseWorkspace caseId={params.id} />
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<LoadingBlock label="Opening case…" className="min-h-screen" />}>
      <CasePage />
    </Suspense>
  );
}
