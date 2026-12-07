import { api } from "./client";
import type { ExtractorSpec, PreviewSample } from "./scraper";
import type { Health, JobRun, SourceType } from "./sources";

export type DriftState = "none" | "alerting" | "repair_proposed";
export type DriftSignal = "consecutive_failures" | "parse_rate_drop" | "consecutive_empty";
export type DriftAlertSummary = {
  id: string;
  signal_type: DriftSignal;
  severity: "warning" | "critical";
  status: "open" | "proposal_ready" | "resolved" | "dismissed";
};
export type SpecChange = {
  path: string;
  op: "add" | "replace" | "remove";
  old_value: unknown;
  new_value: unknown;
};
export type DriftAlert = DriftAlertSummary & {
  diagnosis_summary: string | null;
  change_summary: string | null;
  warnings: string[];
  studio_url: string | null;
  proposed_spec: ExtractorSpec | null;
  spec_diff: SpecChange[];
  preview_samples: PreviewSample[];
  proposed_from_version: number | null;
  applied_spec_version: number | null;
  diagnosed_at: string | null;
};
export type DriftHealth = {
  source_id: string;
  source_title: string;
  source_type: SourceType;
  health_status: Health;
  drift_state: DriftState;
  baseline_parse_rate: number | null;
  last_parse_rate: number | null;
  consecutive_failures: number;
  consecutive_empty_runs: number;
  job_runs: JobRun[];
  drift_alert: DriftAlert | null;
  active_spec_version: number | null;
  can_repair: boolean;
};

const sourcePath = (id: string) => "/sources/" + encodeURIComponent(id);

export function driftHealthQuery(userId: string, id: string) {
  return {
    queryKey: ["drift", userId, id] as const,
    queryFn: ({ signal }: { signal: AbortSignal }) => api<DriftHealth>(sourcePath(id) + "/health", { signal }),
    retry: false as const,
  };
}

export type DriftAction =
  | { kind: "diagnose" }
  | { kind: "dismiss"; alert: DriftAlert }
  | { kind: "apply"; alert: DriftAlert };

export function submitDriftAction(id: string, action: DriftAction) {
  const path = sourcePath(id) + "/drift/" + action.kind;
  if (action.kind === "diagnose") return api<DriftAlert>(path, { method: "POST" });
  const body = {
    alert_id: action.alert.id,
    ...(action.kind === "apply" && {
      expected_from_version: action.alert.proposed_from_version,
      expected_diagnosed_at: action.alert.diagnosed_at,
    }),
  };
  return api<DriftAlert>(path, { method: "POST", body });
}

export const driftLink = (id: string) => "/sources?" + new URLSearchParams({ drift: id });

const percent = new Intl.NumberFormat("zh-CN", { style: "percent", maximumFractionDigits: 1 });
export const formatParseRate = (rate: number | null | undefined) => rate == null ? "—" : percent.format(rate);
