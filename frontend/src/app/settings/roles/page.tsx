"use client";

import { Suspense, useEffect } from "react";
import { useRouter } from "next/navigation";
import AppShell from "@/components/AppShell";
import { LoadingBlock } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { RolesView } from "@/components/settings/RolesView";

function RolesPage() {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent("/settings/roles")}`);
  }, [loading, user, router]);

  if (loading || !user) return <LoadingBlock label="Opening Team & roles…" className="min-h-screen" />;

  return (
    <AppShell>
      <RolesView />
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<LoadingBlock label="Opening Team & roles…" className="min-h-screen" />}>
      <RolesPage />
    </Suspense>
  );
}
