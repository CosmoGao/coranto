import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CircleAlert, Info, ScanEye, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useBeforeUnload, useBlocker, useNavigate, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import {
  capabilitiesQuery, sessionKey, sessionPath, visibilityOptions, type PreviewResult,
  type ScraperTier, type StudioSession,
} from "../../api/scraper";
import { formatTime, groupQuery, parseSourceCredentials, sourcesKey, type Source } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input, Select, Textarea } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { SpecPreviewPanel } from "./SpecPreviewPanel";
import "./scraper.css";

type Operation = "probe" | "probe-sandbox" | "generate" | "refine" | "save" | "preview";
type Run = (operation: Operation, task: (signal: AbortSignal) => Promise<void>) => void;
type Errors = ApiError["fields"];
type StartData = {
  url: string; requirement: string; tier: ScraperTier; visibility: Source["visibility"]; headers: string; cookies: string;
};
type SandboxStatus = { available: boolean; message?: string; retry?: () => void; checking: boolean };

const PROBE_LABELS = {
  rss_available: "发现 RSS / Atom", json_api: "识别到 JSON API",
  html_dom: "识别到静态 HTML", js_render_likely: "页面可能依赖脚本渲染",
};
const SAVE_FORM = "studio-save-source";

function SandboxNotice({ status }: { status: SandboxStatus }) {
  if (!status.message) return null;
  return <div className="studio-notice" data-tone={status.checking ? "info" : "warning"}>
    {status.checking ? <Info aria-hidden="true" /> : <TriangleAlert aria-hidden="true" />}
    <div className="studio-notice-content">
      <p role="status">{status.message}</p>
      {status.retry && <Button type="button" variant="secondary" onClick={status.retry}>重新检查沙箱</Button>}
    </div>
  </div>;
}

function StartForm({ initialUrl, busy, errors, submit, dirty, sandbox }: {
  initialUrl: string;
  busy: Operation | undefined;
  errors: Errors;
  submit: (body: StartData) => void;
  dirty: (value: boolean) => void;
  sandbox: SandboxStatus;
}) {
  const [url, setUrl] = useState(initialUrl);
  const [requirement, setRequirement] = useState("");
  const [tier, setTier] = useState<ScraperTier>("declarative_t1");
  const blocked = tier === "sandbox_t2" && !sandbox.available;
  const [visibility, setVisibility] = useState<Source["visibility"]>("shared");
  const [headers, setHeaders] = useState("");
  const [cookies, setCookies] = useState("");
  const [credentialFieldsOpen, setCredentialFieldsOpen] = useState(false);
  const credentialsError = errors.credentials || errors.headers || errors.cookies;

  useEffect(() => {
    dirty(Boolean(url !== initialUrl || requirement || headers || cookies || visibility === "private" || tier === "sandbox_t2"));
  }, [url, initialUrl, requirement, headers, cookies, visibility, tier, dirty]);

  return <Card className="studio-panel">
    <form className="source-fieldset" onSubmit={(event) => {
      event.preventDefault();
      if (!blocked) submit({ url, requirement, tier, visibility, headers, cookies });
    }}>
      <h2>采集目标</h2>
      <Field label="目标网址" required error={errors.url} help="填写列表页或公开 API 地址。">
        {(props) => <Input {...props} type="url" inputMode="url" autoComplete="off" maxLength={2048}
          required disabled={!!busy} value={url} onChange={(event) => setUrl(event.target.value)} />}
      </Field>
      <Field label="采集需求" required error={errors.requirement}
        help="例如：采集最新公告的标题、发布时间和正文，排除置顶广告。">
        {(props) => <Textarea {...props} required maxLength={1000}
          disabled={!!busy} value={requirement} onChange={(event) => setRequirement(event.target.value)} />}
      </Field>
      <Field label="抓取模式" error={errors.tier}>
        {(props) => <Select {...props} value={tier} disabled={!!busy}
          onValueChange={(value) => setTier(value as ScraperTier)} options={[
            { value: "declarative_t1", label: "Tier 1 · 声明式抓取" },
            { value: "sandbox_t2", label: "Tier 2 · 沙箱渲染" },
          ]} />}
      </Field>
      <SandboxNotice status={sandbox} />
      <Field label="可见性" help="填写访问凭据或使用签名链接时自动锁定为私有。">
        {(props) => <Select {...props} options={visibilityOptions} value={visibility}
          disabled={!!busy} onValueChange={(value) => setVisibility(value as Source["visibility"])} />}
      </Field>
      <details className="studio-details" open={credentialFieldsOpen || Boolean(credentialsError)}
        onToggle={(event) => setCredentialFieldsOpen(event.currentTarget.open)}>
        <summary>私有访问凭据（只写）</summary>
        <div className="studio-stack">
          <Field label="自定义请求头" help="可选，填写键和值均为字符串的 JSON 对象。"
            error={errors.headers || errors.credentials}>
            {(props) => <Input {...props} type="password" autoComplete="new-password" maxLength={84_000}
              disabled={!!busy} value={headers} onChange={(event) => setHeaders(event.target.value)} />}
          </Field>
          <Field label="Cookie" help="可选，填写 Cookie 名称和值组成的 JSON 对象。" error={errors.cookies}>
            {(props) => <Input {...props} type="password" autoComplete="new-password" maxLength={84_000}
              disabled={!!busy} value={cookies} onChange={(event) => setCookies(event.target.value)} />}
          </Field>
        </div>
      </details>
      <div className="source-actions">
        <Button type="submit" variant="secondary" disabled={!!busy || blocked} loading={busy === "probe"}
          loadingLabel="正在嗅探…">嗅探页面</Button>
      </div>
    </form>
  </Card>;
}

