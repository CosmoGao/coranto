import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, CircleX, Clock3, Minus, Send } from "lucide-react";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, errorMessage } from "../../api/client";
import {
  deliveryKey, scheduleKey, type ChannelType, type Delivery, type RunStatus,
} from "../../api/schedules";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError, Table } from "../../components/ui/Surfaces";

export const CHANNEL_LABELS: Record<ChannelType, string> = {
  feishu_webhook: "飞书机器人", email_smtp: "SMTP 邮件", generic_webhook: "通用 Webhook",
};

const RUN_LABELS: Record<RunStatus, string> = {
  queued: "排队中", running: "生成中", succeeded: "已成稿", skipped_empty: "无匹配文章，已跳过", failed: "失败",
};

export function fieldError(error: unknown, field: string) {
  return error instanceof ApiError ? error.fields[field] : undefined;
}

export function RunBadge({ status }: { status: RunStatus }) {
  const Icon = status === "succeeded" ? Check : status === "failed" ? CircleX : status === "skipped_empty" ? Minus : Clock3;
  const tone = status === "succeeded" ? "success" : status === "failed" ? "danger" : status === "skipped_empty" ? "neutral" : "info";
  return <Badge tone={tone}><Icon aria-hidden="true" />{RUN_LABELS[status]}</Badge>;
}

function DeliveryBadge({ delivery }: { delivery: Delivery }) {
  const { status, next_retry_at: retryAt } = delivery;
  if (status === "succeeded") return <Badge tone="success"><Check aria-hidden="true" />已送达</Badge>;
  if (status === "failed") return <Badge tone="danger"><CircleX aria-hidden="true" />推送失败</Badge>;
  return <Badge tone={retryAt ? "warning" : "info"}><Clock3 aria-hidden="true" />
    {status === "sending" ? "推送中" : retryAt ? "等待重试" : "排队中"}
  </Badge>;
}

export function DeliveryTable({ items, userId, label = "推送记录" }: {
  items: Delivery[]; userId: string; label?: string;
}) {
  const cache = useQueryClient();
  const toast = useToast();
  const [target, setTarget] = useState<string>();
  const retry = useMutation({
    mutationFn: (id: string) => api<Delivery>(`/report-deliveries/${id}/retry`, { method: "POST" }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: deliveryKey(userId) });
      void cache.invalidateQueries({ queryKey: scheduleKey(userId) });
      toast("已安排重试");
    },
  });
  if (!items.length) return <EmptyState icon={Send} title="暂无推送记录" description="安排推送后可在这里查看结果。" heading="h3" />;

  return <>
    <Table className="report-responsive-table" label={label} caption={label}>
      <thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">通道</th><th role="columnheader" scope="col">状态</th><th role="columnheader" scope="col">时间</th><th role="columnheader" scope="col">操作</th></tr></thead>
      <tbody role="rowgroup">{items.map((delivery) => <tr role="row" key={delivery.id}>
        <th role="rowheader" scope="row">{delivery.channel_name_snapshot}<div className="muted">{CHANNEL_LABELS[delivery.channel_type]}</div></th>
        <td role="cell">
          <div className="report-delivery-state" tabIndex={-1} id={`delivery-state-${delivery.id}`}><DeliveryBadge delivery={delivery} /></div>
          {delivery.error_summary && <div className="muted">{delivery.error_summary}</div>}
          <div className="muted">{`尝试 ${delivery.attempt} / ${delivery.max_attempts}`}</div>
        </td>
        <td role="cell"><span className="report-mobile-label" aria-hidden="true">时间</span>{delivery.next_retry_at ? "下次 " + formatTime(delivery.next_retry_at) : formatTime(delivery.sent_at ?? delivery.created_at)}</td>
        <td role="cell" className="report-delivery-action">{delivery.status === "failed" && delivery.channel_id
          ? <Button variant="secondary" size="compact" aria-label={`重试 ${delivery.channel_name_snapshot}`}
            disabled={retry.isPending && target !== delivery.id} loading={retry.isPending && target === delivery.id}
            loadingLabel="正在重试…" onClick={() => {
              setTarget(delivery.id);
              retry.mutate(delivery.id, { onSuccess: () => document.getElementById(`delivery-state-${delivery.id}`)?.focus() });
            }}>重试</Button>
          : <span className="muted">—</span>}</td>
      </tr>)}</tbody>
    </Table>
    <FormError message={retry.error ? errorMessage(retry.error) : undefined} />
  </>;
}

export function ReportEditor({ title, description, submitLabel, saving, error, dirty, onSubmit, close, focusOnClose, children }: {
  title: string; description: string; submitLabel: string; saving: boolean; error: unknown;
  dirty: boolean; onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  close: () => void; focusOnClose: () => HTMLElement | null; children: ReactNode;
}) {
  const [discard, setDiscard] = useState(false);
  const keepEditing = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  function requestClose() {
    if (saving) return;
    if (dirty) setDiscard(true);
    else close();
  }
  return <>
    <Drawer open title={title} description={description} focusOnClose={focusOnClose}
      onOpenChange={(open) => { if (!open) requestClose(); }}>
      <form className="overlay-form" onSubmit={onSubmit} aria-busy={saving}>
        <div className="overlay-body form-fields">
          <FormError message={error ? errorMessage(error) : undefined} />
          {children}
        </div>
        <div className="form-actions">
          <Button ref={cancel} variant="secondary" disabled={saving} onClick={requestClose}>取消</Button>
          <Button type="submit" loading={saving} loadingLabel="正在保存…">{submitLabel}</Button>
        </div>
      </form>
    </Drawer>
    {discard && <Dialog open title="放弃修改" description="关闭后，本次未保存的修改将丢失。"
      focusOnOpen={() => keepEditing.current} focusOnClose={() => cancel.current}
      onOpenChange={(open) => { if (!open) setDiscard(false); }}>
      <div className="form-actions">
        <Button ref={keepEditing} variant="secondary" onClick={() => setDiscard(false)}>继续编辑</Button>
        <Button variant="danger" onClick={close}>放弃修改</Button>
      </div>
    </Dialog>}
  </>;
}
