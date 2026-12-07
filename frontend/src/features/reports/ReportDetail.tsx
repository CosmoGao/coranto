import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router";
import type { User } from "../../api/accounts";
import { ApiError } from "../../api/client";
import { reportOrigin, reportQuery } from "../../api/reports";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Badge, Card, FormError, Skeleton } from "../../components/ui/Surfaces";
import { ExportReport, ReportReadError, ReportStatusBadge, strategyLabel } from "./ReportControls";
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
  const query = useQuery({
    ...reportQuery(user.id, id),
    refetchInterval: ({ state }) => state.data?.status === "pending" || state.data?.status === "streaming" ? 3500 : false,
  });
  const generation = useReportGeneration(user.id);
  const back = <Link to={reportHistory} className="report-back"><ArrowLeft aria-hidden="true" />返回历史报告</Link>;
  if (!query.data) return <div className="report-page">
    {back}<h1>报告详情</h1>
    <Card>
      {query.isPending ? <Skeleton label="正在加载报告详情…" /> : <ReportReadError title="无法打开报告" error={query.error}
        retry={query.error instanceof ApiError && [401, 403, 404].includes(query.error.status) ? undefined : () => void query.refetch()} />}
    </Card>
  </div>;

  const report = query.data;
  const origin = reportOrigin(report.trigger_mode);
  const active = report.status === "pending" || report.status === "streaming";
  return <div className="report-page report-detail">
    {back}
    <header className="page-header">
      <h1>{report.title}</h1>
      {report.status === "completed" ? <ExportReport id={id} /> : active && !origin && <div className="report-actions">
        <Button loading={generation.busy} loadingLabel="正在连接…" onClick={() => void generation.connect(id)}>
          {report.status === "pending" ? "继续生成" : "连接生成进度"}
        </Button>
        {generation.busy && generation.live.id && <Button variant="secondary" loading={generation.cancelling}
          loadingLabel="正在取消…" onClick={() => void generation.cancel()}>取消生成</Button>}
      </div>}
    </header>
    <Card className="report-block">
      <h2>报告信息</h2>
      <dl className="report-meta">
        <div><dt>状态</dt><dd><ReportStatusBadge status={report.status} /></dd></div>
        {origin && <div><dt>报告来源</dt><dd><Badge>{origin}</Badge></dd></div>}
        <div><dt>提示词模板</dt><dd>{report.template_name}</dd></div>
        <div><dt>策略</dt><dd>{strategyLabel(report.synthesis_strategy)}</dd></div>
        <div><dt>文章数</dt><dd className="number">{report.article_count}</dd></div>
        <div><dt>创建时间</dt><dd>{formatTime(report.created_at)}</dd></div>
        <div><dt>结束时间</dt><dd>{formatTime(report.completed_at)}</dd></div>
        <div><dt>综合模型</dt><dd>{report.model_used ?? "—"}</dd></div>
        <div><dt>输入 / 输出 Token</dt><dd className="number">{report.prompt_tokens.toLocaleString("zh-CN")} / {report.completion_tokens.toLocaleString("zh-CN")}</dd></div>
        <div className="report-meta-wide"><dt>临时追加要求</dt><dd>{report.extra_instructions || "—"}</dd></div>
      </dl>
      {report.error_message && <p role="status" className={report.status === "failed" ? "field-error" : "muted"}>{report.error_message}</p>}
      <FormError message={generation.cancelError || undefined} />
    </Card>
    {report.status === "completed" ? <Card className="report-block report-reading">
      <h2>报告正文</h2>
      <ReportMarkdown markdown={report.content_markdown} citations={report.citations} />
      {report.invalid_citations_stripped > 0 &&
        <p className="muted">{"已移除 " + report.invalid_citations_stripped + " 处越界或无效引用。"}</p>}
    </Card> : generation.live.status !== "idle" && <Card className="report-block"><LivePreview generation={generation} /></Card>}
    {report.status === "completed" && <ReportDeliveries userId={user.id} reportId={id} />}
    <Card className="report-block">
      <h2>参考文献</h2>
      <ol className="report-references">
        {Object.entries(report.citations).map(([number, citation]) => <li key={number} value={Number(number)}>
          {citation.article_id ? <Link to={"/reader?article=" + citation.article_id}>{citation.title}</Link> : <strong>{citation.title}</strong>}
          {citation.title_translated && citation.title_translated !== citation.title && <p>{citation.title_translated}</p>}
          <p className="muted">{citation.source_name} · {formatTime(citation.published_at)}</p>
          {!citation.article_id && <p className="muted">原文已不可访问 · 选材快照</p>}
          {citation.one_liner && <p>{citation.one_liner}</p>}
          {!citation.article_id && citation.key_points.length > 0 &&
            <ul>{citation.key_points.map((point, index) => <li key={index}>{point}</li>)}</ul>}
        </li>)}
      </ol>
    </Card>
  </div>;
}
