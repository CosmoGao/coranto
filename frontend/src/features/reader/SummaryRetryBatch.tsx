import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { errorMessage } from "../../api/client";
import {
  enrichmentBatchQuery, readerDetails, readerLists, retryEnrichmentBatch,
  type EnrichmentBatchReceipt, type EnrichmentBatchSelection, type EnrichmentSummary,
} from "../../api/reader";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Overlay";
import { FormError, Skeleton } from "../../components/ui/Surfaces";
import { useOptionalProcessingQueue } from "../queue/ProcessingQueue";

export type SelectedSummary = EnrichmentBatchSelection & Pick<EnrichmentSummary, "billed_scope">;

export function SummaryRetryConfirmation({ selection, close, submitted, focusOnClose }: {
  selection: SelectedSummary[];
  close: () => void;
  submitted: (receipt: EnrichmentBatchReceipt) => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const cancel = useRef<HTMLButtonElement>(null);
  const personal = selection.filter((item) => item.billed_scope === "user").length;
  const submit = useMutation({
    mutationFn: () => retryEnrichmentBatch(selection.map(({ article_id, failure_version }) => ({ article_id, failure_version }))),
    onSuccess: submitted,
  });

  return <Dialog open title="补跑所选摘要" description="补跑会消耗 Token，按实际执行时的 UTC 日额度核算。"
    onOpenChange={(open) => { if (!open && !submit.isPending) close(); }}
    focusOnOpen={() => cancel.current} focusOnClose={focusOnClose}>
    <form className="overlay-form" onSubmit={(event) => {
      event.preventDefault();
      if (!submit.isPending) submit.mutate();
    }}>
      <div className="overlay-body form-fields">
        <ul className="reader-retry-reasons">
          <li>个人配额 {personal} 篇</li>
          <li>共享预算 {selection.length - personal} 篇</li>
        </ul>
        <FormError message={submit.error ? errorMessage(submit.error) : undefined} />
      </div>
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={submit.isPending} onClick={close}>取消</Button>
        <Button type="submit" loading={submit.isPending} loadingLabel="正在提交…">确认补跑</Button>
      </div>
    </form>
  </Dialog>;
}

export function SummaryRetryResult({ userId, id, receipt }: {
  userId: string; id: string; receipt: EnrichmentBatchReceipt | null;
}) {
  const client = useQueryClient();
  const queue = useOptionalProcessingQueue();
  const progress = useQuery({
    ...enrichmentBatchQuery(userId, id),
    refetchInterval: ({ state }) => !state.error && state.data?.remaining ? 1600 : false,
  });
  const result = progress.data;
  const complete = result?.remaining === 0;
  useEffect(() => {
    if (complete) {
      void client.invalidateQueries({ queryKey: readerLists(userId) });
      void client.invalidateQueries({ queryKey: readerDetails(userId) });
      queue?.invalidateQueue();
    }
  }, [client, complete, id, queue, userId]);

  const counts = result ?? receipt;
  const cancelled = result?.cancelled ?? 0;
  const reasons = result?.entries.filter(({ reason_message }) => reason_message) ?? [];
  return <section className="reader-retry-result" aria-label="摘要补跑结果">
    {counts && <div role="status">
      <p>本次已排队 {counts.queued} 篇</p>
      {result && complete
        ? <p>成功 {result.succeeded} 篇 · 失败 {result.failed} 篇 · 跳过 {result.skipped} 篇{cancelled > 0 ? ` · 已取消 ${cancelled} 篇` : ""}</p>
        : <p>跳过 {counts.skipped} 篇{cancelled > 0 ? ` · 已取消 ${cancelled} 篇` : ""}{result ? ` · ${result.remaining} 篇待完成` : ""}</p>}
    </div>}
    {queue && <div className="reader-actions">
      {counts && counts.queued > 0 && !complete && <span className="muted">已加入加工队列</span>}
      <Button variant="secondary" size="compact" onClick={(event) => queue.openDrawer(event.currentTarget)}>
        查看加工队列
      </Button>
    </div>}
    {progress.isPending && !receipt && <Skeleton label="正在读取摘要补跑结果…" rows={1} />}
    {progress.error && <>
      <FormError message={errorMessage(progress.error)} />
      <Button variant="secondary" onClick={() => void progress.refetch()}>重试读取结果</Button>
    </>}
    {reasons.length > 0 && <details open>
      <summary>失败、跳过与取消原因</summary>
      <ul className="reader-retry-reasons">{reasons.map((entry) => <li key={entry.position}>
        <strong>{entry.title ?? `第 ${entry.position} 篇`}</strong>
        <p>
          {entry.status === "failed" && "失败 · "}
          {entry.status === "skipped" && "跳过 · "}
          {entry.status === "cancelled" && "已取消 · "}
          {entry.reason_message}
        </p>
      </li>)}</ul>
    </details>}
  </section>;
}
