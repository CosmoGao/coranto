import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleMinus, Plus, Search } from "lucide-react";
import { useRef, useState, type FormEvent, type MouseEvent } from "react";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime, providerNames, type Provider, type ProviderType } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { PermissionPage } from "../WorkspacePages";

const PROVIDERS_PATH = "/admin/search-providers";
const PROTOCOLS = Object.entries(providerNames).map(([value, label]) => ({ value, label }));
const defaultUrls = {
  searxng: "", tavily: "https://api.tavily.com/search", brave: "https://api.search.brave.com/res/v1/web/search",
};
const safeSearchOptions = [
  { value: "default", label: "服务默认" }, { value: "off", label: "关闭" },
  { value: "moderate", label: "适中" }, { value: "strict", label: "严格" },
];

export function SearchProviders({ userId }: { userId: string }) {
  const [overlay, setOverlay] = useState<{ kind: "edit" | "delete"; provider?: Provider }>();
  const [tests, setTests] = useState<Record<string, { busy: boolean; result?: string; error?: boolean }>>({});
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const add = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const cancelDelete = useRef<HTMLButtonElement>(null);
  const cache = useQueryClient();
  const notify = useToast();
  const key = ["admin", "search-providers", userId];
  const list = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api<Provider[]>(PROVIDERS_PATH, { signal }),
    retry: false,
  });

  function open(event: MouseEvent<HTMLButtonElement>, kind: "edit" | "delete", provider?: Provider) {
    opener.current = event.currentTarget;
    setDeleteError("");
    setOverlay({ kind, provider });
  }
  function close() { setOverlay(undefined); }
  function focusOnClose() { return opener.current?.isConnected ? opener.current : add.current; }
  function refresh() {
    void cache.invalidateQueries({ queryKey: key });
    void cache.invalidateQueries({ queryKey: ["sources"] });
  }
  async function probe(provider: Provider) {
    setTests((old) => ({ ...old, [provider.id]: { busy: true } }));
    try {
      const result = await api<{ ok: boolean; latency_ms: number }>(
        PROVIDERS_PATH + "/" + provider.id + "/test", { method: "POST" },
      );
      setTests((old) => ({ ...old, [provider.id]: {
        busy: false, result: "连接成功 · " + result.latency_ms + " ms",
      } }));
    } catch (error) {
      setTests((old) => ({ ...old, [provider.id]: { busy: false, error: true, result: errorMessage(error) } }));
    }
  }
  async function remove() {
    if (deleting || !overlay?.provider) return;
    setDeleting(true);
    try {
      await api(PROVIDERS_PATH + "/" + overlay.provider.id, { method: "DELETE" });
      opener.current = null;
      close();
      refresh();
      notify("搜索服务已删除");
    } catch (error) {
      setDeleteError(errorMessage(error));
    } finally {
      setDeleting(false);
    }
  }

  const denied = list.error instanceof ApiError ? list.error.status : null;
  if (denied === 401 || denied === 403) return <PermissionPage sessionExpired={denied === 401} />;

  return (
    <section className="admin-page" aria-labelledby="providers-title">
      <header className="page-header">
        <div><h2 id="providers-title">Search Provider 配置</h2><p>管理网页搜索源可用的搜索服务。</p></div>
        <Button ref={add} onClick={(event) => open(event, "edit")}><Plus aria-hidden="true" />新增搜索服务</Button>
      </header>
      <Card>
        {list.isPending && <Skeleton label="正在读取搜索服务…" variant="list" />}
        {list.isError && <EmptyState heading="h3" icon={CircleAlert} title="无法读取搜索服务" description={errorMessage(list.error)}
          action={<Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>} />}
        {list.data?.length === 0 && <EmptyState heading="h3" icon={Search} title="暂无搜索服务"
          description="配置并启用 SearXNG、Tavily 或 Brave 后，成员即可创建网页搜索源。" />}
        {(list.data?.length ?? 0) > 0 && <ul className="provider-list" aria-label="搜索服务列表">
          {list.data?.map((provider) => {
            const test = tests[provider.id];
            return (
              <li key={provider.id}>
                <div className="provider-info">
                  <div className="provider-heading">
                    <h3>{provider.name}</h3>
                    <Badge tone={provider.is_enabled ? "success" : "neutral"}>
                      {provider.is_enabled ? <CircleCheck aria-hidden="true" /> : <CircleMinus aria-hidden="true" />}
                      {provider.is_enabled ? "已启用" : "已停用"}
                    </Badge>
                    {provider.is_default && <Badge tone="info">默认</Badge>}
                  </div>
                  <p className="muted provider-meta">{providerNames[provider.provider_type]} · {provider.base_url}</p>
                  <p className="muted provider-meta number">{provider.credential_configured ? "凭据已配置 · " + formatTime(provider.credential_updated_at) : "凭据未配置"}</p>
                </div>
                <div className="provider-row-actions">
                  <div className="source-actions">
                    <Button variant="secondary" size="compact" aria-label={"测试连接 " + provider.name} loading={test?.busy}
                      loadingLabel="正在测试…" onClick={() => void probe(provider)}>测试连接</Button>
                    <Button variant="ghost" size="compact" aria-label={"编辑 " + provider.name} onClick={(event) => open(event, "edit", provider)}>编辑</Button>
                    <Button variant="danger-ghost" size="compact" aria-label={"删除 " + provider.name} onClick={(event) => open(event, "delete", provider)}>删除</Button>
                  </div>
                  {test?.result && <p className={`${test.error ? "source-error" : "source-success"} number`} role="status">{test.result}</p>}
                </div>
              </li>
            );
          })}
        </ul>}
      </Card>
      {overlay?.kind === "edit" && <ProviderEditor provider={overlay.provider}
        close={close} focusOnClose={focusOnClose} saved={(id) => {
          setTests((old) => ({ ...old, [id]: { busy: false } }));
          close();
          refresh();
          notify("搜索服务已保存");
        }} />}
      {overlay?.kind === "delete" && <Dialog open focusOnClose={focusOnClose} focusOnOpen={() => cancelDelete.current}
        title="删除搜索服务？" description={"删除后将移除「" + overlay.provider?.name + "」的服务配置和凭据。"}
        onOpenChange={(open) => { if (!open && !deleting) close(); }}>
        {deleteError && <div className="overlay-body"><FormError message={deleteError} /></div>}
        <div className="form-actions">
          <Button ref={cancelDelete} variant="secondary" onClick={close} disabled={deleting}>取消</Button>
          <Button variant="danger" loading={deleting} loadingLabel="正在删除…" onClick={() => void remove()}>删除服务</Button>
        </div>
      </Dialog>}
    </section>
  );
}

