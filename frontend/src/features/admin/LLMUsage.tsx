import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Activity, ChevronLeft, ChevronRight, CircleAlert } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { UserPage } from "../../api/accounts";
import { sharedQuotaKey, type SharedQuotaView, type UsagePage, type UsageTask } from "../../api/ai";
import { api, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Field, Input, Select } from "../../components/ui/Fields";
import { Badge, Card, EmptyState, Skeleton, Table } from "../../components/ui/Surfaces";
import { formatSharedQuotaUsage, sharedQuotaBadge } from "./SharedQuotaCard";

const TASKS: Record<UsageTask, string> = {
  enrich: "文章加工", translate_full: "全文翻译", report_direct: "直接生成报告",
  report_map: "分批提炼", report_reduce: "报告综合", health_check: "连通测试",
  scraper_generate: "抓取规范生成", scraper_refine: "抓取规范微调", scraper_repair: "漂移修复",
  embed: "文章向量化",
};
const TIERS = { light: "轻量", reasoning: "推理", embedding: "向量模型" };
const STATUSES = { running: "调用中", ok: "成功", error: "失败", quota_blocked: "配额拦截" };
const SCOPES = [{ value: "all", label: "全部归属" }, { value: "user", label: "个人用量" }, { value: "system_shared", label: "共享加工" }];
const EMPTY = { user_id: "all", billed_scope: "all", task_type: "all", model_tier: "all", date_from: "", date_to: "" };
const number = new Intl.NumberFormat("zh-CN");

