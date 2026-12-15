import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, History } from "lucide-react";
import { useState } from "react";
import { api, ApiError, errorMessage } from "../../api/client";
import { versionsPath, versionsQuery, type ExtractorSpec, type SpecVersion } from "../../api/scraper";
import { driftHealthQuery } from "../../api/drift";
import { formatTime, sourcesKey, type Health } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError, Skeleton, Table } from "../../components/ui/Surfaces";
import { PreviewSamples, RenderPlan, SpecCode } from "./SpecPreviewPanel";
import "./scraper.css";

const ORIGINS: Record<SpecVersion["origin"], string> = {
  ai_generated: "AI 生成", ai_repaired: "AI 修复", manual_edited: "手动修改", rollback: "回滚",
};

function SpecComparison({ active, chosen }: { active: ExtractorSpec; chosen: ExtractorSpec }) {
  const fields = [...new Set([...Object.keys(active), ...Object.keys(chosen)])];
  const changed = fields.filter((field) => JSON.stringify(active[field]) !== JSON.stringify(chosen[field]));
  if (!changed.length) return <p className="muted">此版本的规则与当前版本一致。</p>;
  return <Table label="抓取规范差异" caption="当前规范和历史规范的字段差异">
    <thead><tr><th scope="col">字段</th><th scope="col">当前值</th><th scope="col">历史值</th></tr></thead>
    <tbody>{changed.map((field) => <tr key={field}>
      <th scope="row"><code>{field}</code></th>
      <td><pre>{JSON.stringify(active[field], null, 2) ?? "—"}</pre></td>
      <td><pre>{JSON.stringify(chosen[field], null, 2) ?? "—"}</pre></td>
    </tr>)}</tbody>
  </Table>;
}

export function SpecVersionsDrawer({ sourceId, name, healthStatus, userId, canRollback, close, focusOnClose }: {
  sourceId: string;
  name: string;
  healthStatus: Health;
  userId: string;
  canRollback: boolean;
  close: () => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const options = versionsQuery(userId, sourceId);
  const history = useQuery(options);
  const cache = useQueryClient();
  const [selected, setSelected] = useState<number>();
  const [working, setWorking] = useState(false);
  const [failure, setFailure] = useState("");
  const [feedback, setFeedback] = useState("");
  const active = history.data?.find((version) => version.is_active);

  async function rollback(version: number) {
    if (working) return;
    setWorking(true);
    setFailure("");
    setFeedback("");
    try {
      const next = await api<SpecVersion>(versionsPath(sourceId) + "/" + version + "/rollback", {
        method: "POST",
      });
      cache.setQueryData<SpecVersion[]>(options.queryKey, (old) =>
        [next, ...((old ?? []).filter((row) => row.version !== next.version).map((row) => ({ ...row, is_active: false })))]);
      setSelected(undefined);
      requestAnimationFrame(() => {
        const heading = document.getElementById("spec-version-" + next.version);
        heading?.closest(".overlay-body")?.scrollTo(0, 0);
        heading?.focus({ preventScroll: true });
      });
      void cache.invalidateQueries({ queryKey: options.queryKey });
      void cache.invalidateQueries({ queryKey: sourcesKey(userId) });
      void cache.invalidateQueries({ queryKey: driftHealthQuery(userId, sourceId).queryKey });
      setFeedback(`已回滚，新建 v${next.version} 并请求采集`);
    } catch (error) {
      setFailure(errorMessage(error));
    } finally {
      setWorking(false);
    }
  }

  return <Drawer open title="抓取规范版本历史" description={name} className="studio-version-drawer"
    onOpenChange={(open) => { if (!open && !working) close(); }} focusOnClose={focusOnClose}>
    <div className="overlay-body studio-stack">
      {feedback && <p className="studio-success" role="status">{feedback}</p>}
      {history.isPending && <Skeleton variant="list" rows={3} label="正在读取抓取规范版本…" />}
      {history.isError && <EmptyState icon={CircleAlert}
        title={history.error instanceof ApiError && history.error.status === 403 ? "无权查看版本历史" : "无法读取版本历史"}
        description={errorMessage(history.error)}
        action={<Button variant="secondary" onClick={() => void history.refetch()}>重新读取版本</Button>} />}
      {history.data?.length === 0 && <EmptyState icon={History} title="暂无规范版本" description="保存工作室草稿后会在这里显示版本。" />}
      {!canRollback && !!history.data?.length && <p className="muted">当前为只读。公共源由管理员执行规范回滚。</p>}
      {!!history.data?.length && <ol className="studio-version-list">
        {history.data.map((version) => <li key={version.version} className="studio-version">
          <div className="studio-panel-heading">
            <h3 id={"spec-version-" + version.version} className="number" tabIndex={-1}>v{version.version}</h3>
            {version.is_active && <Badge tone="success">生效中</Badge>}
          </div>
          <p className="muted number">{ORIGINS[version.origin]} · <time dateTime={version.created_at}>{formatTime(version.created_at)}</time>
            {version.parent_version !== null && ` · 源自 v${version.parent_version}`}</p>
          <p>{version.change_summary || "—"}</p>
          <RenderPlan spec={version.spec_json} />
          <SpecCode spec={version.spec_json} />
          {!version.is_active && active && <details className="studio-details">
            <summary>与当前版本对比</summary><SpecComparison active={active.spec_json} chosen={version.spec_json} />
          </details>}
          {version.sample_preview_json.length > 0 && <details className="studio-details">
            <summary>查看试跑样本</summary><PreviewSamples samples={version.sample_preview_json} heading="h4" />
          </details>}
          {canRollback && !version.is_active && (selected === version.version
            ? <div className="studio-rollback" role="group" aria-label={"确认回滚至 v" + version.version}>
              <p>将创建一个生效的新版本并保留现有历史。{healthStatus === "paused"
                ? "将立即验证一次，定时采集保持暂停。" : "保存后将立即请求一次采集。"}</p>
              <FormError message={failure} />
              <div className="source-actions">
                <Button variant="secondary" disabled={working} autoFocus onClick={() => {
                  setSelected(undefined);
                  setFailure("");
                  requestAnimationFrame(() => document.getElementById("rollback-" + version.version)?.focus());
                }}>取消回滚</Button>
                <Button loading={working} loadingLabel="正在回滚…" disabled={working}
                  onClick={() => void rollback(version.version)}>确认回滚至 v{version.version}</Button>
              </div>
            </div>
            : <div className="source-actions">
              <Button id={"rollback-" + version.version} variant="secondary" disabled={working}
                onClick={() => {
                  setSelected(version.version);
                  setFailure("");
                }}>回滚至 v{version.version}</Button>
            </div>)}
        </li>)}
      </ol>}
    </div>
  </Drawer>;
}
