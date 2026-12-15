import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, History, Sparkles } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError, errorMessage } from "../../api/client";
import {
  driftHealthQuery, formatParseRate, submitDriftAction, type DriftAction, type DriftHealth, type SpecChange,
} from "../../api/drift";
import { versionsQuery } from "../../api/scraper";
import { formatTime, isScraperSource, sourcesKey, type JobRun } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Overlay";
import { EmptyState, FormError, Skeleton, Table } from "../../components/ui/Surfaces";
import { PreviewSamples, RenderPlan } from "../scraper/SpecPreviewPanel";
import { SpecVersionsDrawer } from "../scraper/SpecVersionsDrawer";
import { DriftAlertBadge, hasDriftDetails, SourceHealthBadge } from "./SourceHealthBadge";

const RUN_STATUS = { queued: "排队中", running: "采集中", succeeded: "成功", failed: "失败", skipped: "跳过" };
const CHANGE_LABELS = { add: "新增", replace: "修改", remove: "移除" };

function jobStatus(run: JobRun) {
  if (run.status === "skipped" && !run.error_code) return "HTTP 304 · 未修改";
  return RUN_STATUS[run.status];
}

function RecentCaptures({ runs }: { runs: JobRun[] }) {
  return <section className="drift-section">
    <h3>近期采集记录</h3>
    {runs.length > 0 && <p className="drift-scroll-note muted">左右滚动可查看全部列。</p>}
    {runs.length ? <Table label="近期采集记录" caption="最近 15 次采集的匹配数、有效数和解析率">
      <thead><tr>
        <th scope="col" className="source-last-fetched">开始时间</th><th scope="col">状态</th>
        <th scope="col" className="number">列表匹配</th><th scope="col" className="number">有效解析</th><th scope="col" className="number">解析率</th>
      </tr></thead>
      <tbody>{runs.map((run) => <tr key={run.id}>
        <th scope="row" className="source-last-fetched">{formatTime(run.started_at)}</th>
        <td>{jobStatus(run)}{run.error_summary && <p className="source-error">{run.error_summary}</p>}</td>
        <td className="number">{run.parse_rate == null ? "—" : run.items_matched}</td>
        <td className="number">{run.parse_rate == null ? "—" : run.items_parsed}</td>
        <td className="number">{formatParseRate(run.parse_rate)}</td>
      </tr>)}</tbody>
    </Table> : <p className="muted">暂无采集记录。</p>}
  </section>;
}

function RepairDiff({ changes }: { changes: SpecChange[] }) {
  const renderValue = (value: unknown) => value == null ? "—" : JSON.stringify(value, null, 2);
  return <div className="drift-diff">
    <Table label="抓取规范差异" caption="修复前后抓取规范的字段差异">
      <thead><tr><th scope="col">字段路径</th><th scope="col">旧值</th><th scope="col">新值</th></tr></thead>
      <tbody>{changes.map((change) => <tr key={change.path}>
        <th scope="row"><code>{change.path}</code><p className="muted">{CHANGE_LABELS[change.op]}</p></th>
        <td><pre>{renderValue(change.old_value)}</pre></td>
        <td><pre>{renderValue(change.new_value)}</pre></td>
      </tr>)}</tbody>
    </Table>
  </div>;
}

function HealthMetrics({ data }: { data: DriftHealth }) {
  return <section className="drift-section">
    <div className="source-actions">
      <SourceHealthBadge status={data.health_status} />
      {data.drift_alert && <DriftAlertBadge alert={data.drift_alert} />}
    </div>
    <dl className="drift-metrics">
      <div><dt>历史基线</dt><dd className="number">{formatParseRate(data.baseline_parse_rate)}</dd></div>
      <div><dt>最近解析率</dt><dd className="number">{formatParseRate(data.last_parse_rate)}</dd></div>
      <div><dt>连续失败</dt><dd className="number">{data.consecutive_failures} 次</dd></div>
      <div><dt>连续空结果</dt><dd className="number">{data.consecutive_empty_runs} 次</dd></div>
      {isScraperSource(data.source_type) &&
        <div><dt>生效规范</dt><dd className="number">{data.active_spec_version === null ? "—" : `v${data.active_spec_version}`}</dd></div>}
    </dl>
  </section>;
}

