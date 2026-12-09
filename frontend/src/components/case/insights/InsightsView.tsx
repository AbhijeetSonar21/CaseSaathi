"use client";

import * as React from "react";
import { Lightbulb, Loader2, RefreshCw } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { Badge, Button, EmptyState, Notice, Skeleton, SkeletonText } from "@/components/ui";
import { cn, formatDateTime } from "@/lib/utils";
import { SectionActions } from "../SectionActions";
import { useCase } from "../CaseContext";
import { Observations } from "./Observations";
import { RelatedMatters } from "./RelatedMatters";
import { ResearchPanel } from "./ResearchPanel";
import { Steps } from "./Steps";
import { STAGES, useAnalysis, useRelated, useStage } from "./useInsights";
import { defaultPermissions } from "./types";

function Group({
  id,
  title,
  count,
  description,
  children,
}: {
  id: string;
  title: string;
  count?: number;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section aria-labelledby={id}>
      <div className="mb-3">
        <h3 id={id} className="flex items-baseline gap-2 text-md font-semibold text-fg">
          {title}
          {typeof count === "number" && count > 0 && <span className="tnum text-sm font-normal text-fg-subtle">{count}</span>}
        </h3>
        {description && <p className="mt-0.5 text-sm text-fg-subtle">{description}</p>}
      </div>
      {children}
    </section>
  );
}

function Preparing({ stage }: { stage: number }) {
  return (
    <div className="space-y-5" aria-busy>
      <p className="flex items-center gap-2.5 text-sm font-medium text-fg" role="status" aria-live="polite">
        <Loader2 className="size-4 animate-spin text-primary" aria-hidden />
        {STAGES[stage]}
      </p>
      <div className="space-y-4" aria-hidden>
        <div className="space-y-2">
          <Skeleton className="h-4 w-48" />
          <SkeletonText lines={2} />
        </div>
        <div className="space-y-2">
          <Skeleton className="h-4 w-56" />
          <SkeletonText lines={2} />
        </div>
        <div className="space-y-2">
          <Skeleton className="h-4 w-40" />
          <SkeletonText lines={2} />
        </div>
      </div>
    </div>
  );
}

export default function InsightsView() {
  const { caseId } = useCase();
  const { user } = useAuth();
  const { data, error, isLoading, preparing, prepareError, prepare, reload } = useAnalysis(caseId);

  const perms = data?.permissions ?? defaultPermissions(user?.role);
  const related = useRelated(caseId, perms.related);
  const stage = useStage(preparing);

  const prepared = !!data?.generated_at;
  const hasContent = prepared && (data!.observations.length > 0 || data!.recommendations.length > 0 || !!data!.summary);

  return (
    <div className="space-y-10">
      {prepared && (
        <SectionActions>
          <Button variant={data?.stale ? "primary" : "secondary"} onClick={() => void prepare()} disabled={preparing}>
            {preparing ? <Loader2 className="animate-spin" /> : <RefreshCw />}
            {preparing ? "Preparing…" : "Refresh"}
          </Button>
        </SectionActions>
      )}

      {/* ---- the analysis of this matter ---- */}
      {isLoading && !data ? (
        <div className="space-y-4" aria-hidden>
          <Skeleton className="h-4 w-64" />
          <SkeletonText lines={4} />
        </div>
      ) : error && !data ? (
        <Notice tone="danger" title="Couldn't load the insights" action={<Button size="sm" variant="secondary" onClick={() => void reload()}>Try again</Button>}>
          {error.message}
        </Notice>
      ) : (
        <>
          {prepareError && !preparing && (
            <Notice tone="danger" title="Couldn't prepare the insights" action={<Button size="sm" variant="secondary" onClick={() => void prepare()}>Try again</Button>}>
              {prepareError}
            </Notice>
          )}

          {preparing && !prepared ? (
            <Preparing stage={stage} />
          ) : !prepared ? (
            <EmptyState
              compact
              icon={<Lightbulb />}
              title="Insights aren't prepared yet"
              description={
                perms.analysis
                  ? "CaseSaathi reads the whole file for what doesn't add up, what is missing, and what to do before the next hearing."
                  : "CaseSaathi reads the whole file and lists what to do next, tied to the dates that matter."
              }
              action={
                <Button variant="primary" onClick={() => void prepare()}>
                  <Lightbulb /> Prepare insights
                </Button>
              }
            />
          ) : (
            <div className="space-y-10" aria-busy={preparing || undefined}>
              {preparing && (
                <p className="flex items-center gap-2.5 text-sm font-medium text-fg" role="status" aria-live="polite">
                  <Loader2 className="size-4 animate-spin text-primary" aria-hidden />
                  {STAGES[stage]}
                </p>
              )}
              <div className={cn("space-y-2", preparing && "opacity-60")}>
                <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-subtle">
                  <span>Prepared {formatDateTime(data!.generated_at)}</span>
                  {data!.sample && (
                    <Badge tone="warning" size="sm">
                      Sample insights (Demo Mode)
                    </Badge>
                  )}
                  <span>{data!.ai_label || "AI-assisted · Advocate to verify"}</span>
                </p>
                {data!.summary && <p className="max-w-[72ch] text-base leading-relaxed text-fg">{data!.summary}</p>}
                {data!.stale && !preparing && <p className="text-sm text-warning">The case has changed since this was prepared.</p>}
              </div>

              {!hasContent && <p className="text-sm text-fg-subtle">Nothing to flag from the records as they are today.</p>}

              <div className={cn("space-y-10", preparing && "opacity-60")}>
              {perms.analysis && (
                <Group id="ins-stands-out" title="What stands out" count={data!.observations.length} description="Things an experienced advocate would notice reading between the lines. Each rests on this matter's own records.">
                  <Observations items={data!.observations} />
                </Group>
              )}

              {perms.steps && (
                <Group id="ins-next-steps" title="Next steps" count={data!.recommendations.length} description="Tied to the dates that matter, each with the reason and where it comes from.">
                  <Steps items={data!.recommendations} />
                </Group>
              )}
              </div>
            </div>
          )}
        </>
      )}

      {/* ---- past matters (independent of the analysis) ---- */}
      {perms.related && (
        <Group
          id="ins-related"
          title="From your other matters"
          count={related.data?.matters.length}
          description="Matters of yours that look alike, and what may carry over. Only matters you are on."
        >
          <RelatedMatters data={related.data} loading={related.isLoading} />
        </Group>
      )}

      {/* ---- the web, only when asked ---- */}
      {perms.research && (
        <Group id="ins-research" title="Research on the web" description="Reported judgments and public sources for this matter. Nothing is searched until you ask.">
          <ResearchPanel caseId={caseId} />
        </Group>
      )}
    </div>
  );
}
