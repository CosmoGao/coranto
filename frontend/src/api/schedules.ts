import { api } from "./client";
import type { ArticleFilters } from "./reader";
import type { Page } from "./sources";

export type ChannelType = "feishu_webhook" | "email_smtp" | "generic_webhook";
export type SmtpConfig = {
  host: string;
  port: number;
  security: "starttls" | "ssl" | "none";
  from_address: string;
  to_addresses: string[];
  subject_prefix: string;
};

type ChannelSummary = {
  id: string;
  name: string;
  is_enabled: boolean;
  target_hint: string;
  credential_configured: boolean;
  credential_updated_at: string | null;
};

export type Channel = ChannelSummary & (
  | { channel_type: "email_smtp"; config: SmtpConfig }
  | { channel_type: "feishu_webhook"; config: { msg_type: "interactive" | "post" } }
  | { channel_type: "generic_webhook"; config: Record<string, never> }
);

export type ScheduleType = "daily" | "weekly" | "cron";
export type RunStatus = "queued" | "running" | "succeeded" | "skipped_empty" | "failed";

export type ScheduleFields = {
  name: string;
  schedule_type: ScheduleType;
  schedule_config: { hour?: number; minute?: number; weekdays?: number[]; expression?: string };
  timezone: string;
  lookback_hours: number;
  max_articles: number;
  skip_if_empty: boolean;
  filter_config: Omit<ArticleFilters, "min_importance" | "group_id"> & { min_importance?: number | null; group_id?: string | null };
  template_id: string | null;
  extra_instructions: string | null;
  channel_ids: string[];
  is_enabled: boolean;
};

export type Schedule = ScheduleFields & {
  id: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_run_status: RunStatus | null;
};

export type Delivery = {
  id: string;
  channel_id: string | null;
  channel_name_snapshot: string;
  channel_type: ChannelType;
  status: "pending" | "sending" | "succeeded" | "failed";
  attempt: number;
  max_attempts: number;
  next_retry_at: string | null;
  error_summary: string | null;
  sent_at: string | null;
  created_at: string;
};

export type ScheduleRun = {
  id: string;
  trigger_mode: "scheduled" | "manual";
  scheduled_for: string;
  status: RunStatus;
  report_id: string | null;
  matched_articles: number;
  error_summary: string | null;
  deliveries: Delivery[];
};

export const channelKey = (userId: string) => ["notification-channels", userId] as const;
export const scheduleKey = (userId: string) => ["report-schedules", userId] as const;
export const deliveryKey = (userId: string) => ["report-deliveries", userId] as const;

export const channelsQuery = (userId: string) => ({
  queryKey: channelKey(userId),
  queryFn: ({ signal }: { signal: AbortSignal }) => api<Channel[]>("/notification-channels", { signal }),
});

export const schedulesQuery = (userId: string) => ({
  queryKey: scheduleKey(userId),
  queryFn: ({ signal }: { signal: AbortSignal }) => api<Schedule[]>("/report-schedules", { signal }),
});

export const scheduleRunsQuery = (userId: string, id: string) => ({
  queryKey: [...scheduleKey(userId), id, "runs"] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) => api<ScheduleRun[]>(`/report-schedules/${id}/runs`, { signal }),
});

export const deliveriesQuery = (userId: string, id: string, page: number, size: number) => ({
  queryKey: [...deliveryKey(userId), id, page, size] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api<Page<Delivery>>(`/reports/${id}/deliveries?page=${page}&page_size=${size}`, { signal }),
});

export const isRunActive = (status: RunStatus | null) => status === "queued" || status === "running";
export const isDeliveryActive = ({ status }: Delivery) => status === "pending" || status === "sending";
