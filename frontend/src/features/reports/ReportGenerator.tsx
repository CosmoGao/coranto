import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, FileText, ShoppingBasket, Square } from "lucide-react";
import { useDeferredValue, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { api, errorMessage } from "../../api/client";
import type { ArticleFilters } from "../../api/reader";
import { canRetryReport, reportsKey, templateQuery, type CreateReport, type ReportCreated } from "../../api/reports";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select, Textarea } from "../../components/ui/Fields";
import { Card, FormError, Skeleton } from "../../components/ui/Surfaces";
import { BasketContents, useBasket } from "./Basket";
import { ExportReport, ReportReadError, RetryReport, strategyLabel } from "./ReportControls";
import { ReportMarkdown } from "./ReportMarkdown";
import { useReportGeneration } from "./useReportGeneration";

const TEMPORARY = "temporary";

export function LivePreview({ generation, userId, workbench = false }: {
  generation: ReturnType<typeof useReportGeneration>; userId: string; workbench?: boolean;
}) {
  const { live, busy } = generation;
  const preview = useDeferredValue(live.markdown);
  if (live.status === "idle") return null;
  return <section className="report-preview" aria-label="报告生成预览">
    <div className="report-toolbar">
      <h2>报告正文</h2>
      {live.strategy && <span className="muted">{strategyLabel(live.strategy)}</span>}
    </div>
    {busy && <div role="status" className="report-progress">
      <p>{live.progress?.message ?? (live.status === "pending" ? "报告已排队…" : "正在生成报告…")}</p>
      {live.progress?.stage === "map" && !!live.progress.total_batches && <progress aria-label="分批提炼进度"
        value={live.progress.completed_batches ?? 0} max={live.progress.total_batches} />}
    </div>}
    {live.status === "cancelled" && <p className="muted" role="status">{live.message}</p>}
    {(live.status === "failed" || live.status === "interrupted") && <FormError message={live.message} />}
    {preview && <ReportMarkdown markdown={busy ? preview : live.markdown} citations={live.citations} />}
    {live.id && <div className="report-actions">
      {live.status === "interrupted" && <Button variant="secondary" onClick={generation.reconnect}>重新连接报告</Button>}
      {workbench && live.attempt && canRetryReport(live.status) &&
        <RetryReport userId={userId} report={{ id: live.id, generation_attempt: live.attempt }} onRetried={generation.reconnect} />}
      {live.status === "completed" && <span role="status">报告已归档。</span>}
      {workbench && <Link to={"/reports/" + live.id}>查看报告详情</Link>}
      {live.status === "completed" && <ExportReport id={live.id} />}
    </div>}
  </section>;
}