export function LLMUsage({
  userId,
  onAdjustSharedQuota,
}: {
  userId: string;
  onAdjustSharedQuota?: () => void;
}) {
  const [draft, setDraft] = useState(EMPTY);
  const [filters, setFilters] = useState(EMPTY);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [dateError, setDateError] = useState("");
  const isSharedScope = filters.billed_scope === "system_shared";
  const sharedQuota = useQuery({
    queryKey: [...sharedQuotaKey, userId],
    queryFn: ({ signal }) => api<SharedQuotaView>("/admin/shared-quota", { signal }),
    enabled: isSharedScope,
    retry: false,
  });
  const users = useQuery({
    queryKey: ["admin", "audit-users", userId],
    queryFn: async ({ signal }) => {
      const choices: { value: string; label: string }[] = [];
      let page = 1;
      while (true) {
        const result = await api<UserPage>(`/admin/users?page_size=100&page=${page++}&sort=name_asc`, { signal });
        choices.push(...result.items.map((user) => ({ value: user.id, label: `${user.display_name} · @${user.username}` })));
        if (!result.has_next) return choices;
      }
    },
    retry: false,
  });
  const audit = useQuery({
    queryKey: ["admin", "llm-usage", userId, filters, page, size],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ page: String(page), page_size: String(size) });
      for (const [key, value] of Object.entries(filters)) if (value && value !== "all") params.set(key, value);
      return api<UsagePage>(`/admin/llm-usage?${params}`, { signal });
    },
    placeholderData: keepPreviousData, retry: false,
  });

  function field(key: keyof typeof draft, value: string) {
    setDraft((current) => ({
      ...current, [key]: value,
      ...(key === "billed_scope" && value === "system_shared" ? { user_id: "all" } : {}),
      ...(key === "user_id" && value !== "all" ? { billed_scope: "user" } : {}),
    }));
    if (key.startsWith("date_")) setDateError("");
  }

  function apply(event: FormEvent) {
    event.preventDefault();
    if (draft.date_from && draft.date_to && draft.date_from > draft.date_to) {
      setDateError("结束日期须晚于或等于开始日期。");
      document.querySelector<HTMLInputElement>('input[name="llm-date-to"]')?.focus();
      return;
    }
    setPage(1);
    setFilters(draft);
  }

  function reset() {
    setDraft(EMPTY);
    setFilters(EMPTY);
    setPage(1);
    setDateError("");
  }

  function account(entry: { user_id: string | null; billed_scope: string }) {
    if (entry.billed_scope === "system_shared") return "共享加工";
    return users.data?.find(({ value }) => value === entry.user_id)?.label ?? entry.user_id ?? "账号已删除";
  }

  return <section className="admin-page" aria-labelledby="usage-title">
    <header className="page-header"><div><h2 id="usage-title">Token 用量审计</h2><p>按 UTC 日期查看模型用量与配额拦截。</p></div></header>
    <Card className="llm-results">
      <form className="usage-filters" onSubmit={apply} aria-label="筛选 Token 用量">
        <Field label="计费归属">
          {(props) => <Select {...props} value={draft.billed_scope} options={SCOPES} onValueChange={(v) => field("billed_scope", v)} />}
        </Field>
        <Field label="用户" error={users.isError ? errorMessage(users.error) : undefined}>
          {(props) => <Select {...props} value={draft.user_id} disabled={users.isPending || users.isError || draft.billed_scope === "system_shared"}
            onValueChange={(v) => field("user_id", v)} options={[{ value: "all", label: "全部用户" }, ...users.data ?? []]} />}
        </Field>
        <Field label="任务类型">
          {(props) => <Select {...props} value={draft.task_type} onValueChange={(v) => field("task_type", v)}
            options={[{ value: "all", label: "全部任务" }, ...Object.entries(TASKS).map(([value, label]) => ({ value, label }))]} />}
        </Field>
        <Field label="模型档位">
          {(props) => <Select {...props} value={draft.model_tier} onValueChange={(v) => field("model_tier", v)}
            options={[{ value: "all", label: "全部档位" }, ...Object.entries(TIERS).map(([value, label]) => ({ value, label }))]} />}
        </Field>
        <Field label="开始日期（UTC）">
          {(props) => <Input {...props} type="date" value={draft.date_from} onChange={(e) => field("date_from", e.target.value)} />}
        </Field>
        <Field label="结束日期（UTC）" error={dateError}>
          {(props) => <Input {...props} name="llm-date-to" type="date" value={draft.date_to} onChange={(e) => field("date_to", e.target.value)} />}
        </Field>
        <div className="llm-actions">
          <Button type="submit" variant="secondary">应用</Button>
          <Button variant="ghost" onClick={reset}>重置</Button>
          {users.isError && <Button variant="ghost" onClick={() => void users.refetch()}>重试用户列表</Button>}
        </div>
      </form>
      {audit.isPending && <Skeleton label="正在加载用量记录…" variant="table" />}
      {audit.isError && <EmptyState heading="h3" icon={CircleAlert} title="无法加载用量记录" description={errorMessage(audit.error)}
        action={<Button variant="secondary" onClick={() => void audit.refetch()}>重试</Button>} />}
      {audit.data && <div className="usage-results" aria-busy={audit.isFetching}>
        {isSharedScope && (
          <div className="shared-quota-audit-bar" role="region" aria-label="当前共享加工日配额">
            <div className="shared-quota-audit-info">
              {sharedQuota.isPending && <span className="muted">正在读取共享加工日配额…</span>}
              {sharedQuota.isError && !sharedQuota.data && (
                <span className="muted">暂无法读取共享加工日配额（{errorMessage(sharedQuota.error)}）</span>
              )}
              {sharedQuota.data && (() => {
                const badge = sharedQuotaBadge(sharedQuota.data);
                return (
                  <>
                    <Badge tone={badge.tone}>{badge.label}</Badge>
                    <span>
                      今日共享已用（UTC <span className="number">{sharedQuota.data.usage_date_utc}</span>）：
                      <strong className="number">{formatSharedQuotaUsage(sharedQuota.data)}</strong>
                    </span>
                    <span className="muted">
                      来源：{sharedQuota.data.source === "database" ? "页面自定义" : "环境变量默认"}
                    </span>
                  </>
                );
              })()}
            </div>
            <div className="shared-quota-audit-actions">
              {sharedQuota.isError && !sharedQuota.data && (
                <Button variant="ghost" size="compact" onClick={() => void sharedQuota.refetch()}>重试</Button>
              )}
              {onAdjustSharedQuota && (
                <Button variant="secondary" size="compact" onClick={onAdjustSharedQuota}>调整共享配额</Button>
              )}
            </div>
          </div>
        )}
        <dl className="usage-totals">
          <div><dt>总 Token</dt><dd className="number">{number.format(audit.data.summary.total_tokens)}</dd></div>
          <div><dt>输入 / 输出 Token</dt><dd className="number">{number.format(audit.data.summary.prompt_tokens)} / {number.format(audit.data.summary.completion_tokens)}</dd></div>
          <div><dt>调用 / 失败</dt><dd className="number">{number.format(audit.data.summary.calls)} / {number.format(audit.data.summary.errors)}</dd></div>
          <div><dt>配额拦截</dt><dd className="number">{number.format(audit.data.summary.quota_blocked)}</dd></div>
        </dl>
        {!!audit.data.groups.length && <details className="usage-groups">
          <summary>按日、计费方、任务和档位汇总</summary>
          <Table label="分组用量汇总" caption="按 UTC 日期、用户、任务和模型档位汇总">
            <thead><tr><th scope="col">日期</th><th scope="col">计费方</th><th scope="col">任务与档位</th>
              <th scope="col" className="number">总 Token</th><th scope="col" className="number">配额拦截</th></tr></thead>
            <tbody>{audit.data.groups.map((group) => <tr key={[group.day, group.billed_scope, group.user_id, group.task_type, group.model_tier].join("/")}>
              <td className="usage-time number">{group.day}</td><td>{account(group)}</td><td>{TASKS[group.task_type]} · {TIERS[group.model_tier]}</td>
              <td className="number">{number.format(group.total_tokens)}</td><td className="number">{number.format(group.quota_blocked)}</td>
            </tr>)}</tbody>
          </Table>
        </details>}
        {!!audit.data.items.length && <p className="usage-overflow-hint">横向滚动用量表可查看全部列。</p>}
        {audit.data.items.length ? <Table label="用量记录" caption="模型调用及配额拦截记录">
          <thead><tr><th scope="col">时间（本地）</th><th scope="col">计费方</th><th scope="col">任务 / 模型</th>
            <th scope="col" className="number">输入 / 输出 / 总 Token</th><th scope="col">结果</th></tr></thead>
          <tbody>{audit.data.items.map((entry) => <tr key={entry.id}>
            <td className="usage-time number">{formatTime(entry.created_at)}</td><td>{account(entry)}</td>
            <td>{TASKS[entry.task_type]}<div className="muted">{TIERS[entry.model_tier]} · {entry.model_name}</div></td>
            <td className="number">{[entry.prompt_tokens, entry.completion_tokens, entry.total_tokens].map((value) => number.format(value)).join(" / ")}</td>
            <td><Badge tone={entry.status === "ok" ? "success" : entry.status === "error" ? "danger" : "warning"}>{STATUSES[entry.status]}</Badge>
              {entry.latency_ms !== null && <div className="muted number">{entry.latency_ms} ms</div>}</td>
          </tr>)}</tbody>
        </Table> : <EmptyState heading="h3" icon={Activity} title="暂无匹配的用量记录" description="可调整筛选条件，或等待模型调用入账。" />}
        {(audit.data.total > 0 || page > 1) && <div className="usage-pagination" aria-label="审计分页">
          <span className="number" role="status">{audit.isFetching ? "正在更新…" : `共 ${audit.data.total} 条`}</span>
          <Button variant="secondary" iconOnly aria-label="上一页" disabled={page === 1 || audit.isPlaceholderData}
            onClick={() => setPage(page - 1)}><ChevronLeft aria-hidden="true" /></Button>
          <span className="number">第 {page} 页</span>
          <Button variant="secondary" iconOnly aria-label="下一页" disabled={!audit.data.has_next || audit.isPlaceholderData}
            onClick={() => setPage(page + 1)}><ChevronRight aria-hidden="true" /></Button>
          <Select aria-label="每页记录数" value={String(size)} onValueChange={(value) => { setSize(Number(value)); setPage(1); }}
            options={[20, 50, 100].map((value) => ({ value: String(value), label: `${value} 条` }))} />
        </div>}
      </div>}
    </Card>
  </section>;
}
