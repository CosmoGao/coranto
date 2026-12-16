import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Plug, Plus, TriangleAlert } from "lucide-react";
import { useRef, useState, type FormEvent, type MouseEvent } from "react";
import {
  CLI_ENGINE_LABELS, CLI_ENGINES, cliAuthStatusKey, validRunnerConcurrency,
  type CLIEngine, type RunnerCapabilities,
} from "../../api/ai";
import type {
  CLIAuthStatus, LLMProvider, LLMProviderProbe, ReasoningEffort, SystemSettings, ThinkingMode,
} from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { CLIConnection, CLILoginDrawer } from "./CLILoginDrawer";
import { CLIRuntimeCard } from "./CLIRuntimeCard";
import { EmbeddingProviders } from "./EmbeddingProviders";
import { CatalogAction, HttpProviderFields } from "./HttpProviderFields";
import { LLMModelInput } from "./LLMModelInput";

type Operation = { kind: "edit"; provider?: LLMProvider } | { kind: "delete"; provider: LLMProvider };
type Probe = { busy?: boolean; error?: string; result?: LLMProviderProbe };
const PROVIDERS = "/admin/llm-providers";
const THINKING_LABELS: Record<ThinkingMode, string> = {
  default: "默认", off: "关闭思考", on: "开启思考",
};
const EFFORT_LABELS: Record<ReasoningEffort, string> = { low: "低", medium: "中", high: "高" };
const THINKING_OPTIONS = Object.entries(THINKING_LABELS).map(([value, label]) => ({ value, label }));
const EFFORT_OPTIONS = Object.entries(EFFORT_LABELS).map(([value, label]) => ({ value, label }));
const EMPTY_MODELS: string[] = [];
function thinkingSummary(mode: ThinkingMode = "default", effort?: ReasoningEffort | null) {
  if (mode === "on") return `开启思考 · ${EFFORT_LABELS[effort ?? "medium"]}`;
  return mode === "off" ? THINKING_LABELS.off : "思考 · 默认";
}

function ThinkingFields({ label, mode, effort, modeError, effortError, setMode, setEffort }: {
  label: string; mode: ThinkingMode; effort: ReasoningEffort | null;
  modeError?: string; effortError?: string;
  setMode: (mode: ThinkingMode) => void; setEffort: (effort: ReasoningEffort) => void;
}) {
  return <div className="llm-thinking-fields">
    <Field label={`${label}思考模式`} error={modeError}>
      {(props) => <Select {...props} options={THINKING_OPTIONS} value={mode}
        onValueChange={(value) => setMode(value as ThinkingMode)} />}
    </Field>
    {mode === "on" && <Field label={`${label}思考深度`} error={effortError}>
      {(props) => <Select {...props} options={EFFORT_OPTIONS} value={effort ?? "medium"}
        onValueChange={(value) => setEffort(value as ReasoningEffort)} />}
    </Field>}
  </div>;
}

function authRequired(error: unknown) {
  return error instanceof ApiError && error.code === "CLI_AUTH_REQUIRED";
}

function pendingSetup(provider?: LLMProvider) {
  return provider?.provider_type === "cli_native" && (!provider.light_model || !provider.reasoning_model);
}