export function ReportGenerator({ userId, filters, focus }: { userId: string; filters: ArticleFilters; focus: boolean }) {
  const basket = useBasket();
  const templates = useQuery(templateQuery(userId));
  const [selection, setSelection] = useState<string>();
  const [title, setTitle] = useState("");
  const [extra, setExtra] = useState("");
  const [clearAfter, setClearAfter] = useState(false);
  const [extraError, setExtraError] = useState("");
  const [basketOpen, setBasketOpen] = useState(false);
  const basketPanelId = useId();
  const generatorHeading = useRef<HTMLHeadingElement>(null);
  const cache = useQueryClient();
  const storageKey = "coranto:report-preview:" + userId;
  const [reportId, setReportId] = useState(() => {
    try { return window.sessionStorage.getItem(storageKey) ?? undefined; }
    catch { return undefined; }
  });
  const generation = useReportGeneration(userId, reportId);
  const create = useMutation({
    mutationFn: (body: CreateReport) => api<ReportCreated>("/reports", { method: "POST", body }),
    networkMode: "always",
    onSuccess: (created) => {
      setReportId(created.id);
      try { window.sessionStorage.setItem(storageKey, created.id); } catch { /* 当前页面仍可查看进度。 */ }
      void cache.invalidateQueries({ queryKey: [...reportsKey(userId), "history"] });
    },
  });
  const count = basket.ids.size;
  const selectable = templates.data ?? [];
  const selectedTemplate = selection === TEMPORARY || selectable.some(({ id }) => id === selection)
    ? selection! : selectable[0]?.id ?? TEMPORARY;
  const { live } = generation;
  const busy = create.isPending || generation.busy;

  useEffect(() => {
    if (!focus) return;
    const frame = requestAnimationFrame(() => {
      generatorHeading.current?.scrollIntoView({ block: "start" });
      generatorHeading.current?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [focus]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (selectedTemplate === TEMPORARY && !extra.trim()) {
      setExtraError("使用临时要求生成报告时，请填写具体要求。");
      return;
    }
    setExtraError("");
    create.mutate({
      title: title.trim() || undefined,
      template_id: selectedTemplate === TEMPORARY ? undefined : selectedTemplate,
      extra_instructions: extra.trim() || undefined,
      filter_snapshot: filters,
      clear_basket_after: clearAfter,
    });
  }

  return <div className="report-generator" id="report-generator">
    <Card className="report-block" aria-labelledby="report-generator-heading">
      <h2 id="report-generator-heading" tabIndex={-1} ref={generatorHeading}>生成报告</h2>
      <form className="report-generation-form" onSubmit={submit}>
        <div className="report-basket-bar">
          <div className="report-basket-bar-header">
            <span className="report-basket-summary number">
              <ShoppingBasket aria-hidden="true" />
              {"选材篮 · " + (basket.query.data ? count + " 篇" : "读取中")}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="compact"
              aria-expanded={basketOpen}
              aria-controls={basketPanelId}
              onClick={() => setBasketOpen((open) => !open)}
            >
              {basketOpen ? "收起" : "查看选材"}
              <ChevronDown aria-hidden="true" className={`report-chevron${basketOpen ? " report-chevron-open" : ""}`} />
            </Button>
          </div>
          <div id={basketPanelId} className="report-basket-panel" hidden={!basketOpen}>
            {basketOpen && <BasketContents compact />}
          </div>
        </div>
        {templates.isPending && <Skeleton label="正在加载提示词模板…" rows={2} />}
        {templates.isError && <ReportReadError title="无法加载提示词模板" error={templates.error} retry={() => void templates.refetch()} />}
        <Field label="提示词模板">{(field) => <Select {...field} value={selectedTemplate}
          disabled={busy || templates.isPending}
          options={[
            ...selectable.map((template) => ({
              value: template.id,
              label: (template.is_system ? "系统 · " : template.visibility === "shared" ? "团队 · " : "个人 · ") + template.name,
            })),
            { value: TEMPORARY, label: "仅使用临时要求" },
          ]} onValueChange={(value) => { setSelection(value); setExtraError(""); }} />}</Field>
        <Field label="报告标题（选填）">{(field) => <Input {...field} value={title} disabled={busy} maxLength={255}
          onChange={(event) => setTitle(event.target.value)} />}</Field>
        <Field label="临时追加要求" required={selectedTemplate === TEMPORARY} error={extraError}
          help="可指定关注点、报告语气或输出结构。">{(field) => <Textarea {...field} value={extra} disabled={busy}
            required={selectedTemplate === TEMPORARY} maxLength={4000}
            onChange={(event) => { setExtra(event.target.value); setExtraError(""); }} />}</Field>
        <Checkbox label="生成成功后移出本次所用选材" checked={clearAfter} disabled={busy}
          onCheckedChange={(checked) => setClearAfter(checked === true)} />
        {basket.query.data && count === 0 && <p className="muted">选材篮为空，请先加入要生成报告的文章。</p>}
        <FormError message={create.isError ? errorMessage(create.error) : generation.cancelError} />
        <div className="report-actions">
          <Button type="submit" disabled={!count || !basket.available || templates.isPending || generation.cancelling}
            loading={busy} loadingLabel="正在生成…"><FileText aria-hidden="true" />生成报告</Button>
          {!create.isPending && live.attempt && (generation.busy || live.status === "interrupted") &&
            <Button variant="secondary" loading={generation.cancelling} loadingLabel="正在取消…"
              onClick={generation.cancel}><Square aria-hidden="true" />取消生成</Button>}
        </div>
      </form>
    </Card>
    {live.status !== "idle" && <Card className="report-block"><LivePreview generation={generation} userId={userId} workbench /></Card>}
  </div>;
}
