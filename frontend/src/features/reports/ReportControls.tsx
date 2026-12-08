import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, CircleAlert, CircleHelp, XCircle, CircleCheck, LoaderCircle, Clock, Download } from "lucide-react";
import { useRef, type ReactNode } from "react";
import { ApiError, errorMessage } from "../../api/client";
import { downloadHref, reportsKey, retryReport, type ReportAttempt, type ReportStatus, type Strategy } from "../../api/reports";
import { Button } from "../../components/ui/Button";
import { Select } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError } from "../../components/ui/Surfaces";

const STATUS = {
  pending: { label: "待生成", icon: Clock, tone: "neutral" },
  streaming: { label: "生成中", icon: LoaderCircle, tone: "info" },
  completed: { label: "已完成", icon: CircleCheck, tone: "success" },
  failed: { label: "生成失败", icon: CircleAlert, tone: "danger" },
  cancelled: { label: "已取消", icon: XCircle, tone: "neutral" },
} as const;

export const strategyLabel = (strategy: Strategy) => strategy === "direct" ? "直接综合" : "分层综合";

export function ReportStatusBadge({ status }: { status: ReportStatus }) {
  const { label, icon: Icon, tone } = typeof status === "string" && Object.hasOwn(STATUS, status)
    ? STATUS[status] : { label: "状态未知", icon: CircleHelp, tone: "neutral" } as const;
  return <Badge tone={tone}><Icon aria-hidden="true" />{label}</Badge>;
}

export function ExportReport({ id, compact = false }: { id: string; compact?: boolean }) {
  return <a className="button" data-variant={compact ? "ghost" : "secondary"}
    data-size={compact ? "compact" : undefined} href={downloadHref(id)} download>
    <span className="button-content"><Download aria-hidden="true" />{compact ? "导出" : "导出 Markdown"}</span>
  </a>;
}

export function RetryReport({ userId, report, compact = false, onRetried }: {
  userId: string; report: ReportAttempt; compact?: boolean; onRetried?: (id: string) => void;
}) {
  const cache = useQueryClient();
  const refreshReports = () => { void cache.invalidateQueries({ queryKey: reportsKey(userId) }); };
  const retry = useMutation({
    mutationFn: retryReport,
    networkMode: "always",
    onSuccess: (created) => {
      refreshReports();
      onRetried?.(created.id);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) refreshReports();
    },
  });
  return <>
    <Button variant={compact ? "ghost" : "secondary"} size={compact ? "compact" : undefined}
      loading={retry.isPending} loadingLabel="正在重试…" onClick={() => retry.mutate(report)}>重试生成</Button>
    <FormError message={retry.isError ? errorMessage(retry.error) : undefined} />
  </>;
}

export function ReportPagination({ label, unit, page, size, total, hasNext, updating, onPage, onSize }: {
  label: string; unit: string; page: number; size: number; total: number; hasNext: boolean;
  updating?: boolean; onPage: (page: number) => void; onSize: (size: number) => void;
}) {
  return <div className="report-toolbar report-pagination">
    <p className="number" role="status">{"共 " + total + " " + unit}{updating && " · 正在更新…"}</p>
    <nav className="report-actions" aria-label={label}>
      <Button variant="secondary" iconOnly aria-label="上一页" disabled={page === 1 || updating}
        onClick={() => onPage(page - 1)}><ChevronLeft aria-hidden="true" /></Button>
      <span className="number">{"第 " + page + " 页"}</span>
      <Button variant="secondary" iconOnly aria-label="下一页" disabled={!hasNext || updating}
        onClick={() => onPage(page + 1)}><ChevronRight aria-hidden="true" /></Button>
      <Select aria-label="每页条数" value={String(size)} options={[20, 50, 100].map((value) => ({
        value: String(value), label: String(value) + " " + unit,
      }))} onValueChange={(value) => onSize(Number(value))} />
    </nav>
  </div>;
}

export function ReportReadError({ title, error, retry, action }: {
  title: string; error: unknown; retry?: () => void; action?: ReactNode;
}) {
  return <EmptyState icon={CircleAlert} title={title} description={errorMessage(error)}
    action={action ?? (retry ? <Button variant="secondary" onClick={retry}>重试</Button> : undefined)} />;
}

export function DeleteConfirm({ kind, name, busy, error, focusOnClose, close, remove }: {
  kind: "模板" | "报告" | "简报计划" | "推送通道"; name: string; busy: boolean; error: unknown;
  focusOnClose: () => HTMLElement | null; close: () => void; remove: () => void;
}) {
  const cancel = useRef<HTMLButtonElement>(null);
  return <Dialog open title={"删除" + kind} description={"删除「" + name + "」后无法恢复。"}
    focusOnOpen={() => cancel.current} focusOnClose={focusOnClose}
    onOpenChange={(open) => { if (!open && !busy) close(); }}>
    <div className="overlay-form">
      <div className="overlay-body">
        {kind === "模板" && <p>历史报告会保留生成时保存的模板内容。</p>}
        {kind === "报告" && <p>报告正文和冻结的引用快照将一并删除。</p>}
        {kind === "简报计划" && <p>计划与运行记录将删除，已归档的报告会保留。</p>}
        {kind === "推送通道" && <p>已绑定的计划将移除此通道，历史推送记录会保留。</p>}
        <FormError message={error ? errorMessage(error) : undefined} />
      </div>
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={busy} onClick={close}>取消</Button>
        <Button variant="danger" loading={busy} loadingLabel="正在删除…" onClick={remove}>{"删除" + kind}</Button>
      </div>
    </div>
  </Dialog>;
}
