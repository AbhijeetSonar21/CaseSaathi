"use client";

import * as React from "react";
import { UserMinus, UserPlus, Users } from "lucide-react";
import { apiFetch, errorMessage } from "@/lib/api";
import { invalidate, useApi } from "@/lib/data";
import { roleLabel } from "@/lib/recent";
import type { CaseParticipantInfo } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { useAuth } from "@/context/AuthContext";
import {
  Avatar,
  Badge,
  Button,
  EmptyState,
  Field,
  Notice,
  Select,
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  Skeleton,
  Tooltip,
  toast,
} from "@/components/ui";
import { TeamMemberDialog } from "@/components/cases/TeamMemberDialog";
import { caseRoleLabel } from "@/components/cases/caseUtils";
import { useCase } from "./CaseContext";

interface FirmUser {
  id: string;
  full_name: string;
  role: string;
  email?: string;
}

/** Some responses carry when each person joined the case. */
type Member = CaseParticipantInfo & { added_at?: string | null; created_at?: string | null };

function roleForNewMember(userRole: string) {
  return userRole === "paralegal" ? "paralegal" : "assisting_advocate";
}

/** Who is on this case, and (for senior advocates) who else should be. */
export default function CaseTeamSheet({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { data, caseId, can, isTrashed, refreshAll } = useCase();
  const { user } = useAuth();
  const members = (data?.participants ?? []) as Member[];
  const [pick, setPick] = React.useState<string>("");
  const [adding, setAdding] = React.useState(false);
  const [removingId, setRemovingId] = React.useState<string | null>(null);
  const [inviteOpen, setInviteOpen] = React.useState(false);

  const manage = can.manageTeam && !isTrashed;
  const { data: firm, isLoading: firmLoading, error: firmError, mutate: reloadFirm } = useApi<FirmUser[]>(open && manage ? "/api/auth/users" : null);
  const onCase = new Set(members.map((m) => m.user_id));
  const candidates = (firm ?? []).filter((u) => !onCase.has(u.id));

  const refresh = async () => {
    await Promise.all([refreshAll(), invalidate("/api/cases")]);
  };

  const add = async () => {
    const person = candidates.find((u) => u.id === pick);
    if (!person) return;
    setAdding(true);
    try {
      await apiFetch(`/api/cases/${caseId}/participants`, {
        method: "POST",
        body: JSON.stringify({ user_id: person.id, role: roleForNewMember(person.role) }),
      });
      await refresh();
      setPick("");
      toast.success(`${person.full_name} added to the case`, { description: "They can now open it and see its records." });
    } catch (err) {
      toast.error("Couldn't add them to the case", { description: errorMessage(err) });
    } finally {
      setAdding(false);
    }
  };

  const remove = async (m: Member) => {
    setRemovingId(m.user_id);
    try {
      await apiFetch(`/api/cases/${caseId}/participants/${m.user_id}`, { method: "DELETE" });
      await refresh();
      toast.success(`${m.full_name} removed from the case`, {
        description: "They no longer have access to it.",
        action: {
          label: "Undo",
          onClick: () => {
            apiFetch(`/api/cases/${caseId}/participants`, { method: "POST", body: JSON.stringify({ user_id: m.user_id, role: m.role }) })
              .then(refresh)
              .then(() => toast.success(`${m.full_name} is back on the case`))
              .catch((err) => toast.error("Couldn't undo", { description: errorMessage(err) }));
          },
        },
      });
    } catch (err) {
      toast.error("Couldn't remove them", { description: errorMessage(err) });
    } finally {
      setRemovingId(null);
    }
  };

  return (
    <>
      <Sheet open={open} onOpenChange={onOpenChange}>
        <SheetContent size="md">
          <SheetHeader
            icon={<Users />}
            title="Case team"
            description={data ? `${data.case_number} · people who can open this case` : "People who can open this case"}
          />
          <SheetBody className="space-y-6">
            {!data ? (
              <div className="space-y-3">
                {Array.from({ length: 3 }).map((_, i) => (
                  <Skeleton key={i} className="h-12" />
                ))}
              </div>
            ) : members.length === 0 ? (
              <EmptyState compact icon={<Users />} title="No one on this case yet" />
            ) : (
              <ul className="divide-y divide-border rounded-xl border border-border bg-surface" aria-label="Case team">
                {members.map((m) => {
                  const isYou = m.user_id === user?.id;
                  const joined = m.added_at || m.created_at;
                  return (
                    <li key={m.id || m.user_id} className="flex items-center gap-3 px-4 py-3">
                      <Avatar name={m.full_name} size="md" />
                      <div className="min-w-0 flex-1">
                        <p className="flex items-center gap-2 truncate text-sm font-medium text-fg">
                          {m.full_name}
                          {isYou && <Badge size="sm">You</Badge>}
                        </p>
                        <p className="truncate text-xs text-fg-subtle">
                          {caseRoleLabel(m.role)}
                          {m.user_role && roleLabel(m.user_role) !== caseRoleLabel(m.role) ? ` · ${roleLabel(m.user_role)}` : ""}
                          {joined ? ` · Added ${formatDate(joined)}` : ""}
                        </p>
                      </div>
                      {manage && !isYou && (
                        <Tooltip content={`Remove ${m.full_name} from this case`}>
                          <Button
                            variant="danger-ghost"
                            size="icon-sm"
                            aria-label={`Remove ${m.full_name} from this case`}
                            loading={removingId === m.user_id}
                            disabled={removingId !== null}
                            onClick={() => void remove(m)}
                          >
                            <UserMinus />
                          </Button>
                        </Tooltip>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}

            {manage ? (
              <section aria-labelledby="add-to-team" className="space-y-3 rounded-xl border border-border bg-surface-muted p-4">
                <h3 id="add-to-team" className="text-sm font-semibold text-fg">
                  Add someone to this case
                </h3>
                {firmError ? (
                  <Notice tone="danger" action={<Button variant="secondary" size="sm" onClick={() => void reloadFirm()}>Try again</Button>}>
                    {errorMessage(firmError)}
                  </Notice>
                ) : (
                  <Field label="Team member" htmlFor="team-pick" hint={!firmLoading && candidates.length === 0 ? "Everyone in your firm is already on this case." : undefined}>
                    <Select
                      id="team-pick"
                      value={pick}
                      onValueChange={setPick}
                      placeholder={firmLoading ? "Loading people…" : candidates.length ? "Choose a person" : "No one left to add"}
                      disabled={firmLoading || candidates.length === 0}
                      options={candidates.map((u) => ({ value: u.id, label: `${u.full_name} · ${roleLabel(u.role)}` }))}
                      aria-label="Team member to add"
                    />
                  </Field>
                )}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Button variant="link" size="sm" onClick={() => setInviteOpen(true)}>
                    <UserPlus className="size-3.5" /> Not in the list? Create a sign-in
                  </Button>
                  <Button variant="primary" size="sm" onClick={() => void add()} loading={adding} disabled={!pick}>
                    Add to case
                  </Button>
                </div>
              </section>
            ) : (
              <Notice tone="neutral">
                {isTrashed ? "This case is in the trash, so its team can't be changed." : "Only a senior advocate can add or remove people on a case."}
              </Notice>
            )}
          </SheetBody>
          <SheetFooter>
            <Button variant="secondary" onClick={() => onOpenChange(false)}>
              Done
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
      {manage && (
        <TeamMemberDialog
          open={inviteOpen}
          onOpenChange={setInviteOpen}
          defaultCaseId={caseId}
          cases={data ? [{ id: caseId, case_number: data.case_number, title: data.title }] : []}
          onCreated={() => void refresh()}
        />
      )}
    </>
  );
}