export function DriftRepairDrawer({ sourceId, userId, close, focusOnClose }: {
  sourceId: string;
  userId: string;
  close: () => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const cache = useQueryClient();
  const options = driftHealthQuery(userId, sourceId);
  const health = useQuery(options);
  const [versions, setVersions] = useState(false);
  const [feedback, setFeedback] = useState("");
  const versionsButton = useRef<HTMLButtonElement>(null);
  const switchingDrawer = useRef(false);
  const change = useMutation({
    mutationFn: (action: DriftAction) => submitDriftAction(sourceId, action),
    onMutate: () => setFeedback(""),
    onSuccess: async (alert, action) => {
      if (action.kind === "apply") setFeedback(`已应用 v${alert.applied_spec_version}，已请求重新采集。`);
      if (action.kind === "dismiss") setFeedback("已忽略本次漂移告警。");
      if (action.kind === "diagnose") setFeedback("诊断已完成。");
      await Promise.all([
        cache.invalidateQueries({ queryKey: options.queryKey }),
        cache.invalidateQueries({ queryKey: sourcesKey(userId) }),
        cache.invalidateQueries({ queryKey: ["wall", userId] }),
        cache.invalidateQueries({ queryKey: versionsQuery(userId, sourceId).queryKey }),
      ]);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) void health.refetch();
    },
  });
  const data = health.data;
  const alert = data?.drift_alert;
  const ready = alert?.status === "proposal_ready";
  const fromVersion = alert?.proposed_from_version;
  const currentProposal = ready && fromVersion != null && fromVersion === data?.active_spec_version;
  const busy = change.isPending;
  const running = busy && change.variables?.kind;

  if (versions && data) {
    return <SpecVersionsDrawer sourceId={sourceId} userId={userId} name={data.source_title}
      healthStatus={data.health_status} canRollback={data.can_repair} focusOnClose={() => null}
      close={() => setVersions(false)} />;
  }

  return <Drawer open title="诊断与修复" description={data?.source_title ?? "信息源采集健康"}
    className="drift-repair-drawer" onOpenChange={(open) => { if (!open) close(); }}
    focusOnClose={() => switchingDrawer.current ? null : focusOnClose()}
    focusOnOpen={() => {
      if (!switchingDrawer.current) return null;
      switchingDrawer.current = false;
      return versionsButton.current;
    }}>
    <div className="overlay-body drift-body">
      {health.isPending && <Skeleton variant="list" rows={3} label="正在读取采集健康…" />}
      {health.isError && <EmptyState heading="h3" icon={CircleAlert}
        title="无法读取采集健康" description={errorMessage(health.error)}
        action={<Button variant="secondary" onClick={() => void health.refetch()}>重试</Button>} />}
      {!health.isError && data && <>
        <HealthMetrics data={data} />
        <section className="drift-section" aria-label="漂移诊断">
          {!data.can_repair && <p className="muted">公共源由管理员执行诊断与修复。</p>}
          <div className="source-actions">
            {hasDriftDetails(data.health_status, data.drift_alert) && <Button
              variant={ready ? "secondary" : "primary"} disabled={!data.can_repair || busy}
              loading={running === "diagnose"} loadingLabel="正在诊断…"
              onClick={() => change.mutate({ kind: "diagnose" })}>
              {isScraperSource(data.source_type) && <Sparkles aria-hidden="true" />}
              {alert?.diagnosis_summary ? "重新诊断" : isScraperSource(data.source_type) ? "发起 AI 诊断" : "发起诊断"}
            </Button>}
            {isScraperSource(data.source_type) && <Button ref={versionsButton} variant="secondary" disabled={busy}
              onClick={() => { switchingDrawer.current = true; setVersions(true); }}>
              <History aria-hidden="true" />版本历史与回滚
            </Button>}
            {alert && data.can_repair && <Button variant="ghost" disabled={busy}
              loading={running === "dismiss"} loadingLabel="正在忽略…"
              onClick={() => change.mutate({ kind: "dismiss", alert })}>忽略告警</Button>}
          </div>
          <p className="drift-feedback" role="status">
            {running === "diagnose" ? "正在探测信息源并检查近期采集记录…" : feedback}
          </p>
          <FormError message={change.isError ? errorMessage(change.error) : undefined} />
        </section>
        {alert?.diagnosis_summary && <section className="drift-section" aria-label="诊断结论">
          <h3>诊断结论</h3>
          <p>{alert.diagnosis_summary}</p>
          {!!alert.warnings.length && <ul className="studio-warnings" aria-label="诊断与试跑提示">
            {alert.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
          </ul>}
          {alert.studio_url && <Link className="button" data-variant="secondary"
            to={{ pathname: "/sources/studio", search: new URLSearchParams({ url: alert.studio_url }).toString() }}>
            前往抓取器工作室
          </Link>}
        </section>}
        {ready && <section className="drift-section drift-proposal">
          <h3>抓取规范差异</h3>
          {alert.change_summary && <p>{alert.change_summary}</p>}
          <p className="drift-scroll-note muted">左右滚动可查看完整差异。</p>
          <RepairDiff changes={alert.spec_diff} />
          {alert.proposed_spec && <RenderPlan spec={alert.proposed_spec} />}
          <h3>沙箱试跑样本</h3>
          <PreviewSamples samples={alert.preview_samples} heading="h4" />
          <div className="drift-apply">
            <p>{currentProposal
              ? `确认后将新增 v${fromVersion + 1} 并立即复抓。可从版本历史回滚到 v${fromVersion}。`
              : "生效规范已变更，请重新诊断后再应用。"}</p>
            <Button disabled={!data.can_repair || !currentProposal || busy}
              loading={running === "apply"} loadingLabel="正在应用…"
              onClick={() => change.mutate({ kind: "apply", alert })}>确认应用</Button>
          </div>
        </section>}
        <RecentCaptures runs={data.job_runs} />
      </>}
    </div>
  </Drawer>;
}
