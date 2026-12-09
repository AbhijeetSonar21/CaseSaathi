"use client";

import * as React from "react";
import { useAuth } from "@/context/AuthContext";
import { useApi } from "@/lib/data";
import { todayIST } from "@/components/cases/caseUtils";
import { waitingCount, type HomeData } from "@/components/cases/homeTypes";
import { isUnconfirmedSuggestion, type AllTask } from "@/components/cases/types";

export interface NavCounts {
  /** Things waiting for this person on the Today page (decisions for a senior, handovers and drafts for a junior). */
  today: number;
  /** Tasks past their date (a senior sees the whole team's, everyone else their own). */
  overdue: number;
}

/** Small numbers for the sidebar, from the same requests the Today page makes (shared cache, refreshed on focus). */
export function useNavCounts(): NavCounts {
  const { user } = useAuth();
  const home = useApi<HomeData>(user ? "/api/home" : null, { revalidateOnFocus: true, refreshInterval: 60_000 });
  const tasks = useApi<AllTask[]>(user ? "/api/tasks" : null, { revalidateOnFocus: true });
  return React.useMemo(() => {
    if (!user) return { today: 0, overdue: 0 };
    const today = todayIST();
    const list = tasks.data ?? [];
    const overdue = list.filter(
      (t) => t.status !== "completed" && !isUnconfirmedSuggestion(t) && t.due_date && t.due_date < today && (user.role === "senior_advocate" || !t.assigned_to || t.assigned_to === user.id),
    ).length;
    const n = waitingCount(user.role, home.data, list.some(isUnconfirmedSuggestion));
    return { today: n, overdue };
  }, [user, home.data, tasks.data]);
}