function ProviderEditor({ provider, close, focusOnClose, saved }: {
  provider?: Provider; close: () => void; focusOnClose: () => HTMLElement | null; saved: (id: string) => void;
}) {
  const [draft, setDraft] = useState({
    kind: provider?.provider_type ?? "searxng", name: provider?.name ?? "", url: provider?.base_url ?? "",
    key: "", clear: false, enabled: provider?.is_enabled ?? true, primary: provider?.is_default ?? false,
    language: provider?.config_json.language ?? "", engines: provider?.config_json.engines ?? "",
    safeSearch: provider?.config_json.safe_search ?? "default",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fields, setFields] = useState<Record<string, string>>({});

  function set<K extends keyof typeof draft>(key: K, value: (typeof draft)[K]) {
    setDraft((old) => ({ ...old, [key]: value }));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setFields({});
    try {
      const item = await api<Provider>(provider ? PROVIDERS_PATH + "/" + provider.id : PROVIDERS_PATH, {
        method: provider ? "PATCH" : "POST",
        body: {
          ...(provider ? { clear_credentials: draft.clear } : { provider_type: draft.kind }),
          name: draft.name, base_url: draft.url.trim() || defaultUrls[draft.kind] || null,
          api_key: !draft.clear && draft.key ? draft.key : undefined,
          is_enabled: draft.enabled, is_default: draft.primary && draft.enabled,
          config_json: {
            language: draft.language.trim() || null,
            engines: draft.kind === "searxng" && draft.engines.trim() ? draft.engines.trim() : null,
            safe_search: draft.safeSearch === "default" ? null : draft.safeSearch,
          },
        },
      });
      saved(item.id);
    } catch (error) {
      setError(errorMessage(error));
      if (error instanceof ApiError) setFields(error.fields);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer open onOpenChange={(open) => { if (!open && !busy) close(); }} focusOnClose={focusOnClose}
      title={provider ? "编辑搜索服务" : "新增搜索服务"} description="配置供网页搜索源使用的服务及凭据。">
      <form className="overlay-body form-fields" id="search-provider-editor" onSubmit={(event) => void save(event)}>
        <FormError message={error} />
        <Field label="服务名称" required error={fields.name}>
          {(props) => <Input {...props} required maxLength={128} value={draft.name}
            onChange={(event) => set("name", event.target.value)} />}
        </Field>
        {provider ? <p>服务类型 · {providerNames[draft.kind]}</p> : <Field label="服务类型">
          {(props) => <Select {...props} value={draft.kind} options={PROTOCOLS}
            onValueChange={(kind) => setDraft((old) => ({ ...old, kind: kind as ProviderType, url: defaultUrls[kind as ProviderType] }))} />}
        </Field>}
        <Field label="服务地址" required={draft.kind === "searxng"} error={fields.base_url}
          help={draft.kind === "searxng" ? "填写实例地址，实例需启用 JSON 搜索结果。" : "留空时使用官方接口。"}>
          {(props) => <Input {...props} required={draft.kind === "searxng"} inputMode="url" maxLength={512} value={draft.url}
            onChange={(event) => set("url", event.target.value)} />}
        </Field>
        <Field label="API Key" help={provider?.credential_configured
          ? "已配置 · 更新于 " + formatTime(provider.credential_updated_at) + "。留空保留。"
          : draft.kind === "searxng" ? "可选，适用于校验 Bearer 凭据的实例。" : "此服务发起搜索时需要 API Key。"}
          error={fields.api_key}>
          {(props) => <Input {...props} type="password" autoComplete="new-password" value={draft.key} disabled={draft.clear}
            onChange={(event) => set("key", event.target.value)} />}
        </Field>
        {provider?.credential_configured && <div>
          <Checkbox label="清空已保存的 API Key" checked={draft.clear}
            aria-describedby={draft.kind === "searxng" ? undefined : "provider-clear-help"}
            onCheckedChange={(value) => set("clear", value === true)} />
          {draft.kind !== "searxng" && <p id="provider-clear-help" className="field-help">清空后会停用此服务。</p>}
        </div>}
        <Checkbox label="启用搜索服务" checked={draft.enabled} onCheckedChange={(value) => set("enabled", value === true)} />
        <Checkbox label="设为默认搜索服务" disabled={!draft.enabled} checked={draft.enabled && draft.primary}
          onCheckedChange={(value) => set("primary", value === true)} />
        <Field label="默认搜索语言" help="可选，如 zh 或 en。" error={fields.config_json}>
          {(props) => <Input {...props} value={draft.language} maxLength={8} onChange={(event) => set("language", event.target.value)} />}
        </Field>
        {draft.kind === "searxng" && <Field label="搜索引擎" help="可选，多个引擎用逗号分隔。">
          {(props) => <Input {...props} value={draft.engines} maxLength={160} onChange={(event) => set("engines", event.target.value)} />}
        </Field>}
        <Field label="安全搜索">
          {(props) => <Select {...props} value={draft.safeSearch} options={safeSearchOptions} onValueChange={(value) => set("safeSearch", value)} />}
        </Field>
      </form>
      <div className="form-actions">
        <Button variant="secondary" onClick={close} disabled={busy}>取消</Button>
        <Button form="search-provider-editor" type="submit" loading={busy} loadingLabel="正在保存…">保存</Button>
      </div>
    </Drawer>
  );
}
