import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Plug, Plus } from "lucide-react";
import { useRef, useState, type FormEvent, type MouseEvent } from "react";
import type { EmbeddingProvider, EmbeddingProviderProbe } from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { HttpProviderFields, normalizedURL } from "./HttpProviderFields";
import { LLMModelInput } from "./LLMModelInput";

const PROVIDERS = "/admin/embedding-providers";
const HELP = "仅用于跨源近重合并、热点事件聚类、关联报道及 API/MCP 语义检索。不配置也可采集、摘要、翻译与生成报告。";
const REQUIREMENT = "须使用支持 1536 维的 OpenAI 兼容 /embeddings 服务。";
type Operation = { kind: "edit"; provider?: EmbeddingProvider } | { kind: "delete"; provider: EmbeddingProvider };

function probeMessage({ status, dimensions, latency_ms, message }: EmbeddingProviderProbe) {
  switch (status) {
    case "ok": return `向量模型可用 · 1536 维 · ${latency_ms} ms`;
    case "unsupported": return "服务商未提供兼容的向量接口，请检查 API Base URL。";
    case "dimension_mismatch": return `向量维度不匹配，${dimensions == null ? "" : `实测 ${dimensions} 维，`}需要 1536 维。`;
    case "auth_failed": return "鉴权失败，请检查 API Key 和模型权限。";
    case "rate_limited": return "向量服务限流，请稍后重试。";
    case "error": return message || "向量测试失败，请检查服务配置。";
  }
}

