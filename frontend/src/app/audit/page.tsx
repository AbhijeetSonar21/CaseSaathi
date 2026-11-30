"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { FileClock } from "lucide-react";
import AppShell from "@/components/AppShell";
import { useAuth } from "@/context/AuthContext";
import { apiFetch } from "@/lib/api";
import { AuditLogItem } from "@/lib/types";

export default function AuditPage() {
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!authLoading && !user) {
      router.replace("/login");
      return;
    }
    if (user) {
      apiFetch<AuditLogItem[]>("/api/audit")
        .then(setLogs)
        .finally(() => setLoading(false));
    }
  }, [authLoading, user, router]);

  if (authLoading || !user) return null;

  return (
    <AppShell>
      <div className="space-y-4">
        <div className="flex items-center gap-2.5">
          <FileClock className="h-6 w-6 text-navy-900" />
          <div>
            <h1 className="text-2xl font-extrabold text-slate-900">Audit Trail</h1>
            <p className="text-sm text-slate-600">
              Immutable log of case views, audio playbacks, fact verifications,
              handovers, and permission changes.
            </p>
          </div>
        </div>

        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          {loading ? (
            <div className="p-8 text-center text-sm text-slate-500">
              Loading audit trail...
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-100 text-xs font-bold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Timestamp</th>
                    <th className="px-4 py-3">Actor</th>
                    <th className="px-4 py-3">Action</th>
                    <th className="px-4 py-3">Details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {logs.map((entry) => (
                    <tr key={entry.id} className="hover:bg-slate-50">
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                        {entry.created_at
                          ? new Date(entry.created_at).toLocaleString("en-IN")
                          : "—"}
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-semibold text-slate-900">
                          {entry.user_name}
                        </div>
                        <div className="text-xs text-slate-500">
                          {entry.user_role.replace("_", " ")}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span className="rounded-lg bg-navy-900/10 px-2.5 py-1 text-xs font-bold text-navy-900">
                          {entry.action}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-600">
                        {JSON.stringify(entry.details)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}
