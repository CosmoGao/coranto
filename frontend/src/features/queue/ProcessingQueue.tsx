import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Clock,
  Cpu,
  Inbox,
  RefreshCw,
  RotateCcw,
  XCircle,
} from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { errorMessage } from "../../api/client";
import {
  cancelProcessingQueueItems,
  previewRetryFailedQueue,
  processingQueueBatchesKey,
  processingQueueBatchesQuery,
  processingQueueItemsKey,
  processingQueueItemsQuery,
  processingQueueKey,
  processingQueueSummaryQuery,
  retryFailedQueue,
  retryProcessingQueueItems,
  type ProcessingQueueItem,
  type ProcessingQueueSummary,
  type QueueItemsFilter,
  type QueueStatusFilter,
  type QueueTaskRef,
  type QueueTaskType,
} from "../../api/processingQueue";
import { readerDetails, readerLists } from "../../api/reader";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { COMPACT_COUNT_MAX, formatCompactCount } from "../../components/ui/compactCount";
import { Checkbox, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import "./processingQueue.css";

const TASK_TYPE_LABELS: Record<QueueTaskType, string> = {
  enrich: "AI 摘要",
  translate: "全文翻译",
  embed: "向量化",
};

const TASK_TYPE_OPTIONS = [
  { value: "all", label: "全部类型" },
  { value: "enrich", label: "AI 摘要" },
  { value: "translate", label: "全文翻译" },
  { value: "embed", label: "向量化" },
];

const STATUS_OPTIONS: { value: QueueStatusFilter; label: string }[] = [
  { value: "all", label: "全部状态" },
  { value: "active", label: "活跃中" },
  { value: "pending", label: "排队中" },
  { value: "processing", label: "执行中" },
  { value: "failed", label: "已失败" },
];

const PAGE_SIZE_OPTIONS = [20, 50, 100].map((size) => ({ value: String(size), label: `${size} 条` }));

function formatWaitingDuration(waitingSince: string | null): string | null {
  if (!waitingSince) return null;
  const parsed = Date.parse(waitingSince);
  if (Number.isNaN(parsed)) return null;
  const seconds = Math.max(0, Math.floor((Date.now() - parsed) / 1000));
  if (seconds < 60) return `已等待 ${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `已等待 ${minutes} 分钟`;
  const hours = Math.floor(minutes / 60);
  const remainMinutes = minutes % 60;
  return remainMinutes > 0 ? `已等待 ${hours} 小时 ${remainMinutes} 分钟` : `已等待 ${hours} 小时`;
}

function toTaskRef(item: ProcessingQueueItem): QueueTaskRef {
  return {
    task_type: item.task_type,
    article_id: item.article_id,
    ...(item.task_type !== "embed" ? { target_lang: item.target_lang } : {}),
    ...(item.task_type === "enrich" && item.failure_version ? { failure_version: item.failure_version } : {}),
  };
}

function statusBadgeMeta(item: ProcessingQueueItem): {
  label: string;
  tone: "neutral" | "info" | "danger";
} {
  switch (item.queue_state) {
    case "waiting_slot":
      return { label: "等待槽位中", tone: "info" };
    case "waiting_enrichment":
      return { label: "等待摘要", tone: "neutral" };
    case "queued":
      return { label: "排队中", tone: "neutral" };
    case "processing":
      return { label: "执行中", tone: "info" };
    case "failed":
      return { label: "已失败", tone: "danger" };
  }
}

type ProcessingQueueContextValue = {
  userId: string;
  open: boolean;
  openDrawer: (opener?: HTMLElement | null) => void;
  summary: ProcessingQueueSummary | null;
  summaryPending: boolean;
  summaryError: unknown;
  refetchSummary: () => void;
  invalidateQueue: () => void;
};

const ProcessingQueueContext = createContext<ProcessingQueueContextValue | null>(null);

export function ProcessingQueueProvider({
  userId,
  open,
  onOpen,
  children,
}: {
  userId: string;
  open: boolean;
  onOpen: (opener?: HTMLElement | null) => void;
  children: ReactNode;
}) {
  const client = useQueryClient();
  const summaryQuery = useQuery({
    ...processingQueueSummaryQuery(userId),
    refetchInterval: ({ state }) => {
      if (state.error) return 15_000;
      const active = state.data?.counts.active ?? 0;
      return open || active > 0 ? 3_000 : 15_000;
    },
  });

  const previousActive = useRef<number | null>(null);
  const activeCount = summaryQuery.data?.counts.active ?? null;
  useEffect(() => {
    if (activeCount === null) return;
    if (previousActive.current !== null && activeCount < previousActive.current) {
      void client.invalidateQueries({ queryKey: readerLists(userId) });
      void client.invalidateQueries({ queryKey: readerDetails(userId) });
      if (open) {
        void client.invalidateQueries({ queryKey: processingQueueItemsKey(userId) });
        void client.invalidateQueries({ queryKey: processingQueueBatchesKey(userId) });
      }
    }
    previousActive.current = activeCount;
  }, [activeCount, client, open, userId]);

  const invalidateQueue = useCallback(() => {
    void client.invalidateQueries({ queryKey: processingQueueKey(userId) });
  }, [client, userId]);

  const refetchSummary = useCallback(() => {
    void summaryQuery.refetch();
  }, [summaryQuery]);

  return (
    <ProcessingQueueContext.Provider
      value={{
        userId,
        open,
        openDrawer: onOpen,
        summary: summaryQuery.data ?? null,
        summaryPending: summaryQuery.isPending,
        summaryError: summaryQuery.error,
        refetchSummary,
        invalidateQueue,
      }}
    >
      {children}
    </ProcessingQueueContext.Provider>
  );
}

export function useProcessingQueue() {
  const value = useContext(ProcessingQueueContext);
  if (!value) throw new Error("加工队列需要登录后的应用壳");
  return value;
}

export function useOptionalProcessingQueue() {
  return useContext(ProcessingQueueContext);
}

export function ProcessingQueueTrigger({
  mobile = false,
  onClick,
}: {
  mobile?: boolean;
  onClick: (button: HTMLButtonElement) => void;
}) {
  const { summary } = useProcessingQueue();
  const active = summary ? summary.counts.active : null;
  const failed = summary ? summary.counts.failed : 0;
  const displayCount = formatCompactCount(active);
  const capped = active !== null && Number.isFinite(active) && Math.floor(active) > COMPACT_COUNT_MAX;
  const exactLabel = active === null
    ? "加工队列"
    : `加工队列，${active} 项活跃${failed > 0 ? `，${failed} 项失败` : ""}`;
  const label = capped && displayCount !== null
    ? `加工队列 ${displayCount}，共 ${active} 项活跃${failed > 0 ? `，${failed} 项失败` : ""}`
    : exactLabel;
  return (
    <Button
      variant="secondary"
      size="compact"
      className={mobile ? "queue-trigger-mobile" : "queue-trigger"}
      aria-label={label}
      title={active !== null ? exactLabel : undefined}
      aria-haspopup="dialog"
      data-has-failed={failed > 0 || undefined}
      data-testid={mobile ? "queue-trigger-mobile" : "queue-trigger-sidebar"}
      onClick={(event) => onClick(event.currentTarget)}
    >
      <Activity aria-hidden="true" />
      {!mobile && <span className="queue-trigger-label">队列</span>}
      {displayCount !== null && <span className="queue-trigger-count number">{displayCount}</span>}
      {failed > 0 && <span className="queue-trigger-failed-dot" aria-hidden="true" />}
    </Button>
  );
}

function RetryAllFailedDialog({
  taskType,
  close,
  focusOnClose,
  onSubmitted,
}: {
  taskType: QueueTaskType | "all";
  close: () => void;
  focusOnClose: () => HTMLElement | null;
  onSubmitted: (message: string) => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const scopeType = taskType === "all" ? null : taskType;
  const preview = useQuery({
    queryKey: ["processing-queue-retry-failed-preview", scopeType],
    queryFn: () => previewRetryFailedQueue(scopeType),
    retry: false,
    staleTime: 0,
    gcTime: 0,
  });
  const submit = useMutation({
    mutationFn: () => retryFailedQueue(scopeType),
    onSuccess: (result) => {
      const parts = [`已重排 ${result.queued} 项失败任务`];
      if (result.skipped > 0) parts.push(`跳过 ${result.skipped} 项`);
      if (result.truncated) parts.push(`超出单次上限 ${result.capped_limit} 项的部分已保留`);
      onSubmitted(parts.join("，"));
      close();
    },
  });

  const data = preview.data;
  const scopeLabel = scopeType ? TASK_TYPE_LABELS[scopeType] : "全部任务类型";

  return (
    <Dialog
      open
      title="一键重试全部失败"
      description={`范围：${scopeLabel}。重试会按实际执行时的 UTC 日额度核算。`}
      onOpenChange={(next) => {
        if (!next && !submit.isPending) close();
      }}
      focusOnOpen={() => cancelRef.current}
      focusOnClose={focusOnClose}
    >
      <form
        className="overlay-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (!submit.isPending && data && data.eligible > 0) submit.mutate();
        }}
      >
        <div className="overlay-body form-fields">
          {preview.isPending && <Skeleton label="正在核算可重排失败任务…" rows={2} variant="list" />}
          {preview.error && (
            <>
              <FormError message={errorMessage(preview.error)} />
              <div>
                <Button variant="secondary" size="compact" onClick={() => void preview.refetch()}>
                  重新核算
                </Button>
              </div>
            </>
          )}
          {data && (
            <>
              <ul className="queue-confirm-summary">
                <li className="number">
                  本次可重排 <strong>{data.eligible}</strong> 项（可见失败共 {data.total_failed} 项）
                </li>
                <li className="number">
                  个人配额 {data.user_billed} 项 · 共享预算 {data.shared_billed} 项
                </li>
                {data.skipped_permission > 0 && (
                  <li className="muted number">因权限跳过 {data.skipped_permission} 项</li>
                )}
                {data.skipped_unavailable > 0 && (
                  <li className="muted number">因未配置对应模型/向量服务跳过 {data.skipped_unavailable} 项</li>
                )}
              </ul>
              {data.truncated && (
                <p className="queue-confirm-note number">
                  单次最多重排 {data.capped_limit} 项，超出部分将在本批提交后继续保留在失败列表中，可分批再次触发。
                </p>
              )}
              {data.eligible === 0 && (
                <p className="queue-confirm-note">
                  当前没有可由你重试的失败任务。
                </p>
              )}
            </>
          )}
          <FormError message={submit.error ? errorMessage(submit.error) : undefined} />
        </div>
        <div className="form-actions">
          <Button ref={cancelRef} variant="secondary" disabled={submit.isPending} onClick={close}>
            取消
          </Button>
          <Button
            type="submit"
            disabled={preview.isPending || !!preview.error || !data || data.eligible === 0}
            loading={submit.isPending}
            loadingLabel="正在提交…"
          >
            确认重试
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function RuntimeStatusBar({ summary }: { summary: ProcessingQueueSummary }) {
  const { runtime } = summary;
  const slots = runtime.cli_slots;
  let primary: string;
  if (runtime.provider_mode === "cli_native") {
    if (slots?.available && slots.global_active !== null && slots.global_limit !== null) {
      primary = `原生 CLI 并发：运行中 ${slots.global_active} / 全局上限 ${slots.global_limit}`;
      if (
        slots.provider_limit !== null
        && slots.provider_limit !== slots.global_limit
        && slots.provider_active !== null
      ) {
        primary += `（当前服务生效上限 ${slots.provider_limit}，已占 ${slots.provider_active}）`;
      }
    } else {
      primary = "原生 CLI 并发状态暂不可用，队列查看与操作不受影响。";
    }
  } else if (runtime.provider_mode === "openai_compatible") {
    primary = "当前默认对话服务为 HTTP 模式，不占用 CLI Runner 槽位。";
  } else {
    primary = "尚未配置默认模型服务，配置后即可恢复队列加工。";
  }

  const embedNote = runtime.embedding_configured
    ? "向量化走独立 HTTP 向量服务，不占用 CLI 槽位。"
    : "尚未配置默认向量服务（向量化任务暂不可重试）。";

  return (
    <section className="queue-runtime" aria-label="模型并发状态">
      <div className="queue-runtime-primary number">
        <Cpu aria-hidden="true" />
        <span>{primary}</span>
      </div>
      <p className="queue-runtime-sub">{embedNote}</p>
    </section>
  );
}

function QueueContents({ onNavigate }: { onNavigate: () => void }) {
  const { userId, open, summary, summaryPending, summaryError, refetchSummary } = useProcessingQueue();
  const client = useQueryClient();
  const [filters, setFilters] = useState<QueueItemsFilter>({
    taskType: "all",
    status: "all",
    page: 1,
    pageSize: 20,
  });
  const [selected, setSelected] = useState<Map<string, ProcessingQueueItem>>(() => new Map());
  const [retryAllOpen, setRetryAllOpen] = useState(false);
  const [actionError, setActionError] = useState("");
  const [actionNotice, setActionNotice] = useState("");
  const [busyRowId, setBusyRowId] = useState<string | null>(null);
  const retryAllButtonRef = useRef<HTMLButtonElement>(null);
  const refreshButtonRef = useRef<HTMLButtonElement>(null);

  const itemsQuery = useQuery({
    ...processingQueueItemsQuery(userId, filters),
    enabled: open,
    placeholderData: keepPreviousData,
    refetchInterval: () => (open && (summary?.counts.active ?? 0) > 0 ? 3_000 : false),
  });

  const batchesQuery = useQuery({
    ...processingQueueBatchesQuery(userId, 10),
    enabled: open,
    refetchInterval: ({ state }) => {
      if (!open || state.error) return false;
      const hasPendingBatch = state.data?.items.some((batch) => batch.remaining > 0);
      return hasPendingBatch || (summary?.counts.active ?? 0) > 0 ? 3_000 : false;
    },
  });

  const syncAfterMutation = useCallback(() => {
    void client.invalidateQueries({ queryKey: processingQueueKey(userId) });
    void client.invalidateQueries({ queryKey: readerLists(userId) });
    void client.invalidateQueries({ queryKey: readerDetails(userId) });
  }, [client, userId]);

  const retryMutation = useMutation({
    mutationFn: (refs: QueueTaskRef[]) => retryProcessingQueueItems(refs),
    onMutate: () => {
      setActionError("");
      setActionNotice("");
    },
    onSuccess: (result) => {
      setSelected(new Map());
      syncAfterMutation();
      if (result.queued > 0) {
        setActionNotice(
          result.skipped > 0
            ? `已重新加入加工队列 ${result.queued} 项（跳过 ${result.skipped} 项）`
            : `已重新加入加工队列 ${result.queued} 项`,
        );
      } else {
        const reason = result.results.find((item) => item.reason_message)?.reason_message;
        setActionNotice(reason ?? "未重试任何任务");
      }
    },
    onError: (error) => setActionError(errorMessage(error)),
    onSettled: () => setBusyRowId(null),
  });

  const cancelMutation = useMutation({
    mutationFn: (refs: QueueTaskRef[]) => cancelProcessingQueueItems(refs),
    onMutate: () => {
      setActionError("");
      setActionNotice("");
    },
    onSuccess: (result) => {
      setSelected(new Map());
      syncAfterMutation();
      if (result.cancelled > 0) {
        setActionNotice(
          result.skipped > 0
            ? `已取消 ${result.cancelled} 项排队任务（跳过 ${result.skipped} 项）`
            : `已取消 ${result.cancelled} 项排队任务`,
        );
      } else {
        const reason = result.results.find((item) => item.reason_message)?.reason_message;
        setActionNotice(reason ?? "未取消任何任务");
      }
    },
    onError: (error) => setActionError(errorMessage(error)),
    onSettled: () => setBusyRowId(null),
  });

  const updateFilters = (patch: Partial<QueueItemsFilter>) => {
    setFilters((prev) => ({ ...prev, ...patch, page: patch.page ?? 1 }));
    setSelected(new Map());
    setActionError("");
  };

  const refreshAll = () => {
    refetchSummary();
    void itemsQuery.refetch();
    void batchesQuery.refetch();
  };

  const items = itemsQuery.data?.items ?? [];
  const total = itemsQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / filters.pageSize));
  const actionableItems = items.filter((item) => item.can_retry || item.can_cancel);
  const selectedOnPage = actionableItems.filter((item) => selected.has(item.id));
  const selectedRetryable = selectedOnPage.filter((item) => item.can_retry);
  const selectedCancellable = selectedOnPage.filter((item) => item.can_cancel);
  const mutating = retryMutation.isPending || cancelMutation.isPending;
  const hasFilter = filters.taskType !== "all" || filters.status !== "all";

  const scopedFailedCount = summary
    ? (filters.taskType === "all" ? summary.counts.failed : summary.counts.by_type[filters.taskType].failed)
    : 0;

  return (
    <div className="overlay-body queue-drawer-body">
      {summaryPending && !summary && <Skeleton label="正在读取队列概览…" rows={2} variant="list" />}
      {!!summaryError && !summary && (
        <EmptyState
          icon={CircleAlert}
          heading="h3"
          title="无法读取加工队列概览"
          description={errorMessage(summaryError)}
          action={<Button variant="secondary" onClick={refreshAll}>重试</Button>}
        />
      )}
      {summary && (
        <>
          <dl className="queue-stats" aria-label="队列任务统计">
            <div className="queue-stat">
              <dt>排队中</dt>
              <dd className="queue-stat-value number">{summary.counts.pending}</dd>
              {summary.counts.waiting_slot > 0 && (
                <dd className="queue-stat-sub number">
                  其中 {summary.counts.waiting_slot} 项等待槽位
                </dd>
              )}
            </div>
            <div className="queue-stat">
              <dt>执行中</dt>
              <dd className="queue-stat-value number">{summary.counts.processing}</dd>
            </div>
            <div className={summary.counts.failed > 0 ? "queue-stat queue-stat-failed" : "queue-stat"}>
              <dt>已失败</dt>
              <dd className="queue-stat-value number">{summary.counts.failed}</dd>
            </div>
          </dl>
          <RuntimeStatusBar summary={summary} />
        </>
      )}

      <div className="queue-toolbar">
        <div className="queue-filters">
          <Select
            aria-label="按任务类型筛选"
            value={filters.taskType}
            options={TASK_TYPE_OPTIONS}
            onValueChange={(value) => updateFilters({ taskType: value as QueueTaskType | "all" })}
          />
          <Select
            aria-label="按任务状态筛选"
            value={filters.status}
            options={STATUS_OPTIONS}
            onValueChange={(value) => updateFilters({ status: value as QueueStatusFilter })}
          />
          <Button
            ref={refreshButtonRef}
            variant="secondary"
            iconOnly
            aria-label="刷新队列"
            disabled={itemsQuery.isFetching}
            onClick={refreshAll}
          >
            <RefreshCw aria-hidden="true" />
          </Button>
        </div>

        <div className="queue-toolbar-actions">
          {actionableItems.length > 0 ? (
            <Checkbox
              label="本页全选"
              disabled={mutating || itemsQuery.isPlaceholderData}
              checked={
                selectedOnPage.length === actionableItems.length
                  ? true
                  : selectedOnPage.length > 0
                    ? "indeterminate"
                    : false
              }
              onCheckedChange={(checked) => {
                if (checked) {
                  setSelected(new Map(actionableItems.map((item) => [item.id, item])));
                } else {
                  setSelected(new Map());
                }
              }}
            />
          ) : (
            <span className="muted number" role="status">
              {itemsQuery.data ? `共 ${total} 项` : ""}
            </span>
          )}
          {summary?.can_write && scopedFailedCount > 0 && (
            <Button
              ref={retryAllButtonRef}
              variant="secondary"
              size="compact"
              disabled={mutating}
              onClick={() => setRetryAllOpen(true)}
            >
              <RotateCcw aria-hidden="true" />
              一键重试全部失败
            </Button>
          )}
        </div>

        {selectedOnPage.length > 0 && (
          <div className="queue-bulk-bar" role="region" aria-label="批量队列操作">
            <span className="queue-bulk-summary number">本页已选 {selectedOnPage.length} 项</span>
            <Button
              variant="secondary"
              size="compact"
              disabled={!selectedRetryable.length || mutating}
              loading={retryMutation.isPending && busyRowId === null}
              loadingLabel="正在重试…"
              onClick={() => retryMutation.mutate(selectedRetryable.map(toTaskRef))}
            >
              重试所选 ({selectedRetryable.length})
            </Button>
            <Button
              variant="danger-ghost"
              size="compact"
              disabled={!selectedCancellable.length || mutating}
              loading={cancelMutation.isPending && busyRowId === null}
              loadingLabel="正在取消…"
              onClick={() => cancelMutation.mutate(selectedCancellable.map(toTaskRef))}
            >
              取消所选 ({selectedCancellable.length})
            </Button>
            <Button variant="ghost" size="compact" disabled={mutating} onClick={() => setSelected(new Map())}>
              清空
            </Button>
          </div>
        )}
        <FormError message={actionError} />
        {actionNotice && <p className="queue-status-notice" role="status">{actionNotice}</p>}
      </div>

      {itemsQuery.isPending && <Skeleton label="正在加载加工队列…" rows={3} variant="list" />}
      {itemsQuery.isError && (
        <EmptyState
          icon={CircleAlert}
          heading="h3"
          title="队列列表加载失败"
          description={errorMessage(itemsQuery.error)}
          action={<Button variant="secondary" onClick={() => void itemsQuery.refetch()}>重试</Button>}
        />
      )}

      {itemsQuery.data && (
        items.length > 0 ? (
          <>
            <ul className="queue-list" aria-label="加工任务列表">
              {items.map((item) => {
                const badge = statusBadgeMeta(item);
                const isSelected = selected.has(item.id);
                const selectable = item.can_retry || item.can_cancel;
                const waitingLabel = item.queue_state === "waiting_slot"
                  ? formatWaitingDuration(item.waiting_since)
                  : null;
                const rowBusy = busyRowId === item.id;

                return (
                  <li key={item.id} className="queue-item" data-selected={isSelected || undefined}>
                    <Checkbox
                      label={`选择 ${item.article_title}`}
                      checked={isSelected}
                      disabled={!selectable || mutating}
                      onCheckedChange={(checked) => {
                        setSelected((prev) => {
                          const next = new Map(prev);
                          if (checked) next.set(item.id, item);
                          else next.delete(item.id);
                          return next;
                        });
                      }}
                    />
                    <div className="queue-item-body">
                      <div className="queue-item-eyebrow">
                        <Badge tone={badge.tone}>{badge.label}</Badge>
                        <span className="queue-item-eyebrow-meta">
                          {[
                            TASK_TYPE_LABELS[item.task_type],
                            item.target_lang,
                            item.billed_scope === "user" ? "个人配额" : "共享预算",
                          ].filter(Boolean).join(" · ")}
                        </span>
                      </div>

                      <div className="queue-item-title">
                        {item.article_accessible ? (
                          <Link to={`/reader?article=${item.article_id}`} onClick={onNavigate}>
                            {item.article_title}
                          </Link>
                        ) : (
                          <span>{item.article_title}</span>
                        )}
                      </div>

                      <p className="queue-item-meta number">
                        {item.source_title} · {formatTime(item.updated_at)}
                        {!item.article_accessible && " · 未订阅该共享源"}
                      </p>

                      {item.queue_state === "waiting_slot" && (
                        <p className="queue-item-waiting number">
                          <Clock aria-hidden="true" />
                          <span>
                            等待 CLI 并发槽位{waitingLabel ? ` · ${waitingLabel}` : ""}
                            {item.defer_count > 0 ? `（已让位 ${item.defer_count} 次）` : ""}
                          </span>
                        </p>
                      )}

                      {item.queue_state === "waiting_enrichment" && (
                        <p className="queue-item-hint">等待该文章摘要完成后自动开始向量化。</p>
                      )}

                      {item.status === "failed" && item.error_message && (
                        <p className="queue-item-error">{item.error_message}</p>
                      )}

                      {item.action_hint && (
                        <p className="queue-item-hint">{item.action_hint}</p>
                      )}

                      {(item.can_retry || item.can_cancel) && (
                        <div className="queue-item-actions">
                          {item.can_retry && (
                            <Button
                              variant="secondary"
                              size="compact"
                              aria-label={`重试 ${item.article_title}`}
                              disabled={mutating}
                              loading={retryMutation.isPending && rowBusy}
                              loadingLabel="正在重试…"
                              onClick={() => {
                                setBusyRowId(item.id);
                                retryMutation.mutate([toTaskRef(item)]);
                              }}
                            >
                              <RotateCcw aria-hidden="true" />
                              重试
                            </Button>
                          )}
                          {item.can_cancel && (
                            <Button
                              variant="danger-ghost"
                              size="compact"
                              aria-label={`取消排队 ${item.article_title}`}
                              disabled={mutating}
                              loading={cancelMutation.isPending && rowBusy}
                              loadingLabel="正在取消…"
                              onClick={() => {
                                setBusyRowId(item.id);
                                cancelMutation.mutate([toTaskRef(item)]);
                              }}
                            >
                              <XCircle aria-hidden="true" />
                              取消排队
                            </Button>
                          )}
                        </div>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>

            <div className="queue-pagination" aria-label="队列分页">
              <Button
                variant="secondary"
                size="compact"
                iconOnly
                aria-label="上一页"
                disabled={filters.page <= 1 || itemsQuery.isPlaceholderData}
                onClick={() => updateFilters({ page: filters.page - 1 })}
              >
                <ChevronLeft aria-hidden="true" />
              </Button>
              <span className="number">第 {filters.page} / {totalPages} 页</span>
              <Button
                variant="secondary"
                size="compact"
                iconOnly
                aria-label="下一页"
                disabled={!itemsQuery.data.has_next || itemsQuery.isPlaceholderData}
                onClick={() => updateFilters({ page: filters.page + 1 })}
              >
                <ChevronRight aria-hidden="true" />
              </Button>
              <Select
                aria-label="每页任务数"
                value={String(filters.pageSize)}
                options={PAGE_SIZE_OPTIONS}
                onValueChange={(value) => updateFilters({ pageSize: Number(value), page: 1 })}
              />
              <span className="queue-pagination-count number">共 {total} 项</span>
            </div>
          </>
        ) : (
          <EmptyState
            icon={Inbox}
            heading="h3"
            title={hasFilter ? "当前筛选没有匹配任务" : "当前没有待处理或失败任务"}
            description={
              hasFilter
                ? "可清除筛选查看全部加工队列任务。"
                : "新触发的 AI 摘要、全文翻译与向量化任务会在这里实时展示。"
            }
            action={
              hasFilter ? (
                <Button variant="secondary" onClick={() => updateFilters({ taskType: "all", status: "all", page: 1 })}>
                  重置筛选
                </Button>
              ) : undefined
            }
          />
        )
      )}

      <section className="queue-batches" aria-label="最近摘要补跑批次">
        <h3>最近摘要补跑批次</h3>
        {batchesQuery.isPending && <Skeleton label="正在加载最近批次…" rows={1} variant="list" />}
        {batchesQuery.isError && (
          <div>
            <FormError message={errorMessage(batchesQuery.error)} />
            <Button variant="secondary" size="compact" onClick={() => void batchesQuery.refetch()}>
              重试加载批次
            </Button>
          </div>
        )}
        {batchesQuery.data && (
          batchesQuery.data.items.length > 0 ? (
            <ul className="queue-batch-list">
              {batchesQuery.data.items.map((batch) => (
                <li key={batch.batch_id} className="queue-batch-card">
                  <div className="queue-batch-header">
                    <span className="muted number">{formatTime(batch.created_at)}</span>
                    <Badge>{batch.target_lang}</Badge>
                  </div>
                  <p className="number">
                    已排队 {batch.queued} · 成功 {batch.succeeded} · 失败 {batch.failed} · 跳过 {batch.skipped}
                    {batch.cancelled > 0 ? ` · 已取消 ${batch.cancelled}` : ""}
                    {batch.remaining > 0 ? ` · 待完成 ${batch.remaining}` : ""}
                  </p>
                  {batch.entries.length > 0 && (
                    <details>
                      <summary>查看逐篇明细（{batch.entries.length} 篇）</summary>
                      <ul className="queue-batch-entries">
                        {batch.entries.map((entry) => (
                          <li key={entry.position}>
                            <div>
                              {entry.article_id && entry.title && entry.article_accessible ? (
                                <Link to={`/reader?article=${entry.article_id}`} onClick={onNavigate}>
                                  {entry.title}
                                </Link>
                              ) : (
                                <strong>{entry.title ?? `第 ${entry.position} 篇`}</strong>
                              )}
                            </div>
                            <p className="queue-item-meta">
                              {entry.status === "pending" && "排队中"}
                              {entry.status === "processing" && "执行中"}
                              {entry.status === "succeeded" && "已完成"}
                              {entry.status === "failed" && "失败"}
                              {entry.status === "skipped" && "跳过"}
                              {entry.status === "cancelled" && "已取消"}
                              {entry.reason_message ? ` · ${entry.reason_message}` : ""}
                            </p>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">暂无摘要补跑批次记录。</p>
          )
        )}
      </section>

      {retryAllOpen && (
        <RetryAllFailedDialog
          taskType={filters.taskType}
          close={() => setRetryAllOpen(false)}
          focusOnClose={() => (
            retryAllButtonRef.current?.isConnected
              ? retryAllButtonRef.current
              : refreshButtonRef.current
          )}
          onSubmitted={(message) => {
            setActionNotice(message);
            syncAfterMutation();
          }}
        />
      )}
    </div>
  );
}

export function ProcessingQueueDrawer({
  open,
  onOpenChange,
  onNavigate,
  focusOnClose,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onNavigate: () => void;
  focusOnClose: () => HTMLElement | null;
}) {
  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      className="queue-drawer"
      title="加工队列"
      description="统一查看并管理 AI 摘要、全文翻译与向量化任务。"
      focusOnClose={focusOnClose}
    >
      {open && <QueueContents onNavigate={onNavigate} />}
    </Drawer>
  );
}
