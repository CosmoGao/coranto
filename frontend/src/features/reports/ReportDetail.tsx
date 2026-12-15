import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronDown, CircleAlert } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { User } from "../../api/accounts";
import { ApiError } from "../../api/client";
import { canRetryReport, isReportActive, reportOrigin, reportQuery } from "../../api/reports";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Badge, Card, FormError, Skeleton } from "../../components/ui/Surfaces";
import { ExportReport, ReportReadError, ReportStatusBadge, RetryReport, strategyLabel } from "./ReportControls";
import { ReportDeliveries } from "./ReportDeliveries";
import { LivePreview } from "./ReportGenerator";
import { ReportMarkdown } from "./ReportMarkdown";
import { useReportGeneration } from "./useReportGeneration";
import "./reports.css";

const reportHistory = "/reports?tab=history";

export function ReportDetail({ user }: { user: User }) {
  const { id = "" } = useParams();
  return <ReportDetailView key={id} id={id} user={user} />;
}

function ReportDetailView({ user, id }: { user: User; id: string }) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const query = useQuery({
    ...reportQuery(user.id, id),
    refetchInterval: ({ state }) => isReportActive(state.data?.status) ? 3500 : false,
  });
  const active = isReportActive(query.data?.status);
  const generation = useReportGeneration(user.id, active ? id : undefined);
  const back = <Link to={reportHistory} className="report-back"><ArrowLeft aria-hidden="true" />返回历史报告</Link>;
  if (!query.data) return <div className="report-page report-detail report-publication">
    <div className="report-detail-topbar">{back}</div>
    <header className="report-masthead">
      <h1>报告详情</h1>
    </header>
    <Card className="report-block">
      {query.isPending ? <Skeleton label="正在加载报告详情…" variant="article" /> : <ReportReadError title="无法打开报告" error={query.error}
        retry={query.error instanceof ApiError && [401, 403, 404].includes(query.error.status) ? undefined : () => void query.refetch()} />}
    </Card>
  </div>;

  const report = query.data;
  const origin = reportOrigin(report.trigger_mode);
  const citations = Object.entries(report.citations);
  return <div className="report-page report-detail report-publication">
    <div className="report-detail-topbar">
      {back}
      <div className="report-actions">
        {report.status === "completed" && <ExportReport id={id} />}
        {canRetryReport(report.status) && <RetryReport userId={user.id} report={report} />}
        {active && generation.live.attempt && <Button variant="secondary" loading={generation.cancelling}
          loadingLabel="正在取消…" onClick={generation.cancel}>取消生成</Button>}
      </div>
    </div>
    <header className="report-masthead">
      <h1>{report.title}</h1>
      <div className="report-byline-row">
        <div className="report-byline">
          <ReportStatusBadge status={report.status} />
          {origin && <Badge>{origin}</Badge>}
          <span className="report-byline-item">{report.template_name}</span>
          <span className="report-byline-sep" aria-hidden="true">·</span>
          <span className="report-byline-item number">{report.article_count} 篇素材</span>
          <span className="report-byline-sep" aria-hidden="true">·</span>
          <time className="report-byline-item" dateTime={report.created_at}>{formatTime(report.created_at)}</time>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="compact"
          className="report-details-toggle"
          aria-expanded={detailsOpen}
          aria-controls="report-generation-details"
          onClick={() => setDetailsOpen((open) => !open)}
        >
          生成详情
          <ChevronDown aria-hidden="true" className={`report-chevron${detailsOpen ? " report-chevron-open" : ""}`} />
        </Button>
      </div>
    </header>
    {report.error_message && (report.status === "failed"
      ? <p role="status" className="form-error"><CircleAlert aria-hidden="true" />{report.error_message}</p>
      : <p role="status" className="muted report-status-note">{report.error_message}</p>)}
    <FormError message={generation.cancelError} />
    <section
      id="report-generation-details"
      aria-label="生成详情"
      className="card report-generation-details"
      hidden={!detailsOpen}
    >
      {detailsOpen && <dl className="report-meta">
        <div><dt>策略</dt><dd>{strategyLabel(report.synthesis_strategy)}</dd></div>
        <div><dt>创建时间</dt><dd>{formatTime(report.created_at)}</dd></div>
        <div><dt>结束时间</dt><dd>{formatTime(report.completed_at)}</dd></div>
        <div><dt>综合模型</dt><dd>{report.model_used ?? "—"}</dd></div>
        <div><dt>输入 / 输出 Token</dt><dd className="number">{report.prompt_tokens.toLocaleString("zh-CN")} / {report.completion_tokens.toLocaleString("zh-CN")}</dd></div>
        <div className="report-meta-wide"><dt>临时追加要求</dt><dd>{report.extra_instructions || "—"}</dd></div>
      </dl>}
    </section>
    {report.status === "completed" ? <article className="card report-block report-reading" aria-labelledby="report-body-heading">
      <h2 id="report-body-heading" className="visually-hidden">报告正文</h2>
      <ReportMarkdown markdown={report.content_markdown} citations={report.citations} />
      {report.invalid_citations_stripped > 0 &&
        <p className="muted report-stripped-note">{"已移除 " + report.invalid_citations_stripped + " 处越界或无效引用。"}</p>}
    </article> : active && <Card className="report-block report-reading"><LivePreview generation={generation} userId={user.id} /></Card>}
    <Card className="report-block report-references-card">
      <h2>参考文献</h2>
      {citations.length > 0 ? <ol className="report-references">
        {citations.map(([number, citation]) => <li key={number} value={Number(number)}>
          <div className="report-reference-title">
            {citation.article_id ? <Link to={"/reader?article=" + citation.article_id}>{citation.title}</Link> : <strong>{citation.title}</strong>}
          </div>
          {citation.title_translated && citation.title_translated !== citation.title && <p className="report-reference-translated">{citation.title_translated}</p>}
          <p className="muted report-reference-meta">{citation.source_name} · {formatTime(citation.published_at)}</p>
          {!citation.article_id && <p className="muted report-reference-snapshot">原文已不可访问 · 选材快照</p>}
          {citation.one_liner && <p className="report-reference-summary">{citation.one_liner}</p>}
          {!citation.article_id && citation.key_points.length > 0 &&
            <ul className="report-reference-points">{citation.key_points.map((point, index) => <li key={index}>{point}</li>)}</ul>}
        </li>)}
      </ol> : <p className="muted">本报告未包含可核验参考文献。</p>}
    </Card>
    {report.status === "completed" && <ReportDeliveries userId={user.id} reportId={id} />}
  </div>;
}
