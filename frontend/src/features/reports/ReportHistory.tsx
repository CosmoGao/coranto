import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive } from "lucide-react";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../../api/client";
import { canRetryReport, historyQuery, isReportActive, reportOrigin, reportsKey, type ReportSummary } from "../../api/reports";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Card, EmptyState, Skeleton, Table } from "../../components/ui/Surfaces";
import {
  DeleteConfirm, ExportReport, ReportPagination, ReportReadError, ReportStatusBadge, RetryReport, strategyLabel,
} from "./ReportControls";

export function ReportHistory({ userId }: { userId: string }) {
  const cache = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [deleting, setDeleting] = useState<ReportSummary | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const history = useQuery({
    ...historyQuery(userId, page, size),
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => state.data?.items.some(({ status }) =>
      isReportActive(status)) ? 4000 : false,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api<void>("/reports/" + id, { method: "DELETE" }),
    onSuccess: () => {
      setDeleting(null);
      if (page > 1 && history.data?.items.length === 1) setPage(page - 1);
      void cache.invalidateQueries({ queryKey: reportsKey(userId) });
      toast("报告已删除");
    },
  });
  return <Card className="report-block">
    <h2 tabIndex={-1} ref={title}>历史报告</h2>
    {history.isPending && <Skeleton label="正在加载历史报告…" />}
    {history.isError && <ReportReadError title="无法加载历史报告" error={history.error} retry={() => void history.refetch()} />}
    {history.data && <>
      {history.data.items.length ? <>
        <p className="muted report-history-scroll-hint">横向滚动可查看报告的完整记录和操作。</p>
        <Table label="历史报告列表" caption="报告归档">
          <thead><tr>
            <th scope="col">标题</th><th scope="col">模板</th><th scope="col">策略</th>
            <th scope="col" className="align-end">文章数</th><th scope="col">状态</th>
            <th scope="col">创建时间</th><th scope="col">操作</th>
          </tr></thead>
          <tbody>{history.data.items.map((report) =>
            <tr key={report.id}>
              <th scope="row"><Link to={"/reports/" + report.id}>{report.title}</Link>{reportOrigin(report.trigger_mode) &&
                <div className="muted">{reportOrigin(report.trigger_mode)}</div>}</th>
              <td>{report.template_name}</td><td>{strategyLabel(report.synthesis_strategy)}</td>
              <td className="number align-end">{report.article_count}</td><td><ReportStatusBadge status={report.status} /></td>
              <td><time dateTime={report.created_at}>{formatTime(report.created_at)}</time></td>
              <td><div className="report-actions">
                <Link to={"/reports/" + report.id} className="button" data-variant="ghost" data-size="compact" aria-label={"查看 " + report.title}>
                  <span className="button-content">查看</span>
                </Link>
                {report.status === "completed" && <ExportReport id={report.id} compact />}
                {canRetryReport(report.status) && <RetryReport userId={userId} report={report} compact
                  onRetried={(id) => { void navigate("/reports/" + id); }} />}
                {report.status !== "streaming" && <Button variant="ghost" size="compact" aria-label={"删除 " + report.title}
                  onClick={(event) => { opener.current = event.currentTarget; remove.reset(); setDeleting(report); }}>删除</Button>}
              </div></td>
            </tr>)}
          </tbody>
        </Table>
      </> : <EmptyState icon={Archive} title="暂无历史报告" description="生成报告后，可在此查看状态、引用快照和导出文件。"
        action={<Link to="/reports#report-generator">去生成报告</Link>} />}
      <ReportPagination label="历史报告分页" unit="份" page={page} size={size} total={history.data.total}
        hasNext={history.data.has_next} updating={history.isPlaceholderData} onPage={setPage}
        onSize={(value) => { setSize(value); setPage(1); }} />
    </>}
    {deleting && <DeleteConfirm kind="报告" name={deleting.title} busy={remove.isPending} error={remove.error}
      focusOnClose={() => opener.current?.isConnected ? opener.current : title.current}
      close={() => setDeleting(null)} remove={() => remove.mutate(deleting.id)} />}
  </Card>;
}