function ProbeSummary({ session }: { session: StudioSession }) {
  const probe = session.probe_result;
  const sandbox = session.scraper_tier === "sandbox_t2";
  const feeds = probe.discovery.candidates.filter((feed) => feed.feed_url);
  const hiddenFeeds = probe.discovery.hidden_candidates + probe.discovery.candidates.length - feeds.length;
  return <>
    <div className="studio-notice" data-tone={probe.detected_kind === "js_render_likely" ? "warning" : "info"}>
      {probe.detected_kind === "js_render_likely" ? <TriangleAlert aria-hidden="true" /> : <Info aria-hidden="true" />}
      <div>
        <p><strong>{sandbox ? "已读取渲染后的页面" : PROBE_LABELS[probe.detected_kind]}</strong></p>
        {probe.detected_kind === "rss_available" && <p>同一站点可优先使用原生 RSS 订阅，也可以继续生成抓取规范。</p>}
        {probe.detected_kind === "js_render_likely" && <p>静态抓取可能缺少页面内容，可以试用沙箱渲染。</p>}
      </div>
    </div>
    {probe.xhr_structure && <details className="studio-details">
      <summary>查看捕获的 JSON 请求</summary>
      <pre tabIndex={0} aria-label="JSON 请求样本结构">{probe.xhr_structure}</pre>
    </details>}
    {feeds.length > 0 && <ul className="studio-feeds">
      {feeds.map((feed) => <li key={feed.feed_url}>
        <Link to={"/sources/new?" + new URLSearchParams({ url: feed.feed_url! })} className="inline-link">
          改用原生 RSS 订阅 · {feed.title}
        </Link>
      </li>)}
    </ul>}
    {hiddenFeeds > 0 && <p className="muted">需认证的 Feed 地址已隐藏。可直接在新增信息源表单填写该地址。</p>}
    {session.target_url && <p className="muted">{session.target_url}</p>}
    {session.forced_private && <p className="muted">已包含访问凭据或签名链接，信息源将仅对你可见。</p>}
  </>;
}

