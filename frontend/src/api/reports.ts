import type { Article, ArticleFilters } from "./reader";
import { api, ApiError, requireOk } from "./client";
import type { Page } from "./sources";

export type Basket = {
  items: { id: string; article: Article; added_at: string }[];
  limit: number;
};
export type TemplateFields = {
  name: string;
  description: string;
  system_prompt: string;
  user_prompt_template: string;
  output_structure_hint: string | null;
  default_language: string;
  model_tier: "reasoning" | "light";
};
export type TemplateVisibility = "system" | "shared" | "private";
export type EditableTemplate = TemplateFields & { visibility: Exclude<TemplateVisibility, "system"> };
export type Template = TemplateFields & {
  id: string;
  is_system: boolean;
  slug: string | null;
  visibility: TemplateVisibility;
  owner_user_id: string | null;
  owner_display_name: string | null;
  can_edit: boolean;
  forked_from_id: string | null;
};
export type ReportStatus = "pending" | "streaming" | "completed" | "failed" | "cancelled";
export type Strategy = "direct" | "map_reduce";
export type Citation = {
  article_id: string | null;
  title: string;
  title_translated: string | null;
  source_name: string;
  original_url: string;
  published_at: string | null;
  one_liner: string | null;
  key_points: string[];
};
export type Citations = Record<string, Citation>;
export type ReportSummary = {
  id: string;
  title: string;
  template_name: string;
  status: ReportStatus;
  generation_attempt: number;
  synthesis_strategy: Strategy;
  article_count: number;
  created_at: string;
  completed_at: string | null;
  schedule_id?: string | null;
  trigger_mode?: "manual" | "scheduled" | "schedule_manual" | "api" | "mcp";
};
export type Report = ReportSummary & {
  template_id: string | null;
  template_snapshot: TemplateFields;
  extra_instructions: string | null;
  filter_snapshot: ArticleFilters;
  content_markdown: string;
  citations: Citations;
  model_used: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  invalid_citations_stripped: number;
  error_code: string | null;
  error_message: string | null;
};
export type CreateReport = {
  title?: string;
  template_id?: string;
  extra_instructions?: string;
  filter_snapshot?: ArticleFilters;
  clear_basket_after: boolean;
};
export type ReportAttempt = Pick<Report, "id" | "generation_attempt">;
export type ReportCreated = Pick<Report, "id" | "status" | "generation_attempt" | "synthesis_strategy" | "citations">;
export type Progress = {
  stage: "queue" | "direct" | "map" | "reduce";
  message: string;
  completed_batches?: number;
  total_batches?: number;
};
type Events = {
  meta: { report_id: string; generation_attempt: number; status: ReportStatus; article_count: number; synthesis_strategy: Strategy; citations: Citations };
  progress: Progress;
  delta: { text: string };
  done: Pick<Report, "prompt_tokens" | "completion_tokens" | "invalid_citations_stripped" | "content_markdown">;
  error: { code: string; message: string };
};
export type ReportEvent = { [K in keyof Events]: { type: K; data: Events[K] } }[keyof Events];

const reportOrigins = { scheduled: "定时简报", schedule_manual: "计划试跑", api: "API 成稿", mcp: "MCP 成稿" };

export const reportOrigin = (trigger: ReportSummary["trigger_mode"]) =>
  trigger && trigger !== "manual" ? reportOrigins[trigger] : null;

export const basketKey = (userId: string) => ["basket", userId] as const;
export const reportsKey = (userId: string) => ["reports", userId] as const;
export const templateKey = (userId: string) => ["report-templates", userId] as const;

export const templateQuery = (userId: string) => ({
  queryKey: templateKey(userId),
  queryFn: ({ signal }: { signal: AbortSignal }) => api<Template[]>("/report-templates", { signal }),
  networkMode: "always" as const,
  retry: false as const,
});

export const reportQuery = (userId: string, reportId: string) => ({
  queryKey: [...reportsKey(userId), "detail", reportId] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) => api<Report>("/reports/" + reportId, { signal }),
  retry: false as const,
});

export const historyQuery = (userId: string, page: number, size: number) => ({
  queryKey: [...reportsKey(userId), "history", page, size] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api<Page<ReportSummary>>("/reports?page=" + page + "&page_size=" + size, { signal }),
  retry: false as const,
});

export const downloadHref = (id: string) => "/api/v1/reports/" + id + "/export?format=markdown";

export const retryReport = ({ id, generation_attempt }: ReportAttempt) =>
  api<ReportCreated>("/reports/" + id + "/retry", { method: "POST", body: { generation_attempt } });

export const cancelReport = ({ id, generation_attempt }: ReportAttempt) =>
  api("/reports/" + id + "/cancel?generation_attempt=" + generation_attempt, { method: "POST" });

export const canRetryReport = (status: string) => status === "failed" || status === "cancelled";
export const isReportActive = (status?: ReportStatus) => status === "pending" || status === "streaming";

function parseEvent(frame: string): ReportEvent | undefined {
  let type = "";
  const data = [];
  for (const line of frame.split(/\r?\n/)) {
    if (line.startsWith("event:")) type = line.slice(6).trim();
    if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
  }
  if (!data.length || !["meta", "progress", "delta", "done", "error"].includes(type)) return;
  return { type, data: JSON.parse(data.join("\n")) } as ReportEvent;
}

export async function reportEvents(
  id: string, signal: AbortSignal, receive: (event: ReportEvent) => void,
) {
  const response = await fetch("/api/v1/reports/" + id + "/stream", {
    credentials: "same-origin", signal, headers: { Accept: "text/event-stream" },
  });
  await requireOk(response);
  const closed = () => new ApiError(502, "STREAM_INTERRUPTED", "报告连接已中断，可重新连接并查看当前状态。");
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw closed();
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw closed();
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const event = parseEvent(frame);
        if (!event) continue;
        receive(event);
        if (event.type === "done" || event.type === "error") return;
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
