"use client";

import { Suspense, useEffect } from "react";
import { useRouter } from "next/navigation";
import AppShell from "@/components/AppShell";
import { LoadingBlock } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { AuditView } from "./_components/AuditView";

function AuditPage() {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent("/audit")}`);
  }, [loading, user, router]);

  if (loading || !user) return <LoadingBlock label="Opening the audit trail…" className="min-h-screen" />;

  return (
    <AppShell>
      <AuditView />
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<LoadingBlock label="Opening the audit trail…" className="min-h-screen" />}>
      <AuditPage />
    </Suspense>
  );
}