function ActiveSession({ session, user, busy, errors, run, accept, saved, sandbox }: {
  session: StudioSession;
  user: User;
  busy: Operation | undefined;
  errors: Errors;
  run: Run;
  accept: (result: StudioSession) => void;
  saved: () => void;
  sandbox: SandboxStatus;
}) {
  const groups = useQuery({ ...groupQuery(user.id), enabled: !!session.current_spec && session.status === "draft" });
  const [instruction, setInstruction] = useState("");
  const [title, setTitle] = useState<string>();
  const [group, setGroup] = useState("none");
  const [interval, setInterval] = useState("30");
  const [visibility, setVisibility] = useState(session.visibility);
  const previewHeading = useRef<HTMLHeadingElement>(null);
  const probeHeading = useRef<HTMLHeadingElement>(null);
  const tier2 = session.scraper_tier === "sandbox_t2";
  const blocked = tier2 && !sandbox.available;
  const upgrade = !tier2 && session.probe_result.detected_kind === "js_render_likely" && !session.current_spec;
  const titleValue = title ?? session.suggested_title ?? "";
  const path = sessionPath + "/" + session.id;
  const turns = session.messages.filter((turn) => turn.instruction !== null).length;
  const exhausted = turns >= 10;

  function save(event: FormEvent) {
    event.preventDefault();
    run("save", async (signal) => {
      await api<Source>(path + "/save", {
        method: "POST", signal, body: {
          title: titleValue, visibility: session.forced_private ? "private" : visibility,
          fetch_interval_minutes: Number(interval), group_id: group === "none" ? null : group,
        },
      });
      if (!signal.aborted) saved();
    });
  }

  if (session.status === "saved") return <Card className="studio-panel">
    <h2>草稿已保存</h2>
    <Link to="/sources" className="inline-link">查看已订阅的信息源</Link>
  </Card>;

  return <div className="studio-workspace">
      <Card className="studio-panel">
        <div className="studio-panel-heading">
          <h2 ref={probeHeading} tabIndex={-1}>嗅探结果</h2><Link to="/sources/studio" className="button" data-variant="ghost">更换目标</Link>
        </div>
        {tier2 && <Badge tone="info"><ScanEye aria-hidden="true" />Tier 2 沙箱</Badge>}
        <ProbeSummary session={session} />
        {(tier2 || upgrade) && <SandboxNotice status={sandbox} />}
        {upgrade && <div className="source-actions">
          <Button variant="secondary" disabled={!!busy || !sandbox.available}
            loading={busy === "probe-sandbox"} loadingLabel="正在渲染嗅探…"
            onClick={() => run("probe-sandbox", async (signal) => {
              const result = await api<StudioSession>(path + "/probe-sandbox", { method: "POST", signal });
              if (!signal.aborted) {
                accept(result);
                requestAnimationFrame(() => probeHeading.current?.focus());
              }
            })}>切换到 Tier 2 沙箱渲染嗅探</Button>
        </div>}
        {!session.current_spec && <div className="source-actions">
          <Button variant="secondary" disabled={!!busy || blocked} loading={busy === "generate"} loadingLabel="正在生成并试跑…"
            onClick={() => run("generate", async (signal) => {
              const result = await api<StudioSession>(path + "/generate", { method: "POST", signal });
              if (!signal.aborted) {
                accept(result);
                requestAnimationFrame(() => {
                  const heading = previewHeading.current;
                  const scroll = heading?.closest<HTMLElement>(".source-form-scroll");
                  const panel = heading?.closest(".studio-preview");
                  if (!heading || !scroll || !panel) return;
                  const viewport = scroll.getBoundingClientRect();
                  const position = heading.getBoundingClientRect();
                  if (position.top < viewport.top || position.bottom > viewport.bottom) {
                    scroll.scrollTop += panel.getBoundingClientRect().top - viewport.top;
                  }
                  heading.focus({ preventScroll: true });
                });
              }
            })}>生成抓取规范并试跑</Button>
        </div>}
      </Card>
      <SpecPreviewPanel spec={session.current_spec} preview={session.last_preview} headingRef={previewHeading}
        updating={busy === "generate" || busy === "refine" || busy === "preview"}
        retryDisabled={blocked || !!busy}
        retry={session.current_spec ? () => run("preview", async (signal) => {
          const result = await api<PreviewResult>(path + "/preview", { method: "POST", signal });
          if (!signal.aborted) accept({ ...session, last_preview: result });
        }) : undefined} />
      {session.current_spec && <>
        <Card className="studio-panel">
          <h2>对话微调</h2>
          <ol className="studio-turns" aria-label="规范调整记录">
            {session.messages.map((turn, index) => <li key={index}>
              {turn.instruction && <p><strong>你的要求</strong> {turn.instruction}</p>}
              <p><strong>调整摘要</strong> {turn.summary}</p>
            </li>)}
          </ol>
          <form className="source-fieldset" onSubmit={(event) => {
            event.preventDefault();
            if (!instruction.trim() || exhausted || blocked) return;
            run("refine", async (signal) => {
              const result = await api<StudioSession>(path + "/refine", {
                method: "POST", signal, body: { instruction },
              });
              if (!signal.aborted) {
                accept(result);
                setInstruction("");
              }
            });
          }}>
            <Field label="微调意见" required error={errors.instruction}
              help={exhausted ? "已达到 10 轮上限，可以保存当前规范。" : `已微调 ${turns}/10 轮。Enter 发送，Shift + Enter 换行。`}>
              {(props) => <Textarea {...props} required value={instruction} maxLength={1000}
                disabled={!!busy || exhausted || blocked} onChange={(event) => setInstruction(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    if (!busy && !exhausted && instruction.trim()) event.currentTarget.form?.requestSubmit();
                  }
                }} />}
            </Field>
            <div className="source-actions">
              <Button variant="secondary" type="submit" loading={busy === "refine"} loadingLabel="正在微调并试跑…"
                disabled={!!busy || exhausted || blocked || !instruction.trim()}>发送微调意见</Button>
            </div>
          </form>
        </Card>
        <Card className="studio-panel">
          <form className="source-fieldset" id={SAVE_FORM} onSubmit={save}>
            <h2>保存设置</h2>
            <Field label="信息源名称" required error={errors.title}>
              {(props) => <Input {...props} required maxLength={255} disabled={!!busy} value={titleValue}
                onChange={(event) => setTitle(event.target.value)} />}
            </Field>
            <div className="source-field-pair">
              <Field label="采集周期（分钟）" required error={errors.fetch_interval_minutes}>
                {(props) => <Input {...props} className="number" type="number" min={10} max={2147483647} required disabled={!!busy}
                  value={interval} onChange={(event) => setInterval(event.target.value)} />}
              </Field>
              <Field label="订阅分组" error={errors.group_id}>
                {(props) => <Select {...props} value={group} disabled={!!busy || groups.isPending}
                  onValueChange={setGroup} options={[{ value: "none", label: "未分组" },
                    ...(groups.data ?? []).map((item) => ({ value: item.id, label: item.name }))]} />}
              </Field>
            </div>
            {groups.isError && <Button variant="secondary" onClick={() => void groups.refetch()}>重试读取分组</Button>}
            <Field label="保存可见性" error={errors.visibility}
              help={session.forced_private ? "带有访问凭据，已锁定为私有。" : undefined}>
              {(props) => <Select {...props} options={visibilityOptions}
                value={session.forced_private ? "private" : visibility}
                disabled={!!busy || session.forced_private}
                onValueChange={(value) => setVisibility(value as Source["visibility"])} />}
            </Field>
          </form>
        </Card>
      </>}
  </div>;
}

