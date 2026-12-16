import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import {
  CLI_ENGINE_LABELS, validRunnerConcurrency, type CLIUpdateRow, type CLIUpdates, type CLIUpgrade,
} from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Badge, Card, FormError, Skeleton } from "../../components/ui/Surfaces";

const base = "/admin/cli-runner";

type Result = { label: string; tone: "info" | "danger" | "warning" | "success"; detail?: string };

function outcome(row: CLIUpdateRow): Result {
  const job = row.upgrade;
  if (job.status === "running") {
    const target = job.target_version ?? row.target_version ?? "稳定版";
    return { label: "升级中", tone: "info", detail: `正在下载并校验 ${target}…` };
  }
  if (job.status === "failed") {
    const reason = job.error_message ?? "请重试升级。";
    return { label: "升级失败", tone: "danger", detail: `${reason} 原版本 ${row.current_version ?? "—"} 与凭据未受影响。` };
  }
  if (row.check_error) {
    return { label: "检查失败", tone: "warning", detail: "无法获取官方稳定版本，请重新检查更新。" };
  }
  if (row.update_available) return { label: "可升级", tone: "info" };
  if (job.status === "succeeded" && job.current_version === row.current_version) {
    return { label: "升级成功", tone: "success",
      detail: `已从 ${job.previous_version ?? "未安装"} 升级至 ${row.current_version}，原账号凭据保持有效。` };
  }
  return { label: "已是最新", tone: "success",
    detail: job.status === "up_to_date" ? `当前版本 ${row.current_version} 无需升级。` : undefined };
}

function RuntimeRow({ row, onStart }: { row: CLIUpdateRow; onStart: (job: CLIUpgrade) => Promise<void> }) {
  const name = CLI_ENGINE_LABELS[row.engine];
  const result = outcome(row);
  const retry = row.upgrade.status === "failed";
  const start = useMutation({
    mutationKey: ["admin", "cli-upgrade", row.engine, row.current_version],
    mutationFn: () => api<CLIUpgrade>(`${base}/engines/${row.engine}/upgrade`, { method: "POST" }),
    onSuccess: onStart,
  });
  return <div className="cli-runtime-row" role="group" aria-label={name}>
    <div className="cli-runtime-engine"><strong>{name}</strong><small>{row.engine === "grok_build" ? "grok" : row.engine}</small></div>
    <div className="cli-runtime-version"><small>当前版本</small><span className="number cli-version-value">{row.current_version ?? "未安装"}</span></div>
    <div className="cli-runtime-version"><small>目标版本</small><span className="number cli-version-value">{row.target_version ?? "获取失败"}</span></div>
    <div className="cli-runtime-status" role="status"><Badge tone={result.tone}>{result.label}</Badge>{result.detail && <p>{result.detail}</p>}</div>
    <Button variant="secondary" size="compact" aria-label={`${retry ? "重试升级" : "升级 CLI"}（${name}）`}
      loading={start.isPending || row.upgrade.status === "running"} loadingLabel="正在升级…"
      disabled={!row.update_available && !retry} onClick={() => start.mutate()}>{retry ? "重试升级" : "升级 CLI"}</Button>
    <FormError message={start.isError ? errorMessage(start.error) : undefined} />
  </div>;
}