function ProviderEditor({ provider, runner, userId, close, saved, focusOnClose }: {
  provider?: LLMProvider; runner?: RunnerCapabilities; userId: string; close: () => void; saved: (message: string) => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const [initial] = useState(() => ({
    provider_type: provider?.provider_type ?? "openai_compatible",
    cli_engine: provider?.cli_engine ?? "codex",
    max_concurrency: String(provider?.cli_config?.max_concurrency ?? 1),
    timeout_seconds: String(provider?.cli_config?.timeout_seconds ?? 180),
    daily_call_limit: String(provider?.cli_config?.daily_call_limit ?? ""),
    name: pendingSetup(provider) ? "" : provider?.name ?? "", base_url: provider?.base_url ?? "",
    light_model: provider?.light_model ?? "", reasoning_model: provider?.reasoning_model ?? "",
    light_thinking_mode: provider?.light_thinking_mode ?? "default",
    light_reasoning_effort: provider?.light_reasoning_effort ?? null,
    reasoning_thinking_mode: provider?.reasoning_thinking_mode ?? "default",
    reasoning_reasoning_effort: provider?.reasoning_reasoning_effort ?? null,
    max_context_tokens: String(provider?.max_context_tokens ?? 128000),
    is_enabled: pendingSetup(provider) || (provider?.is_enabled ?? true), is_default: provider?.is_default ?? false,
    api_key: "", clear_credentials: false,
  }));
  const [draft, setDraft] = useState(initial);
  const cli = draft.provider_type === "cli_native";
  const detected = runner?.engines.find((engine) => engine.engine === draft.cli_engine);
  const runnerMaxConcurrency = runner?.healthy && validRunnerConcurrency(runner.max_concurrency)
    ? runner.max_concurrency
    : null;
  const parsedConcurrency = draft.max_concurrency.trim() === "" ? Number.NaN : Number(draft.max_concurrency);
  const exceedsRunnerConcurrency = runnerMaxConcurrency !== null
    && Number.isFinite(parsedConcurrency)
    && parsedConcurrency > runnerMaxConcurrency;
  const concurrencyHelp = runnerMaxConcurrency !== null
    ? `单服务范围 1–8；当前 Runner 全局并发上限为 ${runnerMaxConcurrency}，实际执行并发取两者较小值。`
    : "单服务范围 1–8；实际执行并发同时受 Runner 全局并发上限约束。";
  const client = useQueryClient();
  const [setup, setSetup] = useState<LLMProvider>();
  const [loginOpen, setLoginOpen] = useState(false);
  const loginButton = useRef<HTMLButtonElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const [stagingId, setStagingId] = useState<string>();
  const switching = !!provider && cli && provider.cli_engine !== draft.cli_engine;
  const target = cli && (!switching || stagingId) ? provider ?? setup : undefined;
  const engineLabel = CLI_ENGINE_LABELS[draft.cli_engine];
  const authPath = target && `${PROVIDERS}/${target.id}/cli-auth`;
  const stagingQuery = stagingId ? "?staging_id=" + encodeURIComponent(stagingId) : "";
  const authKey = cliAuthStatusKey(userId, target?.id, draft.cli_engine, stagingId);
  const auth = useQuery({
    queryKey: authKey, enabled: !!authPath,
    queryFn: ({ signal }) => api<CLIAuthStatus>(authPath + "/status" + stagingQuery, { signal }),
    retry: false, refetchOnMount: "always",
  });
  const authenticated = !!target && auth.isSuccess && auth.isFetchedAfterMount && auth.data.authenticated;
  async function handleAuthError(failure: unknown) {
    if (target && authRequired(failure)) {
      await client.cancelQueries({ queryKey: authKey, exact: true });
      client.setQueryData<CLIAuthStatus>(authKey, (info) => info && { ...info, authenticated: false });
    }
  }
  const catalogProviderId = authenticated ? target.id : null;
  const accountModels = useQuery({
    queryKey: ["admin", "cli-editor-models", userId, catalogProviderId, draft.cli_engine, stagingId],
    enabled: authenticated, retry: false, gcTime: 0, refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      try {
        return await api<{ models: string[] }>(PROVIDERS + "/models", {
          method: "POST", signal, body: { provider_type: "cli_native", cli_engine: draft.cli_engine, provider_id: catalogProviderId, staging_id: stagingId },
        });
      } catch (failure) {
        if (!signal.aborted) await handleAuthError(failure);
        throw failure;
      }
    },
  });
  const checkingCatalog = cli && authenticated && accountModels.isPending;
  const configure = !cli || (authenticated && !checkingCatalog);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retryingAuth, setRetryingAuth] = useState(false);
  const [httpModels, setHttpModels] = useState<string[]>([]);
  const [discard, setDiscard] = useState(false);
  const keep = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const models = cli ? (accountModels.isSuccess ? accountModels.data.models : EMPTY_MODELS) : httpModels;

  function edit<K extends keyof typeof draft>(key: K, value: typeof draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setFields((current) => ({ ...current, [key]: "" }));
  }

  const expiredStaging = !!stagingId && authRequired(auth.error);
  async function removeStaging() {
    if (provider && stagingId) {
      await api(PROVIDERS + "/" + provider.id + "/cli-auth/staging/" + stagingId, { method: "DELETE" });
      setStagingId(undefined);
    }
  }

  async function changeTarget(type: LLMProvider["provider_type"], engine: CLIEngine) {
    setBusy(true);
    setRetryingAuth(false);
    setError("");
    try {
      await removeStaging();
      if (setup) {
        await api(PROVIDERS + "/" + setup.id, { method: "DELETE" });
        setSetup(undefined);
        void client.invalidateQueries({ queryKey: ["admin", "llm-providers", userId] });
      }
      const original = type === initial.provider_type && (type !== "cli_native" || engine === initial.cli_engine);
      setDraft((current) => ({ ...current, provider_type: type, cli_engine: engine,
        light_model: original ? initial.light_model : "", reasoning_model: original ? initial.reasoning_model : "" }));
      setFields({});
      setHttpModels([]);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function discardChanges() {
    setBusy(true);
    try {
      await removeStaging();
      close();
    } catch (failure) {
      setDiscard(false);
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function openLogin() {
    setBusy(true);
    setError("");
    try {
      // 保存或读取目录收到 401 时，临时绑定和厂商授权都可能已过期。
      const status = switching && stagingId && !expiredStaging ? await auth.refetch() : undefined;
      if (status?.error && !authRequired(status.error)) throw status.error;
      if (status?.data?.authenticated && status.isSuccess) return;
      if (switching && (!stagingId || expiredStaging || authRequired(status?.error))) {
        const binding = await api<{ staging_id: string }>(PROVIDERS + "/" + provider.id + "/cli-auth/staging", {
          method: "POST", body: { cli_engine: draft.cli_engine },
        });
        setStagingId(binding.staging_id);
      } else if (!target) {
        const pending = await api<LLMProvider>(PROVIDERS + "/cli-setup", { method: "POST", body: { cli_engine: draft.cli_engine } });
        setSetup(pending);
        void client.invalidateQueries({ queryKey: ["admin", "llm-providers", userId] });
      }
      setLoginOpen(true);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function retryAuth() {
    setRetryingAuth(true);
    try {
      await auth.refetch();
    } finally {
      setRetryingAuth(false);
    }
  }

  function requestClose() {
    if (busy) return;
    if (Object.entries(initial).some(([key, value]) => draft[key as keyof typeof draft] !== value)) {
      setDiscard(true);
    } else {
      close();
    }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy || discard || !configure) return;
    setBusy(true);
    setError("");
    setFields({});
    const { api_key, clear_credentials, cli_engine, base_url,
      max_concurrency, timeout_seconds, daily_call_limit, ...settings } = draft;
    try {
      const id = provider?.id ?? target?.id;
      await api(id ? `${PROVIDERS}/${id}` : PROVIDERS, {
        method: id ? "PATCH" : "POST",
        body: {
          ...settings, max_context_tokens: Number(settings.max_context_tokens),
          ...(cli ? {
            cli_staging_id: stagingId, cli_engine,
            cli_config: { max_concurrency: Number(max_concurrency), timeout_seconds: Number(timeout_seconds),
              daily_call_limit: daily_call_limit === "" ? null : Number(daily_call_limit) },
          } : { base_url,
            ...(api_key ? { api_key } : {}), ...(clear_credentials ? { clear_credentials } : {}) }),
          light_reasoning_effort: settings.light_thinking_mode === "on"
            ? settings.light_reasoning_effort ?? "medium" : null,
          reasoning_reasoning_effort: settings.reasoning_thinking_mode === "on"
            ? settings.reasoning_reasoning_effort ?? "medium" : null,
        },
      });
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === "CLI_HANDOFF_PENDING") {
        finishSave(errorMessage(failure));
        return;
      }
      await handleAuthError(failure);
      setError(errorMessage(failure));
      if (failure instanceof ApiError) setFields(failure.fields);
      return;
    } finally {
      setBusy(false);
    }
    finishSave("模型服务已保存");
  }

  function finishSave(message: string) {
    if (provider) void client.invalidateQueries({ queryKey: ["admin", "cli-auth", userId, provider.id] });
    saved(message);
  }

  return <>
    <Drawer open className="llm-provider-editor"
      onOpenChange={(open) => { if (!open && !discard) requestClose(); }} focusOnClose={focusOnClose}
      onEscapeKeyDown={(event) => {
        if (event.target instanceof HTMLElement && event.target.hasAttribute("data-model-menu-open")) {
          event.preventDefault();
        }
      }}
      title={provider ? "编辑对话模型服务" : "新建对话模型服务"} description="选择模型接入方式，配置加工和推理任务。">
      <form className="overlay-form" onSubmit={(event) => void save(event)}>
        <div className="overlay-body form-fields">
          <FormError message={error} />
          <Field label="接入类型">
            {(props) => <Select {...props} value={draft.provider_type} disabled={busy} options={[
              { value: "openai_compatible", label: "OpenAI 兼容 HTTP" }, { value: "cli_native", label: "原生 CLI 订阅直调" },
            ]} onValueChange={(value) => void changeTarget(value as LLMProvider["provider_type"], draft.cli_engine)} />}
          </Field>
          {cli && <Field label="CLI 引擎" help={runner?.healthy ? (detected?.installed ? `已安装 · ${detected.version}` : "尚未安装该引擎")
              : runner?.enabled ? (runner.code === "CLI_RUNNER_TIMEOUT" ? "Runner 响应超时" : "无法连接 Runner")
                : "Runner 尚未启用或状态未知"}>
              {(props) => <Select {...props} value={draft.cli_engine} disabled={busy} options={CLI_ENGINES.map((value) => ({ value, label: CLI_ENGINE_LABELS[value] }))}
                onValueChange={(value) => void changeTarget(draft.provider_type, value as CLIEngine)} />}
            </Field>}
          {cli && !authenticated && <div className="form-fields">
            <p role="status">{target && auth.isFetching ? "正在检查 " + engineLabel + " 登录状态…" :
              auth.error ? errorMessage(auth.error) : provider && !switching && !pendingSetup(provider)
                ? "请重新登录 " + engineLabel + "。授权完成后将刷新当前账号的模型目录。"
                : "登录 " + engineLabel + " 后，即可选择该账号的轻量和推理模型。"}</p>
            {(auth.isError || retryingAuth) && !expiredStaging ? <Button variant="secondary" loading={retryingAuth || auth.isFetching} loadingLabel="正在检测…"
              onClick={() => void retryAuth()}>重新检测</Button> :
              <Button ref={loginButton} variant="secondary" loading={busy} loadingLabel="正在准备登录…"
                disabled={!!target && auth.isFetching} onClick={() => void openLogin()}>网页连接登录</Button>}
            {target && !provider && <p className="muted">关闭后，可在模型服务列表继续配置或删除此服务。</p>}
          </div>}
          {(!cli || authenticated) && <Field label="名称" required error={fields.name}>
            {(props) => <Input {...props} ref={nameInput} required value={draft.name} maxLength={128}
              onChange={(event) => edit("name", event.target.value)} />}
          </Field>}
          {checkingCatalog && <p role="status">正在获取当前账号的模型目录…</p>}
          {configure && <>
          {cli ? <>
            <div className="cli-concurrency-field">
              <Field label="并发上限" help={concurrencyHelp} error={fields.max_concurrency}>
                {(props) => <Input {...props} className="number" type="number" min={1} max={8} step={1} required
                  value={draft.max_concurrency} onChange={(event) => edit("max_concurrency", event.target.value)} />}
              </Field>
              {exceedsRunnerConcurrency && <div className="cli-concurrency-notice" role="status">
                <TriangleAlert aria-hidden="true" />
                <p>
                  当前设置高于 Runner 全局并发上限（{runnerMaxConcurrency}），实际执行仍受全局上限约束；可直接保存，如需提高请同步调整{" "}
                  <code className="cli-env-var">CORANTO_CLI_RUNNER_MAX_CONCURRENCY</code>。
                </p>
              </div>}
            </div>
            {([
              ["timeout_seconds", "单次超时（秒）", 30, 600],
              ["daily_call_limit", "每日调用上限", 0, 100000],
            ] as const).map(([key, label, min, max]) => <Field key={key} label={label}
              help={key === "daily_call_limit" ? "按实例配额时区自然日计算，留空或填 0 表示不限次数。" : undefined}>
              {(props) => <Input {...props} className="number" type="number" min={min} max={max} step={1} required={key !== "daily_call_limit"}
                value={draft[key]} onChange={(event) => edit(key, event.target.value)} />}
            </Field>)}
            <CatalogAction refresh disabled={busy} fetchModels={() => void accountModels.refetch()}
              catalog={{ pending: accountModels.isFetching,
                error: accountModels.error ? errorMessage(accountModels.error) + " 可重试或手工输入模型 ID。" : undefined,
                models: accountModels.isSuccess ? models : undefined }} />
          </> : <HttpProviderFields path={PROVIDERS} userId={userId} provider={provider} busy={busy}
            draft={draft} setDraft={setDraft} fields={fields} setFields={setFields} setModels={setHttpModels} />}
          <LLMModelInput label="轻量模型" help="用于结构化加工和全文翻译。" required error={fields.light_model}
            value={draft.light_model} models={models} onChange={(value) => edit("light_model", value)} />
          <ThinkingFields label="轻量模型" mode={draft.light_thinking_mode} effort={draft.light_reasoning_effort}
            modeError={fields.light_thinking_mode} effortError={fields.light_reasoning_effort}
            setMode={(value) => edit("light_thinking_mode", value)}
            setEffort={(value) => edit("light_reasoning_effort", value)} />
          <LLMModelInput label="推理模型" required error={fields.reasoning_model}
            value={draft.reasoning_model} models={models} onChange={(value) => edit("reasoning_model", value)} />
          <ThinkingFields label="推理模型" mode={draft.reasoning_thinking_mode} effort={draft.reasoning_reasoning_effort}
            modeError={fields.reasoning_thinking_mode} effortError={fields.reasoning_reasoning_effort}
            setMode={(value) => edit("reasoning_thinking_mode", value)}
            setEffort={(value) => edit("reasoning_reasoning_effort", value)} />
          <Field label="上下文窗口（Token）" required error={fields.max_context_tokens}>
            {(props) => <Input {...props} className="number" required type="number" min={4096} max={2147483647} step={1}
              value={draft.max_context_tokens} onChange={(event) => edit("max_context_tokens", event.target.value)} />}
          </Field>
          <Checkbox label="启用模型服务" checked={draft.is_enabled} onCheckedChange={(value) => {
            setDraft((current) => ({ ...current, is_enabled: value === true, is_default: value === true && current.is_default }));
          }} />
          <Checkbox label="设为全局默认" checked={draft.is_default} disabled={!draft.is_enabled}
            onCheckedChange={(value) => edit("is_default", value === true)} />
          </>}
        </div>
        <div className="form-actions">
          <Button variant="secondary" ref={cancel} disabled={busy} onClick={requestClose}>取消</Button>
          {configure && <Button type="submit" loading={busy} loadingLabel="正在保存…">保存对话模型服务</Button>}
        </div>
      </form>
    </Drawer>
    {loginOpen && target && authPath && <CLILoginDrawer engine={draft.cli_engine} providerName={target.name} stagingId={stagingId} path={authPath}
      focusOnClose={() => loginButton.current ?? nameInput.current ?? cancel.current}
      close={() => { setLoginOpen(false); void auth.refetch(); }}
      refresh={() => { void auth.refetch().then((result) => {
        if (result.isSuccess && result.data.authenticated) setLoginOpen(false);
        if (stagingId && authRequired(result.error)) {
          setLoginOpen(false);
          setError(errorMessage(result.error));
        }
      }); }} />}
    {discard && <Dialog open title="放弃修改？" description="关闭后需重新填写尚未保存的模型服务配置。"
      onOpenChange={setDiscard} focusOnOpen={() => keep.current} focusOnClose={() => cancel.current}>
      <div className="form-actions">
        <Button variant="secondary" ref={keep} onClick={() => setDiscard(false)}>继续编辑</Button>
        <Button variant="danger" disabled={busy} onClick={() => void discardChanges()}>放弃修改</Button>
      </div>
    </Dialog>}
  </>;
}

function EnrichmentPolicy({ userId }: { userId: string }) {
  const client = useQueryClient();
  const notify = useToast();
  const queryKey = ["admin", "system-settings", userId];
  const path = "/admin/system-settings";
  const settings = useQuery({ queryKey, queryFn: ({ signal }) => api<SystemSettings>(path, { signal }), retry: false });
  const save = useMutation({
    mutationFn: (enabled: boolean) => api<SystemSettings>(path, { method: "PATCH", body: { auto_enrich_enabled: enabled } }),
    onSuccess: async (result) => {
      await client.cancelQueries({ queryKey });
      client.setQueryData(queryKey, result);
      void client.invalidateQueries({ queryKey: ["sources"] });
      notify("AI 摘要策略已保存");
    },
  });
  return <Card className="llm-results">
    <h3>AI 摘要策略</h3>
    {settings.isPending && <Skeleton label="正在读取摘要策略…" rows={1} variant="list" />}
    {settings.data && <Checkbox label="新入库文章自动生成 AI 摘要" aria-describedby="enrich-policy-help"
      checked={settings.data.auto_enrich_enabled} disabled={save.isPending}
      onCheckedChange={(value) => save.mutate(value === true)} />}
    <p className="muted" id="enrich-policy-help">关闭后，跟随全局设置的信息源会停止尚未开始的自动加工，包括标题翻译、摘要、要点、建议标签和重要度评分。
      历史摘要仍可阅读，白名单信息源继续自动加工，也可在文章详情中按需生成。</p>
    {settings.error && <><FormError message={errorMessage(settings.error)} />
      <Button variant="secondary" onClick={() => void settings.refetch()}>重新读取策略</Button></>}
    {save.error && <FormError message={errorMessage(save.error)} />}
  </Card>;
}

export function LLMProviders({ userId }: { userId: string }) {
  const client = useQueryClient();
  const notify = useToast();
  const queryKey = ["admin", "llm-providers", userId] as const;
  const list = useQuery({
    queryKey, queryFn: ({ signal }) => api<LLMProvider[]>(PROVIDERS, { signal }), retry: false,
  });
  const runner = useQuery({ queryKey: ["admin", "cli-runner", userId],
    queryFn: ({ signal }) => api<RunnerCapabilities>("/admin/cli-runner/capabilities", { signal }), retry: false });
  const [operation, setOperation] = useState<Operation | null>(null);
  const [probes, setProbes] = useState<Record<string, Probe>>({});
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState("");
  const opener = useRef<HTMLButtonElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  function open(event: MouseEvent<HTMLButtonElement>, next: Operation) {
    opener.current = event.currentTarget;
    setError("");
    setOperation(next);
  }
  function saved(message: string) {
    if (operation?.kind === "delete") opener.current = add.current;
    const id = operation?.provider?.id;
    if (id) setProbes((current) => ({ ...current, [id]: {} }));
    setOperation(null);
    notify(message);
    void client.invalidateQueries({ queryKey });
  }
  async function testProvider(provider: LLMProvider) {
    setProbes((current) => ({ ...current, [provider.id]: { busy: true } }));
    try {
      const result = await api<LLMProviderProbe>(`${PROVIDERS}/${provider.id}/test`, { method: "POST" });
      setProbes((current) => ({ ...current, [provider.id]: { result } }));
    } catch (failure) {
      setProbes((current) => ({ ...current, [provider.id]: { error: errorMessage(failure) } }));
      if (failure instanceof ApiError && failure.code === "CLI_AUTH_REQUIRED") {
        void client.invalidateQueries({ queryKey: cliAuthStatusKey(userId, provider.id, provider.cli_engine) });
      }
    } finally {
      void client.invalidateQueries({ queryKey: ["admin", "llm-usage", userId] });
    }
  }
  async function refreshRunner() {
    const result = await runner.refetch();
    if (result.isSuccess && result.data.healthy) {
      await client.invalidateQueries({ queryKey: ["admin", "cli-auth", userId] }, { cancelRefetch: false });
    }
    return result;
  }
  async function remove(provider: LLMProvider) {
    setRemoving(true);
    setError("");
    try {
      await api(`${PROVIDERS}/${provider.id}`, { method: "DELETE" });
      saved("模型服务已删除");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setRemoving(false);
    }
  }

  return <section className="admin-page" aria-labelledby="llm-providers-title">
    <header className="page-header">
      <div><h2 id="llm-providers-title">LLM Provider 配置</h2><p>分别设置对话与推理、向量化任务使用的全局默认服务。</p></div>
    </header>
    <EnrichmentPolicy userId={userId} />
    {runner.data?.enabled && (
      <CLIRuntimeCard userId={userId} maxConcurrency={runner.data.healthy ? runner.data.max_concurrency : null} />
    )}
    <Card className="llm-results">
      <div className="llm-section-header">
        <div><h3>对话与推理模型服务</h3>
          <p className="muted">用于摘要、翻译、抓取器生成和报告。可接入 OpenAI 兼容 HTTP 服务或原生 CLI 订阅。</p></div>
        <Button ref={add} onClick={(event) => open(event, { kind: "edit" })}><Plus aria-hidden="true" />新建对话模型服务</Button>
      </div>
      {list.isPending && <Skeleton label="正在加载对话模型服务…" variant="list" />}
      {list.isError && <EmptyState heading="h4" icon={CircleAlert} title="无法加载对话模型服务" description={errorMessage(list.error)}
        action={<Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>} />}
      {list.data?.length === 0 && <EmptyState heading="h4" icon={Plug} title="暂无对话模型服务" description="新建并设为全局默认后，待处理文章将进入加工队列。" />}
      {!!list.data?.length && <ul className="provider-list llm-provider-list" aria-label="对话模型服务列表">
        {list.data.map((provider) => {
          const probe = probes[provider.id];
          return <li key={provider.id}>
          <div className="llm-provider-identity">
            <strong>{provider.name}</strong>
            <div className="muted">{provider.provider_type === "cli_native" ? `原生 CLI · ${provider.cli_engine}` : provider.base_url}</div>
            <div className="llm-actions">
              <Badge tone={pendingSetup(provider) ? "warning" : provider.is_enabled ? "success" : "neutral"}>
                {pendingSetup(provider) ? "待配置" : provider.is_enabled ? "已启用" : "已停用"}
              </Badge>
              {provider.is_default && <Badge tone="info">全局默认</Badge>}
            </div>
          </div>
          <div className="llm-model-summary">{pendingSetup(provider) ? <p className="muted">编辑服务以继续配置模型。</p> : <>
            <div><p>轻量 · {provider.light_model}</p>
              <p className="muted">{thinkingSummary(provider.light_thinking_mode, provider.light_reasoning_effort)}</p></div>
            <div><p>推理 · {provider.reasoning_model}</p>
              <p className="muted">{thinkingSummary(provider.reasoning_thinking_mode, provider.reasoning_reasoning_effort)}</p></div>
          </>}
          </div>
          <div className="llm-provider-auth">{pendingSetup(provider) ? null : provider.provider_type === "cli_native" ? <CLIConnection provider={provider} userId={userId}
            runner={runner.data} runnerFetching={runner.isFetching} refreshRunner={refreshRunner}
            test={() => void testProvider(provider)} probe={probe} /> : <p>{provider.credential_configured ? "凭据已配置" : "凭据未配置"}</p>}
            {provider.credential_updated_at && <p className="muted number">{formatTime(provider.credential_updated_at)}</p>}
          </div>
          <div className="provider-row-actions">
            <div className="llm-actions">
              <Button variant="secondary" size="compact" loading={probe?.busy} loadingLabel="正在测试…"
                disabled={pendingSetup(provider)} onClick={() => void testProvider(provider)}>测试连接</Button>
              <Button variant="ghost" size="compact" aria-label={`编辑 ${provider.name}`} disabled={probe?.busy}
                onClick={(event) => open(event, { kind: "edit", provider })}>编辑</Button>
              <Button variant="danger-ghost" size="compact" aria-label={`删除 ${provider.name}`} disabled={probe?.busy}
                onClick={(event) => open(event, { kind: "delete", provider })}>删除</Button>
            </div>
            {probe?.error && <p className="field-error" role="status">{probe.error}</p>}
            {probe?.result && <div role="status">
              <p className="llm-probe-ok number">聊天模型连接成功 · {probe.result.latency_ms} ms</p>
            </div>}
          </div>
        </li>;
        })}
      </ul>}
    </Card>
    <EmbeddingProviders userId={userId} />
    {operation?.kind === "edit" && <ProviderEditor runner={runner.data} provider={operation.provider} userId={userId} close={() => setOperation(null)}
      saved={saved} focusOnClose={() => opener.current?.isConnected ? opener.current : add.current} />}
    {operation?.kind === "delete" && <Dialog open className="llm-provider-delete" scrollableDescription
      onOpenChange={(open) => { if (!open && !removing) setOperation(null); }}
      title="删除对话模型服务" description={`删除「${operation.provider.name}」后将无法调用它，已有的用量记录会保留。`}
      focusOnOpen={() => cancel.current} focusOnClose={() => opener.current?.isConnected ? opener.current : add.current}>
      {error && <div className="overlay-body"><FormError message={error} /></div>}
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={removing} onClick={() => setOperation(null)}>取消</Button>
        <Button variant="danger" loading={removing} loadingLabel="正在删除…" onClick={() => void remove(operation.provider)}>删除对话模型服务</Button>
      </div>
    </Dialog>}
  </section>;
}