function Editor({ userId, provider, close, saved, focusOnClose }: {
  userId: string; provider?: EmbeddingProvider; close: () => void; saved: () => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const [initial] = useState(() => ({
    name: provider?.name ?? "", base_url: provider?.base_url ?? "", api_key: "", clear_credentials: false,
    embedding_model: provider?.embedding_model ?? "", is_enabled: provider?.is_enabled ?? true,
    is_default: provider?.is_default ?? false,
  }));
  const [draft, setDraft] = useState(initial);
  const [models, setModels] = useState<string[]>([]);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [discard, setDiscard] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);

  function edit<K extends keyof typeof draft>(key: K, value: typeof draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    setFields((current) => ({ ...current, [key]: "" }));
  }

  function requestClose() {
    if (busy || discard) return;
    if (Object.entries(initial).some(([key, value]) => draft[key as keyof typeof draft] !== value)) setDiscard(true);
    else close();
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy || discard) return;
    const { api_key, clear_credentials, ...settings } = draft;
    if (provider?.credential_configured && normalizedURL(settings.base_url) !== normalizedURL(provider.base_url)
      && !api_key && !clear_credentials) {
      const message = "请填写新地址的 API Key 或清空已保存的凭据。";
      setFields({ api_key: message });
      setError(message);
      return;
    }
    setBusy(true);
    setError("");
    setFields({});
    try {
      await api(provider ? `${PROVIDERS}/${provider.id}` : PROVIDERS, {
        method: provider ? "PATCH" : "POST",
        body: { ...settings, ...(api_key ? { api_key } : {}), ...(clear_credentials ? { clear_credentials } : {}) },
      });
      saved();
    } catch (failure) {
      setError(errorMessage(failure));
      if (failure instanceof ApiError) setFields(failure.fields);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <Drawer open className="llm-provider-editor" title={provider ? "编辑向量模型服务" : "新建向量模型服务"}
      description={REQUIREMENT} focusOnClose={focusOnClose} onOpenChange={(open) => { if (!open) requestClose(); }}
      onEscapeKeyDown={(event) => {
        if (event.target instanceof HTMLElement && event.target.hasAttribute("data-model-menu-open")) event.preventDefault();
      }}>
      <form className="overlay-form" onSubmit={(event) => void save(event)}>
        <div className="overlay-body form-fields">
          <FormError message={error} />
          <Field label="名称" required error={fields.name}>
            {(props) => <Input {...props} required value={draft.name} maxLength={128}
              onChange={(event) => edit("name", event.target.value)} />}
          </Field>
          <HttpProviderFields path={PROVIDERS} userId={userId} provider={provider} busy={busy}
            draft={draft} setDraft={setDraft} fields={fields} setFields={setFields} setModels={setModels} />
          <LLMModelInput label="向量模型 ID" required error={fields.embedding_model} models={models}
            help="可手工输入模型 ID，例如 openai/text-embedding-3-small。保存后请测试向量维度。"
            value={draft.embedding_model} onChange={(value) => edit("embedding_model", value)} />
          <Checkbox label="启用向量服务" checked={draft.is_enabled}
            onCheckedChange={(value) => {
              edit("is_enabled", value === true);
              if (value !== true) edit("is_default", false);
            }} />
          <Checkbox label="设为全局默认" checked={draft.is_default} disabled={!draft.is_enabled}
            onCheckedChange={(value) => edit("is_default", value === true)} />
        </div>
        <div className="form-actions">
          <Button variant="secondary" ref={cancel} disabled={busy} onClick={requestClose}>取消</Button>
          <Button type="submit" loading={busy} loadingLabel="正在保存…">保存向量服务</Button>
        </div>
      </form>
    </Drawer>
    {discard && <Dialog open title="放弃修改？" description="关闭后需重新填写尚未保存的向量服务配置。"
      onOpenChange={setDiscard} focusOnOpen={() => keep.current} focusOnClose={() => cancel.current}>
      <div className="form-actions">
        <Button variant="secondary" ref={keep} onClick={() => setDiscard(false)}>继续编辑</Button>
        <Button variant="danger" onClick={close}>放弃修改</Button>
      </div>
    </Dialog>}
  </>;
}

function ProviderRow({ provider, userId, open }: {
  provider: EmbeddingProvider; userId: string; open: (event: MouseEvent<HTMLButtonElement>, operation: Operation) => void;
}) {
  const client = useQueryClient();
  const probe = useMutation({
    mutationFn: (target: EmbeddingProvider) => api<EmbeddingProviderProbe>(`${PROVIDERS}/${target.id}/test`, { method: "POST" }),
    onSettled: () => { void client.invalidateQueries({ queryKey: ["admin", "llm-usage", userId] }); },
  });
  return <li>
    <div className="llm-provider-identity">
      <strong>{provider.name}</strong>
      <div className="muted">{provider.base_url}</div>
      <div className="llm-actions">
        <Badge tone={provider.is_enabled ? "success" : "neutral"}>{provider.is_enabled ? "已启用" : "已停用"}</Badge>
        {provider.is_default && <Badge tone="info">全局默认</Badge>}
      </div>
    </div>
    <p>向量 · {provider.embedding_model}</p>
    <div className="llm-provider-auth">
      <p>{provider.credential_configured ? "凭据已配置" : "凭据未配置"}</p>
      {provider.credential_updated_at && <p className="muted number">{formatTime(provider.credential_updated_at)}</p>}
    </div>
    <div className="provider-row-actions">
      <div className="llm-actions">
        <Button variant="secondary" size="compact" aria-label={`测试连接 向量服务 ${provider.name}`}
          loading={probe.isPending} loadingLabel="正在测试…" onClick={() => probe.mutate(provider)}>测试连接</Button>
        <Button variant="ghost" size="compact" aria-label={`编辑向量服务 ${provider.name}`}
          disabled={probe.isPending} onClick={(event) => open(event, { kind: "edit", provider })}>编辑</Button>
        <Button variant="danger-ghost" size="compact" aria-label={`删除向量服务 ${provider.name}`}
          disabled={probe.isPending} onClick={(event) => open(event, { kind: "delete", provider })}>删除</Button>
      </div>
      {probe.variables?.updated_at === provider.updated_at && probe.error && <p className="field-error" role="status">{errorMessage(probe.error)}</p>}
      {probe.variables?.updated_at === provider.updated_at && probe.data && <p role="status" className={`${probe.data.ok ? "llm-probe-ok" : "field-error"} number`}>{probeMessage(probe.data)}</p>}
    </div>
  </li>;
}

export function EmbeddingProviders({ userId }: { userId: string }) {
  const client = useQueryClient();
  const notify = useToast();
  const queryKey = ["admin", "embedding-providers", userId];
  const list = useQuery({
    queryKey, queryFn: ({ signal }) => api<EmbeddingProvider[]>(PROVIDERS, { signal }), retry: false,
  });
  const [operation, setOperation] = useState<Operation | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const focusOnClose = () => opener.current?.isConnected ? opener.current : add.current;
  const remove = useMutation({
    mutationFn: (id: string) => api(`${PROVIDERS}/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      opener.current = add.current;
      finish("向量服务已删除");
    },
  });

  function open(event: MouseEvent<HTMLButtonElement>, next: Operation) {
    opener.current = event.currentTarget;
    remove.reset();
    setOperation(next);
  }

  function finish(message: string) {
    setOperation(null);
    notify(message);
    void client.invalidateQueries({ queryKey });
  }

  return <>
    <Card className="llm-results">
      <div className="llm-section-header">
        <div><h3>向量模型服务（可选）</h3>
          <p className="muted">{HELP} {REQUIREMENT}</p></div>
        <Button ref={add} variant="secondary" onClick={(event) => open(event, { kind: "edit" })}>
          <Plus aria-hidden="true" />新建向量模型服务</Button>
      </div>
      {list.isPending && <Skeleton label="正在加载向量服务…" variant="list" />}
      {list.isError && <EmptyState heading="h4" icon={CircleAlert} title="无法加载向量服务" description={errorMessage(list.error)}
        action={<Button variant="secondary" onClick={() => void list.refetch()}>重试加载向量服务</Button>} />}
      {list.data?.length === 0 && <EmptyState heading="h4" icon={Plug} title="尚未配置向量服务"
        description="向量服务可选。采集、摘要、翻译与报告仍可使用。启用 1536 维默认服务后，后台将分批补算已跳过的文章。" />}
      {!!list.data?.length && <ul className="provider-list llm-provider-list" aria-label="向量模型服务列表">
        {list.data.map((provider) => <ProviderRow key={provider.id} provider={provider} userId={userId} open={open} />)}
      </ul>}
    </Card>
    {operation?.kind === "edit" && <Editor provider={operation.provider} userId={userId} close={() => setOperation(null)}
      saved={() => finish("向量服务已保存")} focusOnClose={focusOnClose} />}
    {operation?.kind === "delete" && <Dialog open className="llm-provider-delete" scrollableDescription
      title="删除向量模型服务"
      description={`删除「${operation.provider.name}」后将无法调用它。历史用量和已有向量会保留。`}
      focusOnOpen={() => cancel.current} focusOnClose={focusOnClose}
      onOpenChange={(open) => { if (!open && !remove.isPending) setOperation(null); }}>
      {remove.error && <div className="overlay-body"><FormError message={errorMessage(remove.error)} /></div>}
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={remove.isPending} onClick={() => setOperation(null)}>取消</Button>
        <Button variant="danger" loading={remove.isPending} loadingLabel="正在删除…"
          onClick={() => remove.mutate(operation.provider.id)}>删除向量模型服务</Button>
      </div>
    </Dialog>}
  </>;
}