export function CLIRuntimeCard({ userId, maxConcurrency }: { userId: string; maxConcurrency?: number | null }) {
  const client = useQueryClient();
  const notify = useToast();
  const key = ["admin", "cli-updates", userId] as const;
  const force = useRef(false);
  function syncServices(previous: CLIUpdates | undefined, report: CLIUpdates) {
    if (!report.healthy || !previous) return;
    const priorEngines = new Map(previous.engines?.map(row => [row.engine, row]));
    const completed = report.engines.filter(row => row.upgrade.status === "succeeded"
      && priorEngines.get(row.engine)?.upgrade.status === "running");
    if (completed.length) {
      notify(completed.map(row => `${CLI_ENGINE_LABELS[row.engine]} 已升级至 ${row.current_version}`).join("；"));
    }
    const versionChanged = report.engines.some(row => row.current_version !== priorEngines.get(row.engine)?.current_version);
    if (versionChanged || completed.length) {
      void client.invalidateQueries({ queryKey: ["admin", "cli-runner", userId] });
      void client.invalidateQueries({ queryKey: ["admin", "cli-auth", userId] });
    }
  }
  const query = useQuery<CLIUpdates>({
    queryKey: key, retry: false,
    refetchInterval: ({ state }) => state.data?.engines?.some(row => row.upgrade.status === "running") ? 1500 : false,
    queryFn: async ({ signal }): Promise<CLIUpdates> => {
      let previous = client.getQueryData<CLIUpdates>(key);
      const refresh = force.current;
      force.current = false;
      if (!refresh && previous?.engines?.some(row => row.upgrade.status === "running")) {
        const local = await api<CLIUpdates>(base + "/upgrades", { signal });
        if (!local.healthy) return local;
        syncServices(previous, local);
        if (local.engines.some(row => row.upgrade.status === "running")) {
          const engines = previous.engines.map(row => {
            const next = local.engines.find(item => item.engine === row.engine);
            if (!next) return row;
            return { ...row, current_version: next.current_version, upgrade: next.upgrade,
              update_available: row.update_available && next.current_version !== row.target_version };
          });
          return { ...previous, engines };
        }
        previous = local;
      }
      const report = await api<CLIUpdates>(base + "/updates" + (refresh ? "?refresh=true" : ""), { signal });
      syncServices(previous, report);
      return report;
    },
  });
  const offline = query.isError || query.data?.healthy === false;
  const timedOut = query.isError
    ? query.error instanceof ApiError && query.error.code === "CLI_RUNNER_TIMEOUT"
    : query.data?.healthy === false && query.data.code === "CLI_RUNNER_TIMEOUT";
  const globalConcurrency = !offline && validRunnerConcurrency(maxConcurrency) ? maxConcurrency : null;
  return <Card className="llm-results" role="region" aria-label="原生 CLI 运行环境">
    <div className="page-header">
      <div className="cli-runtime-header-copy">
        <h3>原生 CLI 运行环境</h3>
        <p>升级仅更新运行程序，已有服务可继续使用原账号凭据。</p>
        {globalConcurrency !== null && <div className="cli-runtime-concurrency">
          <Badge tone="info"><span className="number">当前 Runner 全局并发上限：{globalConcurrency}</span></Badge>
          <span className="cli-runtime-concurrency-note">
            可通过 <code className="cli-env-var">CORANTO_CLI_RUNNER_MAX_CONCURRENCY</code> 调整
          </span>
        </div>}
      </div>
      <Button variant="secondary" loading={query.isFetching && (offline || !query.data?.engines?.some(row => row.upgrade.status === "running"))}
        loadingLabel="正在检查…" onClick={() => {
          force.current = true;
          void query.refetch();
          if (offline) void client.invalidateQueries({ queryKey: ["admin", "cli-runner", userId] });
        }}>{offline ? "重新检测" : "检查更新"}</Button>
    </div>
    {query.isPending && <Skeleton label="正在获取 CLI 版本…" rows={4} variant="list" />}
    {offline && <p role="status">{timedOut ? "Runner 响应超时，请重新检测。" : "无法连接 Runner，请重新检测。"}</p>}
    {!offline && query.data?.engines?.map(row => <RuntimeRow key={row.engine} row={row} onStart={async job => {
      await client.cancelQueries({ queryKey: key });
      client.setQueryData<CLIUpdates>(key, data => data && { ...data,
        engines: data.engines.map(item => item.engine === row.engine ? { ...item, upgrade: job } : item) });
    }} />)}
  </Card>;
}
