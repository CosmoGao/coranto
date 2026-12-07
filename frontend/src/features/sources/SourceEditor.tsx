import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CircleAlert, Radio, Search, Sparkles } from "lucide-react";
import { useCallback, useRef, useState, type FormEvent } from "react";
import { Link, useBeforeUnload, useBlocker, useNavigate, useParams, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import {
  formatTime, groupQuery, parseSourceCredentials, providerNames, sourceNames, sourceQuery, sourcesKey,
  type Choice, type FeedCandidate, type Source, type SourceType,
} from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { PermissionPage } from "../WorkspacePages";
import { SpecVersionsDrawer } from "../scraper/SpecVersionsDrawer";

type Draft = {
  kind: SourceType; title: string; feed: string; site: string; discoveryUrl: string;
  visibility: Source["visibility"]; interval: string; paused: boolean;
  group: string; keywords: string; domains: string; provider: string; maxResults: string;
  headers: string; cookies: string; clear: boolean;
};
function initialValues(source?: Source, prefill = ""): Draft {
  return {
    kind: source?.source_type ?? "rss", title: source?.title ?? "",
    feed: source?.feed_url ?? prefill, site: source?.site_url ?? "", discoveryUrl: "",
    visibility: source?.visibility ?? "shared", interval: String(source?.fetch_interval_minutes ?? 30),
    paused: source?.health_status === "paused", group: source?.subscription.group_id ?? "none",
    keywords: source?.config_json.keywords ?? "", domains: source?.config_json.site_domains?.join(", ") ?? "",
    provider: source?.config_json.search_provider_id ?? "default",
    maxResults: String(source?.config_json.max_results_per_run ?? 10),
    headers: "", cookies: "", clear: false,
  };
}

export function SourceEditor({ user }: { user: User }) {
  const { id } = useParams();
  const [params] = useSearchParams();
  const source = useQuery({ ...sourceQuery(user.id, id ?? ""), enabled: !!id });
  if (id && source.isPending) return <div className="content"><Skeleton label="正在读取信息源…" /></div>;
  if (id && source.isError) return (
    <div className="content">
      <Card><EmptyState icon={CircleAlert} heading="h1" title="无法打开信息源" description={errorMessage(source.error)}
        action={<Link className="button" data-variant="secondary" to="/sources">返回信息源</Link>} /></Card>
    </div>
  );
  if (source.data?.visibility === "shared" && user.role !== "admin") return <PermissionPage />;
  const prefill = id ? "" : params.get("url") ?? "";
  return <Editor key={id ?? prefill} user={user} source={source.data} prefill={prefill} />;
}

function Editor({ user, source, prefill }: { user: User; source?: Source; prefill: string }) {
  const navigate = useNavigate();
  const notify = useToast();
  const cache = useQueryClient();
  const groups = useQuery({ ...groupQuery(user.id), enabled: !source });
  const [initial] = useState(() => initialValues(source, prefill));
  const [draft, setDraft] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [feeds, setFeeds] = useState<FeedCandidate[] | null>(null);
  const [hiddenFeeds, setHiddenFeeds] = useState(0);
  const [formError, setFormError] = useState("");
  const [discoveryError, setDiscoveryError] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [showVersions, setShowVersions] = useState(false);
  const versionsAction = useRef<HTMLButtonElement>(null);
  const declarative = draft.kind === "ai_declarative";
  const credentials = () => parseSourceCredentials({ headers: draft.headers, cookies: draft.cookies });
  const allowed = useRef(false);
  const isDirty = Object.keys(draft).some((field) => draft[field as keyof Draft] !== initial[field as keyof Draft]);
  const protect = useBlocker(() => isDirty && !allowed.current);
  useBeforeUnload(useCallback((event) => {
    if (isDirty && !allowed.current) {
      event.preventDefault();
      event.returnValue = "";
    }
  }, [isDirty]));

  const providers = useQuery({
    queryKey: [...sourcesKey(user.id), "providers"],
    queryFn: ({ signal }) => api<Choice[]>("/sources/search-providers", { signal }),
    enabled: draft.kind === "search",
    retry: false,
  });

  function change<K extends keyof Draft>(field: K, value: Draft[K], fieldError: string = field) {
    setDraft((old) => ({ ...old, [field]: value }));
    setErrors((old) => ({ ...old, [fieldError]: "" }));
  }

  async function discover() {
    if (discovering || !draft.discoveryUrl.trim()) return;
    setDiscovering(true);
    setDiscoveryError("");
    setFeeds(null);
    try {
      const response = await api<{ candidates: FeedCandidate[]; hidden_candidates: number }>("/sources/discover", {
        method: "POST", body: { url: draft.discoveryUrl, credentials: draft.clear ? undefined : credentials() },
      });
      setFeeds(response.candidates);
      setHiddenFeeds(response.hidden_candidates);
    } catch (error) {
      setDiscoveryError(errorMessage(error));
      if (error instanceof ApiError) setErrors(error.fields);
    } finally {
      setDiscovering(false);
    }
  }

  function chooseFeed(feed: FeedCandidate) {
    setDraft((old) => ({
      ...old, feed: feed.use_input_url ? old.discoveryUrl : feed.feed_url ?? "",
      title: old.title || feed.title,
      visibility: feed.use_input_url ? "private" : old.visibility,
    }));
    setErrors((old) => ({ ...old, feed_url: "" }));
    notify("已填入 Feed 地址", "info");
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (saving || discovering) return;
    setSaving(true);
    setFormError("");
    setErrors({});
    try {
      const searchChanged = !source || (["keywords", "domains", "provider", "maxResults"] as const)
        .some((field) => draft[field] !== initial[field]);
      const body = {
        ...(source ? {} : { source_type: draft.kind, group_id: draft.group === "none" ? null : draft.group }),
        title: draft.title.trim(), visibility: draft.visibility,
        fetch_interval_minutes: Number(draft.interval),
        ...(source ? { paused: draft.paused, clear_credentials: draft.clear } : {}),
        ...(draft.kind === "rss" ? {
          feed_url: draft.feed.trim() || undefined,
          credentials: draft.clear ? undefined : credentials(),
          ...(draft.site !== initial.site ? { site_url: draft.site.trim() || null } : {}),
        } : declarative ? { credentials: draft.clear ? undefined : credentials() } : searchChanged ? {
          config_json: {
            keywords: draft.keywords.trim(), site_domains: draft.domains.split(/[,，\s]+/).filter(Boolean),
            search_provider_id: draft.provider === "default" ? null : draft.provider,
            max_results_per_run: Number(draft.maxResults),
          },
        } : {}),
      };
      await api<Source>(source ? "/sources/" + source.id : "/sources", {
        method: source ? "PATCH" : "POST", body,
      });
      allowed.current = true;
      notify(source ? "信息源已保存" : "订阅已保存");
      void cache.invalidateQueries({ queryKey: sourcesKey(user.id) });
      void navigate("/sources");
    } catch (error) {
      setFormError(errorMessage(error));
      if (error instanceof ApiError) setErrors(error.fields);
    } finally {
      setSaving(false);
    }
  }

  const providerOptions = [
    { value: "default", label: "使用默认服务" },
    ...(providers.data ?? []).map((item) => ({ value: item.id, label: item.name + " · " + providerNames[item.provider_type] })),
  ];
  if (draft.provider !== "default" && !providerOptions.some(({ value }) => value === draft.provider)) {
    providerOptions.push({ value: draft.provider, label: "当前服务未启用" });
  }

  return (
    <form className="source-form" onSubmit={(event) => void save(event)}>
      <header className="content source-form-header">
        <Link to="/sources" className="inline-link"><ArrowLeft aria-hidden="true" />返回信息源</Link>
        <h1>{source ? "编辑信息源" : "新增信息源"}</h1>
        <p className="muted">{source ? "管理采集周期和来源设置。" : "订阅 RSS、Atom 或定时网页搜索。"}</p>
      </header>
      <div className="source-form-scroll">
        <div className="content source-form-fields">
          <FormError message={formError} />
          <section className="source-fieldset" aria-labelledby="source-basics">
            <h2 id="source-basics">基本设置</h2>
            {!source && <Field label="来源类型">
              {(props) => <Select {...props} value={draft.kind}
                onValueChange={(kind) => change("kind", kind as SourceType)}
                options={(["rss", "search"] as const).map((value) => ({ value, label: sourceNames[value] }))} />}
            </Field>}
            <Field label="名称" required error={errors.title}>
              {(props) => <Input {...props} required maxLength={255} value={draft.title}
                onChange={(event) => change("title", event.target.value)} />}
            </Field>
            <div className="source-field-pair">
              <Field label="采集周期（分钟）" required error={errors.fetch_interval_minutes}>
                {(props) => <Input {...props} type="number" min={10} max={2147483647} required value={draft.interval}
                  onChange={(event) => change("interval", event.target.value, "fetch_interval_minutes")} />}
              </Field>
              <Field label="可见性" help={declarative ? "可见性在工作室建源时设置。" : source?.visibility === "private" ? "私有源仅本人可访问。"
                : source ? "选为私有时，会为你的订阅建立私有副本。" : "含凭据的源会自动设为私有。"}>
                {(props) => <Select {...props} value={draft.visibility}
                  disabled={declarative || source?.visibility === "private"}
                  onValueChange={(value) => change("visibility", value as Source["visibility"])}
                  options={[{ value: "shared", label: "公开 · 共享采集" }, { value: "private", label: "私有 · 仅自己" }]} />}
              </Field>
            </div>
            {!source && <Field label="订阅分组" error={groups.isError ? "无法读取分组，请刷新重试。" : undefined}>
              {(props) => <Select {...props} value={draft.group} onValueChange={(value) => change("group", value)}
                options={[{ value: "none", label: "未分组" }, ...(groups.data ?? []).map((item) => ({ value: item.id, label: item.name }))]} />}
            </Field>}
            {source && <Checkbox label="暂停采集" checked={draft.paused}
              onCheckedChange={(checked) => change("paused", checked === true)} />}
          </section>
          {draft.kind === "rss" ? (
            <section className="source-fieldset" aria-labelledby="rss-settings">
              <h2 id="rss-settings"><Radio aria-hidden="true" />RSS / Atom</h2>
              <Field label="发现 Feed 的网址" help="可填写网站首页或已有的 Feed 地址。" error={discoveryError || errors.url}>
                {(props) => <div className="source-input-action">
                  <Input {...props} inputMode="url" value={draft.discoveryUrl} maxLength={2048}
                    onChange={(event) => { change("discoveryUrl", event.target.value); setFeeds(null); setDiscoveryError(""); }}
                    onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); void discover(); } }} />
                  <Button variant="secondary" loading={discovering} loadingLabel="正在发现…"
                    disabled={!draft.discoveryUrl.trim() || saving} onClick={() => void discover()}>发现 Feed</Button>
                </div>}
              </Field>
              {feeds !== null && (
                <div className="source-feed-results">
                  <p role="status">{feeds.length ? "请选择发现的 Feed。" : "没有发现可选 Feed。"}</p>
                  {hiddenFeeds > 0 && <p className="muted">含凭据的候选地址已隐藏，可在下方手动填写。</p>}
                  {feeds.map((feed, index) => <Button key={feed.feed_url ?? index} variant="secondary"
                    onClick={() => chooseFeed(feed)}>{feed.title} · {feed.format.toUpperCase()}</Button>)}
                </div>
              )}
              <Field label="Feed 地址" required={!source || !!source.feed_url}
                help={source && !source.feed_url ? "已加密保存。留空时使用原地址。" : undefined} error={errors.feed_url}>
                {(props) => <Input {...props} inputMode="url" value={draft.feed} maxLength={2048}
                  required={!source || !!source.feed_url} onChange={(event) => change("feed", event.target.value, "feed_url")} />}
              </Field>
              <Field label="网站首页" help={source && !source.site_url && source.credential_configured ? "保留已保存的地址，或填写新地址。" : undefined}
                error={errors.site_url}>
                {(props) => <Input {...props} inputMode="url" value={draft.site} maxLength={2048}
                  onChange={(event) => change("site", event.target.value, "site_url")} />}
              </Field>
            </section>
          ) : declarative && source ? (
            <section className="source-fieldset" aria-labelledby="scraper-settings">
              <h2 id="scraper-settings"><Sparkles aria-hidden="true" />AI 声明式抓取器</h2>
              <p className="muted">{source.site_url ?? "目标地址已加密保存。"}</p>
              <div className="source-actions">
                <Button ref={versionsAction} variant="secondary" onClick={() => setShowVersions(true)}>版本历史</Button>
              </div>
            </section>
          ) : (
            <section className="source-fieldset" aria-labelledby="search-settings">
              <h2 id="search-settings"><Search aria-hidden="true" />网页搜索</h2>
              <Field label="搜索服务" error={providers.isError ? errorMessage(providers.error) : undefined}
                help={providers.data?.length === 0 ? "请先在系统管理中启用搜索服务。" : undefined}>
                {(props) => <Select {...props} value={draft.provider} disabled={providers.isPending}
                  onValueChange={(value) => change("provider", value)} options={providerOptions} />}
              </Field>
              {providers.data?.length === 0 && user.role === "admin" && (
                <Link className="inline-link" to="/admin?tab=search-providers">配置搜索服务</Link>
              )}
              <Field label="搜索关键词" required error={errors.config_json}>
                {(props) => <Input {...props} required maxLength={400} value={draft.keywords}
                  onChange={(event) => change("keywords", event.target.value, "config_json")} />}
              </Field>
              <Field label="站点域名" help="可选，最多 5 个域名，用逗号分隔。">
                {(props) => <Input {...props} value={draft.domains} maxLength={1300} placeholder="example.org, example.net"
                  onChange={(event) => change("domains", event.target.value)} />}
              </Field>
              <Field label="每次最多抓取" required>
                {(props) => <Input {...props} type="number" min={1} max={20} required value={draft.maxResults}
                  onChange={(event) => change("maxResults", event.target.value)} />}
              </Field>
            </section>
          )}
          {(draft.kind === "rss" || (declarative && source?.visibility === "private")) && <section className="source-fieldset" aria-labelledby="feed-credentials">
            <h2 id="feed-credentials">访问凭据</h2>
            <p className="muted">{source?.credential_configured
              ? "已配置 · 更新于 " + formatTime(source.credential_updated_at) : "无需认证时可以留空。"}</p>
            <Field label="自定义请求头" help="填写 JSON 对象。输入新值会替换保存的请求头与 Cookie。"
              error={errors.headers || errors.credentials}>
              {(props) => <Input {...props} type="password" autoComplete="new-password" disabled={draft.clear}
                value={draft.headers} onChange={(event) => change("headers", event.target.value)} />}
            </Field>
            <Field label="Cookie" help="填写 JSON 对象，每个 Cookie 名称对应一个字符串值。" error={errors.cookies}>
              {(props) => <Input {...props} type="password" autoComplete="new-password" disabled={draft.clear}
                value={draft.cookies} onChange={(event) => change("cookies", event.target.value)} />}
            </Field>
            {source?.credential_configured && <Checkbox label="清空已保存的请求头与 Cookie"
              checked={draft.clear} onCheckedChange={(checked) => change("clear", checked === true)} />}
          </section>}
        </div>
      </div>
      <div className="form-actions source-form-footer">
        <Link to="/sources" className="button" data-variant="secondary">取消</Link>
        <Button type="submit" loading={saving} loadingLabel="正在保存…" disabled={discovering}>保存</Button>
      </div>
      <Dialog open={protect.state === "blocked"} title="离开编辑页？" description="这次填写的内容尚未保存。"
        onOpenChange={(open) => { if (!open && protect.state === "blocked") protect.reset(); }}>
        <div className="form-actions">
          <Button variant="secondary" onClick={() => protect.reset?.()}>继续编辑</Button>
          <Button variant="danger" onClick={() => protect.proceed?.()}>放弃更改</Button>
        </div>
      </Dialog>
      {source && showVersions && <SpecVersionsDrawer sourceId={source.id} userId={user.id}
        name={source.subscription.custom_title || source.title} healthStatus={source.health_status}
        canRollback close={() => setShowVersions(false)} focusOnClose={() => versionsAction.current} />}
    </form>
  );
}