export function ScraperStudioPage({ user }: { user: User }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const notify = useToast();
  const id = params.get("session");
  const capabilities = useQuery(capabilitiesQuery(user.id));
  const sandbox: SandboxStatus = {
    available: capabilities.data?.sandbox_healthy === true,
    checking: capabilities.isFetching,
  };
  if (capabilities.isError) {
    sandbox.message = "暂时无法读取沙箱状态，可继续使用 Tier 1。";
    sandbox.retry = () => void capabilities.refetch();
  } else if (capabilities.isPending) {
    sandbox.message = "正在检查 Tier 2 沙箱状态…";
  } else if (!capabilities.data?.sandbox_enabled) {
    sandbox.message = "Tier 2 沙箱未配置，可继续使用 Tier 1。";
  } else if (!sandbox.available) {
    sandbox.message = "Tier 2 沙箱暂不可用，可继续使用 Tier 1。";
    sandbox.retry = capabilities.isFetching ? undefined : () => void capabilities.refetch();
  }
  const session = useQuery({
    queryKey: sessionKey(user.id, id ?? ""),
    queryFn: ({ signal }) => api<StudioSession>(sessionPath + "/" + id, { signal }),
    enabled: !!id, retry: false, refetchOnWindowFocus: false,
  });
  const [busy, setBusy] = useState<Operation>();
  const [startDirty, setStartDirty] = useState(false);
  const [failure, setFailure] = useState<{ message: string; fields: Errors }>();
  const request = useRef<AbortController>(null);
  const permitted = useRef(false);
  const stay = useRef<HTMLButtonElement>(null);
  const dirty = busy !== undefined || (!id && startDirty) || session.data?.status === "draft";
  const blocker = useBlocker(() => Boolean(dirty) && !permitted.current);
  useBeforeUnload(useCallback((event) => {
    if (dirty && !permitted.current) event.preventDefault();
  }, [dirty]));
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => { permitted.current = false; setFailure(undefined); }, [id]);

  const run: Run = (operation, task) => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(operation);
    setFailure(undefined);
    void task(controller.signal).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setFailure({ message: errorMessage(error), fields: error instanceof ApiError ? error.fields : {} });
      }
    }).finally(() => {
      request.current = null;
      if (!controller.signal.aborted) setBusy(undefined);
    });
  };
  function accept(result: StudioSession) {
    cache.setQueryData(sessionKey(user.id, result.id), result);
  }

  return <section className="source-form studio-page">
    <header className="content source-form-header">
      <Link to="/sources" className="inline-link"><ArrowLeft aria-hidden="true" />返回信息源</Link>
      <h1>AI 抓取器工作室</h1>
      <p className="muted">输入网址与采集需求，试跑规范后保存为信息源。</p>
    </header>
    <div className="source-form-scroll">
      <div className="content studio-content">
        <FormError message={failure?.message} />
        {!id ? <div className="studio-workspace">
          <StartForm sandbox={sandbox} initialUrl={params.get("url") ?? ""} busy={busy} errors={failure?.fields ?? {}}
            dirty={setStartDirty} submit={(input) => {
              run("probe", async (signal) => {
                const result = await api<StudioSession>(sessionPath, {
                  method: "POST", signal,
                  body: { url: input.url, requirement: input.requirement, tier: input.tier, visibility: input.visibility,
                    credentials: parseSourceCredentials({ headers: input.headers, cookies: input.cookies }) },
                });
                if (signal.aborted) return;
                accept(result);
                setStartDirty(false);
                permitted.current = true;
                void navigate("/sources/studio?session=" + result.id, { replace: true });
              });
            }} />
          <SpecPreviewPanel spec={null} preview={null} />
        </div> : session.isPending ? <Skeleton variant="cards" rows={2} label="正在读取工作室草稿…" />
          : session.isError ? <Card><EmptyState icon={CircleAlert} title="无法打开工作室草稿"
            description={errorMessage(session.error)}
            action={<div className="source-actions">
              <Button variant="secondary" onClick={() => void session.refetch()}>重试读取</Button>
              <Link to="/sources/studio" className="button" data-variant="secondary">开始新草稿</Link>
            </div>} /></Card>
          : <ActiveSession key={id} user={user} session={session.data} busy={busy} sandbox={sandbox}
            run={run} errors={failure?.fields ?? {}} accept={accept} saved={() => {
              permitted.current = true;
              notify("已保存信息源");
              void cache.invalidateQueries({ queryKey: sourcesKey(user.id) });
              void navigate("/sources");
            }} />}
      </div>
    </div>
    <div className="form-actions source-form-footer studio-footer">
      {session.data?.status === "draft" && <span className="muted number">草稿有效至 {formatTime(session.data.expires_at)}</span>}
      <div className="source-actions">
        <Link to="/sources" className="button" data-variant="secondary">取消</Link>
        <Button type="submit" form={SAVE_FORM} loading={busy === "save"} loadingLabel="正在保存…"
          disabled={!!busy || !session.data?.current_spec || session.data.status !== "draft"}>保存为信息源</Button>
      </div>
    </div>
    <Dialog open={blocker.state === "blocked"} title="离开抓取器工作室？"
      description="当前修改尚未保存为信息源。" focusOnOpen={() => stay.current}
      onOpenChange={(open) => { if (!open && blocker.state === "blocked") blocker.reset(); }}>
      <div className="form-actions">
        <Button variant="secondary" ref={stay} onClick={() => blocker.reset?.()}>继续编辑</Button>
        <Button variant="danger" onClick={() => blocker.proceed?.()}>离开工作室</Button>
      </div>
    </Dialog>
  </section>;
}
