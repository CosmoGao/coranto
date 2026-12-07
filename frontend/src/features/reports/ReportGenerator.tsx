import { useQuery } from "@tanstack/react-query";
import { FileText, Square } from "lucide-react";
import { useDeferredValue, useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import type { ArticleFilters } from "../../api/reader";
import { templateQuery } from "../../api/reports";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select, Textarea } from "../../components/ui/Fields";
import { Card, FormError, Skeleton } from "../../components/ui/Surfaces";
import { BasketContents, useBasket } from "./Basket";
import { ExportReport, ReportReadError, strategyLabel } from "./ReportControls";
import { ReportMarkdown } from "./ReportMarkdown";
import { useReportGeneration } from "./useReportGeneration";

const TEMPORARY = "temporary";

export function LivePreview({ generation }: { generation: ReturnType<typeof useReportGeneration> }) {
  const { live, busy } = generation;
  const preview = useDeferredValue(live.markdown);
  if (live.status === "idle") return null;
  return <section className="report-preview" aria-label="报告生成预览">
    <div className="report-toolbar">
      <h2>报告正文</h2>
      {live.strategy && <span className="muted">{strategyLabel(live.strategy)}</span>}
    </div>
    {busy && <div role="status" className="report-progress">
      <p>{live.progress?.message ?? (live.status === "connecting" ? "正在准备选材与模板…" : "正在生成报告…")}</p>
      {live.progress?.stage === "map" && !!live.progress.total_batches && <progress aria-label="分批提炼进度"
        value={live.progress.completed_batches ?? 0} max={live.progress.total_batches} />}
    </div>}
    {live.status === "cancelled" && <p className="muted" role="status">{live.message}</p>}
    {(live.status === "failed" || live.status === "interrupted") && <FormError message={live.message} />}
    {preview && <ReportMarkdown markdown={busy ? preview : live.markdown} citations={live.citations} />}
    {live.status === "interrupted" && live.id && <Button variant="secondary" onClick={() => void generation.connect(live.id!)}>
      重新连接报告
    </Button>}
    {live.status === "completed" && live.id && <div className="report-actions">
      <span role="status">报告已归档。</span>
      <Link to={"/reports/" + live.id}>查看报告详情</Link>
      <ExportReport id={live.id} />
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
  const generatorHeading = useRef<HTMLHeadingElement>(null);
  const generation = useReportGeneration(userId);
  const count = basket.ids.size;
  const selectable = templates.data ?? [];
  const selectedTemplate = selection === TEMPORARY || selectable.some(({ id }) => id === selection)
    ? selection! : selectable[0]?.id ?? TEMPORARY;
  const { busy, live } = generation;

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
    if (selectedTemplate === TEMPORARY && !extra.trim()) {
      setExtraError("使用临时要求生成报告时，请填写具体要求。");
      return;
    }
    setExtraError("");
    void generation.connect({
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
        <details className="report-basket-preview">
          <summary className="number">{"选材篮 · " + (basket.query.data ? count + " 篇" : "读取中")}</summary>
          <BasketContents compact />
        </details>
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
        <FormError message={generation.cancelError || undefined} />
        <div className="report-actions">
          <Button type="submit" disabled={!count || !basket.available || templates.isPending || generation.cancelling}
            loading={busy} loadingLabel="正在生成…"><FileText aria-hidden="true" />生成报告</Button>
          {busy && live.id && <Button variant="secondary" loading={generation.cancelling} loadingLabel="正在取消…"
            onClick={() => void generation.cancel()}><Square aria-hidden="true" />取消生成</Button>}
        </div>
      </form>
    </Card>
    {live.status !== "idle" && <Card className="report-block"><LivePreview generation={generation} /></Card>}
  </div>;
}
