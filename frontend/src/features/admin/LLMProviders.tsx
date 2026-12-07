import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Plug, Plus } from "lucide-react";
import { useRef, useState, type FormEvent, type MouseEvent } from "react";
import type { EmbeddingStatus, LLMProvider, LLMProviderProbe } from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";

type Operation = { kind: "edit"; provider?: LLMProvider } | { kind: "delete"; provider: LLMProvider };
type Probe = { busy?: boolean; error?: string; result?: LLMProviderProbe };
const EMBEDDING_LABEL: Record<EmbeddingStatus, string> = {
  not_configured: "向量模型未配置",
  ok: "向量模型可用",
  unsupported: "服务商未提供兼容的向量接口",
  dimension_mismatch: "向量维度不匹配，需要 1536 维",
  error: "向量模型测试失败",
};

function ProviderEditor({ provider, close, saved, focusOnClose }: {
  provider?: LLMProvider; close: () => void; saved: () => void; focusOnClose: () => HTMLElement | null;
}) {
  // 凭据字段每次打开都从空值开始。
  const [draft, setDraft] = useState({
    name: provider?.name ?? "", base_url: provider?.base_url ?? "",
    light_model: provider?.light_model ?? "", reasoning_model: provider?.reasoning_model ?? "",
    embedding_model: provider?.embedding_model ?? "",
    max_context_tokens: String(provider?.max_context_tokens ?? 128000),
    is_enabled: provider?.is_enabled ?? true, is_default: provider?.is_default ?? false,
    api_key: "", clear_credentials: false,
  });
  const [fields, setFields] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function edit<K extends keyof typeof draft>(key: K, value: typeof draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setFields((current) => ({ ...current, [key]: "" }));
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setFields({});
    const { api_key, clear_credentials, ...settings } = draft;
    try {
      await api(provider ? `/admin/llm-providers/${provider.id}` : "/admin/llm-providers", {
        method: provider ? "PATCH" : "POST",
        body: {
          ...settings, max_context_tokens: Number(settings.max_context_tokens),
          embedding_model: settings.embedding_model.trim() || null,
          ...(api_key ? { api_key } : {}), ...(clear_credentials ? { clear_credentials } : {}),
        },
      });
      saved();
    } catch (failure) {
      setError(errorMessage(failure));
      if (failure instanceof ApiError) setFields(failure.fields);
    } finally {
      setBusy(false);
    }
  }

  return <Drawer open onOpenChange={(open) => { if (!open && !busy) close(); }} focusOnClose={focusOnClose}
    title={provider ? "编辑模型服务" : "新建模型服务"} description="配置 OpenAI 兼容接口及任务使用的模型。">
    <form id="llm-provider-form" className="overlay-body form-fields" onSubmit={(event) => void save(event)}>
      <FormError message={error} />
      <Field label="名称" required error={fields.name}>
        {(props) => <Input {...props} required value={draft.name} maxLength={128} onChange={(event) => edit("name", event.target.value)} />}
      </Field>
      <Field label="API Base URL" help="填写 OpenAI 兼容接口前缀，例如 https://example.com/v1。" required error={fields.base_url}>
        {(props) => <Input {...props} required type="url" value={draft.base_url} maxLength={512} onChange={(event) => edit("base_url", event.target.value)} />}
      </Field>
      <Field label="轻量模型" help="用于结构化加工和全文翻译。" required error={fields.light_model}>
        {(props) => <Input {...props} required value={draft.light_model} maxLength={128} onChange={(event) => edit("light_model", event.target.value)} />}
      </Field>
      <Field label="推理模型" required error={fields.reasoning_model}>
        {(props) => <Input {...props} required value={draft.reasoning_model} maxLength={128} onChange={(event) => edit("reasoning_model", event.target.value)} />}
      </Field>
      <Field label="向量模型（Embedding）" help="可选。默认服务的向量模型须支持 1536 维，用于关联报道和近重合并。" error={fields.embedding_model}>
        {(props) => <Input {...props} value={draft.embedding_model} maxLength={128}
          onChange={(event) => edit("embedding_model", event.target.value)} />}
      </Field>
      <Field label="上下文窗口（Token）" required error={fields.max_context_tokens}>
        {(props) => <Input {...props} required type="number" min={4096} max={2147483647} step={1} value={draft.max_context_tokens}
          onChange={(event) => edit("max_context_tokens", event.target.value)} />}
      </Field>
      <Field label="API Key" help={provider?.credential_configured ? "已配置。留空会保留原凭据。" : "可选。凭据会加密保存。"} error={fields.api_key}>
        {(props) => <Input {...props} value={draft.api_key} autoComplete="new-password" type="password" maxLength={4096}
          disabled={draft.clear_credentials} onChange={(event) => edit("api_key", event.target.value)} />}
      </Field>
      {provider?.credential_configured && <Checkbox label="清空已保存的凭据" checked={draft.clear_credentials}
        disabled={!!draft.api_key} onCheckedChange={(value) => edit("clear_credentials", value === true)} />}
      <Checkbox label="启用模型服务" checked={draft.is_enabled} onCheckedChange={(value) => {
        setDraft({ ...draft, is_enabled: value === true, is_default: value === true && draft.is_default });
      }} />
      <Checkbox label="设为全局默认" checked={draft.is_default} disabled={!draft.is_enabled}
        onCheckedChange={(value) => edit("is_default", value === true)} />
    </form>
    <div className="form-actions">
      <Button variant="secondary" disabled={busy} onClick={close}>取消</Button>
      <Button form="llm-provider-form" type="submit" loading={busy} loadingLabel="正在保存…">保存模型服务</Button>
    </div>
  </Drawer>;
}

