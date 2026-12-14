import { api } from "./client";
import type { Page } from "./sources";

export type QueueTaskType = "enrich" | "translate" | "embed";
export type QueueItemStatus = "pending" | "processing" | "failed";
export type QueueStatusFilter = "all" | "active" | "pending" | "processing" | "failed";
export type QueueState = "queued" | "waiting_slot" | "waiting_enrichment" | "processing" | "failed";
export type QueueBilledScope = "user" | "system_shared";
export type QueueProviderMode = "cli_native" | "openai_compatible" | "unconfigured";

export type QueueTypeCounts = {
  pending: number;
  waiting_slot: number;
  processing: number;
  failed: number;
  active: number;
};

export type QueueCounts = QueueTypeCounts & {
  by_type: Record<QueueTaskType, QueueTypeCounts>;
};

export type QueueCLISlotStatus = {
  available: boolean;
  global_active: number | null;
  global_limit: number | null;
  provider_active: number | null;
  provider_limit: number | null;
  degraded_reason: string | null;
};

export type QueueRuntimeStatus = {
  provider_mode: QueueProviderMode;
  embedding_configured: boolean;
  cli_slots: QueueCLISlotStatus | null;
};

export type ProcessingQueueSummary = {
  counts: QueueCounts;
  runtime: QueueRuntimeStatus;
  can_write: boolean;
};

export type ProcessingQueueItem = {
  id: string;
  task_type: QueueTaskType;
  article_id: string;
  article_title: string;
  source_title: string;
  article_accessible: boolean;
  target_lang: string | null;
  status: QueueItemStatus;
  queue_state: QueueState;
  billed_scope: QueueBilledScope;
  retry_billed_scope: QueueBilledScope | null;
  failure_version: string | null;
  waiting_since: string | null;
  defer_count: number;
  error_code: string | null;
  error_message: string | null;
  can_retry: boolean;
  can_cancel: boolean;
  action_hint: string | null;
  created_at: string;
  updated_at: string;
};

export type ProcessingQueueBatchEntry = {
  position: number;
  status: "pending" | "processing" | "succeeded" | "failed" | "skipped" | "cancelled" | null;
  article_id: string | null;
  title: string | null;
  billed_scope: QueueBilledScope | null;
  reason_code: string | null;
  reason_message: string | null;
  article_accessible: boolean;
};

export type ProcessingQueueBatch = {
  batch_id: string;
  target_lang: string;
  created_at: string;
  queued: number;
  remaining: number;
  succeeded: number;
  failed: number;
  skipped: number;
  cancelled: number;
  entries: ProcessingQueueBatchEntry[];
};

export type ProcessingQueueBatchList = {
  items: ProcessingQueueBatch[];
};

export type QueueTaskRef = {
  task_type: QueueTaskType;
  article_id: string;
  target_lang?: string | null;
  failure_version?: string | null;
};

export type QueueRetryItemResult = {
  task_type: QueueTaskType;
  article_id: string;
  target_lang: string | null;
  outcome: "queued" | "skipped";
  billed_scope: QueueBilledScope | null;
  reason_code: string | null;
  reason_message: string | null;
};

export type ProcessingQueueRetryResponse = {
  queued: number;
  skipped: number;
  user_billed: number;
  shared_billed: number;
  batch_ids: string[];
  results: QueueRetryItemResult[];
};

export type QueueRetryFailedTypeBreakdown = {
  total_failed: number;
  eligible: number;
  user_billed: number;
  shared_billed: number;
  skipped_permission: number;
  skipped_unavailable: number;
};

export type ProcessingQueueRetryFailedPreview = {
  total_failed: number;
  eligible: number;
  capped_limit: number;
  truncated: boolean;
  user_billed: number;
  shared_billed: number;
  skipped_permission: number;
  skipped_unavailable: number;
  by_type: Record<QueueTaskType, QueueRetryFailedTypeBreakdown>;
};

export type ProcessingQueueRetryFailedResponse = {
  queued: number;
  skipped: number;
  skipped_permission: number;
  skipped_unavailable: number;
  skipped_quota: number;
  user_billed: number;
  shared_billed: number;
  capped_limit: number;
  truncated: boolean;
  batch_ids: string[];
};

export type QueueCancelItemResult = {
  task_type: QueueTaskType;
  article_id: string;
  target_lang: string | null;
  outcome: "cancelled" | "skipped";
  reason_code: string | null;
  reason_message: string | null;
};

export type ProcessingQueueCancelResponse = {
  cancelled: number;
  skipped: number;
  results: QueueCancelItemResult[];
};

export type QueueItemsFilter = {
  taskType: QueueTaskType | "all";
  status: QueueStatusFilter;
  page: number;
  pageSize: number;
};

export const processingQueueKey = (userId: string) => ["processing-queue", userId] as const;
export const processingQueueSummaryKey = (userId: string) => [...processingQueueKey(userId), "summary"] as const;
export const processingQueueItemsKey = (userId: string) => [...processingQueueKey(userId), "items"] as const;
export const processingQueueBatchesKey = (userId: string) => [...processingQueueKey(userId), "batches"] as const;

export function isProcessingQueueSummary(value: unknown): value is ProcessingQueueSummary {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const candidate = value as Partial<ProcessingQueueSummary>;
  return !!candidate.counts
    && typeof candidate.counts.active === "number"
    && typeof candidate.counts.pending === "number"
    && typeof candidate.counts.processing === "number"
    && typeof candidate.counts.failed === "number"
    && !!candidate.runtime
    && typeof candidate.runtime.provider_mode === "string";
}

export const processingQueueSummaryQuery = (userId: string) => ({
  queryKey: processingQueueSummaryKey(userId),
  queryFn: async ({ signal }: { signal: AbortSignal }): Promise<ProcessingQueueSummary | null> => {
    const data = await api<unknown>("/processing-queue/summary", { signal });
    return isProcessingQueueSummary(data) ? data : null;
  },
  retry: false as const,
});

export const processingQueueItemsQuery = (userId: string, filters: QueueItemsFilter) => ({
  queryKey: [...processingQueueItemsKey(userId), filters] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) => {
    const params = new URLSearchParams({
      status: filters.status,
      page: String(filters.page),
      page_size: String(filters.pageSize),
    });
    if (filters.taskType !== "all") params.set("task_type", filters.taskType);
    return api<Page<ProcessingQueueItem>>(`/processing-queue/items?${params}`, { signal });
  },
  retry: false as const,
});

export const processingQueueBatchesQuery = (userId: string, limit = 10) => ({
  queryKey: [...processingQueueBatchesKey(userId), limit] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api<ProcessingQueueBatchList>(`/processing-queue/batches?limit=${limit}`, { signal }),
  retry: false as const,
});

export function retryProcessingQueueItems(items: QueueTaskRef[]) {
  return api<ProcessingQueueRetryResponse>("/processing-queue/retry", {
    method: "POST",
    body: { items },
  });
}

export function previewRetryFailedQueue(taskType: QueueTaskType | null) {
  return api<ProcessingQueueRetryFailedPreview>("/processing-queue/retry-failed/preview", {
    method: "POST",
    body: taskType ? { task_type: taskType } : {},
  });
}

export function retryFailedQueue(taskType: QueueTaskType | null) {
  return api<ProcessingQueueRetryFailedResponse>("/processing-queue/retry-failed", {
    method: "POST",
    body: taskType ? { task_type: taskType } : {},
  });
}

export function cancelProcessingQueueItems(items: QueueTaskRef[]) {
  return api<ProcessingQueueCancelResponse>("/processing-queue/cancel", {
    method: "POST",
    body: { items },
  });
}