export function LLMProviders({ userId }: { userId: string }) {
  const client = useQueryClient();
  const notify = useToast();
  const queryKey = ["admin", "llm-providers", userId] as const;
  const list = useQuery({
    queryKey, queryFn: ({ signal }) => api<LLMProvider[]>("/admin/llm-providers", { signal }), retry: false,
  });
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
      const result = await api<LLMProviderProbe>(`/admin/llm-providers/${provider.id}/test`, { method: "POST" });
      setProbes((current) => ({ ...current, [provider.id]: { result } }));
    } catch (failure) {
      setProbes((current) => ({ ...current, [provider.id]: { error: errorMessage(failure) } }));
    } finally {
      void client.invalidateQueries({ queryKey: ["admin", "llm-usage", userId] });
    }
  }
  async function remove(provider: LLMProvider) {
    setRemoving(true);
    setError("");
    try {
      await api(`/admin/llm-providers/${provider.id}`, { method: "DELETE" });
      saved("模型服务已删除");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setRemoving(false);
    }
  }

  return <section className="admin-page" aria-labelledby="llm-providers-title">
    <header className="page-header">
      <div><h1 id="llm-providers-title">LLM Provider 配置</h1><p>为后台 AI 加工配置全局默认模型服务。</p></div>
      <Button ref={add} onClick={(event) => open(event, { kind: "edit" })}><Plus aria-hidden="true" />新建模型服务</Button>
    </header>
    <Card className="llm-results">
      {list.isPending && <Skeleton label="正在加载模型服务…" />}
      {list.isError && <EmptyState icon={CircleAlert} title="无法加载模型服务" description={errorMessage(list.error)}
        action={<Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>} />}
      {list.data?.length === 0 && <EmptyState icon={Plug} title="暂无模型服务" description="新建并设为全局默认后，待处理文章将进入加工队列。" />}
      {!!list.data?.length && <ul className="provider-list llm-provider-list" aria-label="模型服务列表">
        {list.data.map((provider) => {
          const probe = probes[provider.id];
          return <li key={provider.id}>
          <div>
            <strong>{provider.name}</strong>
            <div className="muted">{provider.base_url}</div>
            <div className="llm-actions"><Badge>{provider.is_enabled ? "已启用" : "已停用"}</Badge>
              {provider.is_default && <Badge tone="info">全局默认</Badge>}</div>
          </div>
          <div><p>轻量 · {provider.light_model}</p><p>推理 · {provider.reasoning_model}</p>
            <p>向量 · {provider.embedding_model ?? "未配置"}</p></div>
          <div><p>{provider.credential_configured ? "凭据已配置" : "凭据未配置"}</p>
            {provider.credential_updated_at && <p className="muted">{formatTime(provider.credential_updated_at)}</p>}
          </div>
          <div>
            <div className="llm-actions">
              <Button variant="secondary" size="compact" loading={probe?.busy} loadingLabel="正在测试…"
                onClick={() => void testProvider(provider)}>测试连接</Button>
              <Button variant="ghost" size="compact" aria-label={`编辑 ${provider.name}`} disabled={probe?.busy}
                onClick={(event) => open(event, { kind: "edit", provider })}>编辑</Button>
              <Button variant="text" size="compact" aria-label={`删除 ${provider.name}`} disabled={probe?.busy}
                onClick={(event) => open(event, { kind: "delete", provider })}>删除</Button>
            </div>
            {probe?.error && <p className="field-error" role="status">{probe.error}</p>}
            {probe?.result && <div role="status">
              <p className="llm-probe-ok">聊天模型连接成功 · {probe.result.latency_ms} ms</p>
              <p className={probe.result.embedding_status === "ok" ? "llm-probe-ok" : "muted"}>
                {EMBEDDING_LABEL[probe.result.embedding_status]}
                {probe.result.embedding_latency_ms != null && ` · ${probe.result.embedding_latency_ms} ms`}
              </p>
            </div>}
          </div>
        </li>;
        })}
      </ul>}
    </Card>
    {operation?.kind === "edit" && <ProviderEditor provider={operation.provider} close={() => setOperation(null)}
      saved={() => saved("模型服务已保存")} focusOnClose={() => opener.current} />}
    {operation?.kind === "delete" && <Dialog open onOpenChange={(open) => { if (!open && !removing) setOperation(null); }}
      title="删除模型服务" description={`删除「${operation.provider.name}」后将无法调用它，已有的用量记录会保留。`}
      focusOnOpen={() => cancel.current} focusOnClose={() => opener.current?.isConnected ? opener.current : add.current}>
      {error && <div className="overlay-body"><FormError message={error} /></div>}
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={removing} onClick={() => setOperation(null)}>取消</Button>
        <Button variant="danger" loading={removing} loadingLabel="正在删除…" onClick={() => void remove(operation.provider)}>删除模型服务</Button>
      </div>
    </Dialog>}
  </section>;
}
