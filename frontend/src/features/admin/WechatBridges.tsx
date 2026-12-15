import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Plus, Radio } from "lucide-react";
import { useRef, useState, type FormEvent, type MouseEvent } from "react";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import {
  BRIDGES_PATH, bridgeNames, feedFormats, wechatKey, type BridgeAuthMode, type BridgeProvider,
  type BridgeType, type FeedFormat,
} from "../../api/wechat";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { PermissionPage } from "../WorkspacePages";

const protocols = Object.entries(bridgeNames).map(([value, label]) => ({ value, label }));
const authModes = [
  { value: "none", label: "无需认证" },
  { value: "bearer", label: "Bearer Token" },
  { value: "header_key", label: "自定义请求头" },
  { value: "query_key", label: "查询参数" },
];
type Overlay = { kind: "editor"; bridge?: BridgeProvider } | { kind: "delete"; bridge: BridgeProvider };

export function WechatBridges({ userId }: { userId: string }) {
  const cache = useQueryClient();
  const notify = useToast();
  const [overlay, setOverlay] = useState<Overlay>();
  const add = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const list = useQuery({
    queryKey: [...wechatKey(userId), "admin"],
    queryFn: ({ signal }) => api<BridgeProvider[]>(BRIDGES_PATH, { signal }),
    retry: false,
  });
  const remove = useMutation({
    mutationFn: (bridge: BridgeProvider) => api(BRIDGES_PATH + "/" + bridge.id, { method: "DELETE" }),
    onSuccess: () => {
      opener.current = null;
      finish("桥接服务已删除");
    },
  });

  function open(event: MouseEvent<HTMLButtonElement>, next: Overlay) {
    opener.current = event.currentTarget;
    remove.reset();
    setOverlay(next);
  }
  function close() { setOverlay(undefined); }
  function focusOnClose() { return opener.current?.isConnected ? opener.current : add.current; }
  function finish(message: string) {
    close();
    void cache.invalidateQueries({ queryKey: wechatKey(userId) });
    notify(message);
  }
  const denied = list.error instanceof ApiError ? list.error.status : null;
  if (denied === 401 || denied === 403) return <PermissionPage sessionExpired={denied === 401} />;

  return <section className="admin-page" aria-labelledby="wechat-bridges-title">
    <header className="page-header">
      <div>
        <h2 id="wechat-bridges-title">公众号桥接配置</h2>
        <p>管理信息源可选用的 WeWe-RSS 与 RSSHub 服务。</p>
      </div>
      <Button ref={add} onClick={(event) => open(event, { kind: "editor" })}>
        <Plus aria-hidden="true" />新增桥接服务
      </Button>
    </header>
    <p className="muted bridge-host-policy">
      内网或自定义端口的托管服务需由运维在 <code>CORANTO_BRIDGE_HOST_ALLOWLIST</code> 中填写精确主机名，多个主机以逗号分隔。
    </p>
    <Card>
      {list.isPending && <Skeleton label="正在读取桥接服务…" variant="list" />}
      {list.isError && <EmptyState heading="h3" icon={CircleAlert} title="无法读取桥接服务" description={errorMessage(list.error)}
        action={<Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>} />}
      {list.data?.length === 0 && <EmptyState heading="h3" icon={Radio} title="暂无桥接服务"
        description="新增并启用服务后，成员可选择它来订阅公众号。" />}
      {!!list.data?.length && <ul className="provider-list" aria-label="公众号桥接服务列表">
        {list.data.map((bridge) => <BridgeRow key={bridge.id} bridge={bridge}
          edit={(event) => open(event, { kind: "editor", bridge })}
          remove={(event) => open(event, { kind: "delete", bridge })} />)}
      </ul>}
    </Card>
    {overlay?.kind === "editor" && <BridgeEditor bridge={overlay.bridge} close={close} focusOnClose={focusOnClose}
      saved={() => finish("桥接服务已保存")} />}
    {overlay?.kind === "delete" && <Dialog open title="删除桥接服务？" focusOnClose={focusOnClose}
      focusOnOpen={() => cancel.current} onOpenChange={(open) => { if (!open && !remove.isPending) close(); }}
      description={`将移除「${overlay.bridge.name}」的服务配置和凭据。`}>
      {remove.error && <div className="overlay-body"><FormError message={errorMessage(remove.error)} /></div>}
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={remove.isPending} onClick={close}>取消</Button>
        <Button variant="danger" loading={remove.isPending} loadingLabel="正在删除…"
          onClick={() => remove.mutate(overlay.bridge)}>删除服务</Button>
      </div>
    </Dialog>}
  </section>;
}

function BridgeRow({ bridge, edit, remove }: {
  bridge: BridgeProvider; edit: (event: MouseEvent<HTMLButtonElement>) => void;
  remove: (event: MouseEvent<HTMLButtonElement>) => void;
}) {
  const probe = useMutation({
    mutationFn: (target: BridgeProvider) =>
      api<{ ok: boolean; latency_ms: number }>(BRIDGES_PATH + "/" + target.id + "/test", { method: "POST" }),
  });
  const result = probe.variables === bridge ? probe.data : undefined;
  const error = probe.variables === bridge ? probe.error : null;
  return <li>
    <div className="provider-info">
      <div className="provider-heading">
        <h3>{bridge.name}</h3>
        <Badge tone={bridge.is_enabled ? "success" : "neutral"}>{bridge.is_enabled ? "已启用" : "已停用"}</Badge>
        {bridge.is_default && <Badge tone="info">默认</Badge>}
      </div>
      <p className="muted provider-meta">{bridgeNames[bridge.provider_type]} · {bridge.base_url}</p>
      <p className="muted provider-meta number">{bridge.credential_configured ? "凭据已配置 · " + formatTime(bridge.credential_updated_at) : "凭据未配置"}</p>
    </div>
    <div className="provider-row-actions">
      <div className="source-actions">
        <Button variant="secondary" size="compact" aria-label={"测试连接 " + bridge.name} loading={probe.isPending}
          loadingLabel="正在测试…" onClick={() => probe.mutate(bridge)}>测试连接</Button>
        <Button variant="ghost" size="compact" aria-label={"编辑 " + bridge.name} onClick={edit}>编辑</Button>
        <Button variant="danger-ghost" size="compact" aria-label={"删除 " + bridge.name} onClick={remove}>删除</Button>
      </div>
      {(error || result) && <p role="status" className={`${result?.ok ? "source-success" : "source-error"} number`}>
        {error ? errorMessage(error) : result?.ok ? `连接成功 · ${result.latency_ms} ms` : "桥接服务未返回成功响应。"}
      </p>}
    </div>
  </li>;
}

function BridgeEditor({ bridge, close, focusOnClose, saved }: {
  bridge?: BridgeProvider; close: () => void; focusOnClose: () => HTMLElement | null; saved: () => void;
}) {
  const [initial] = useState({
    kind: bridge?.provider_type ?? "wewe_rss", name: bridge?.name ?? "", url: bridge?.base_url ?? "",
    mode: bridge?.auth_mode ?? "none", header: bridge?.auth_header_name ?? "",
    queryParam: bridge?.config_json.query_param_name ?? "", feedFormat: bridge?.config_json.feed_format ?? "atom",
    token: "", clear: false, enabled: bridge?.is_enabled ?? true, primary: bridge?.is_default ?? false,
  });
  const [draft, setDraft] = useState(initial);
  const [confirmClose, setConfirmClose] = useState(false);
  const returnFocus = useRef<HTMLElement | null>(null);
  const save = useMutation({
    mutationFn: () => api<BridgeProvider>(bridge ? BRIDGES_PATH + "/" + bridge.id : BRIDGES_PATH, {
      method: bridge ? "PATCH" : "POST",
      body: {
        ...(bridge ? { clear_credentials: draft.clear } : { provider_type: draft.kind }),
        name: draft.name, base_url: draft.url === bridge?.base_url ? undefined : draft.url.trim(),
        auth_mode: draft.mode, auth_header_name: draft.mode === "header_key" ? draft.header.trim() : null,
        auth_token: draft.mode !== "none" && !draft.clear && draft.token ? draft.token : undefined,
        is_enabled: draft.enabled, is_default: draft.primary && draft.enabled,
        config_json: {
          feed_format: draft.kind === "wewe_rss" ? draft.feedFormat : null,
          query_param_name: draft.mode === "query_key" ? draft.queryParam.trim() || null : null,
        },
      },
    }),
    onSuccess: saved,
  });
  const fields = save.error instanceof ApiError ? save.error.fields : {};
  function change<K extends keyof typeof draft>(key: K, value: (typeof draft)[K]) {
    setDraft((old) => ({ ...old, [key]: value }));
    if (save.error) save.reset();
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!save.isPending) save.mutate();
  }
  function requestClose() {
    if (save.isPending) return;
    if (Object.keys(draft).some((key) => draft[key as keyof typeof draft] !== initial[key as keyof typeof initial])) {
      returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setConfirmClose(true);
    } else {
      close();
    }
  }

  return <Drawer open onOpenChange={(open) => { if (!open) requestClose(); }} focusOnClose={focusOnClose}
    title={bridge ? "编辑桥接服务" : "新增桥接服务"} description="选择桥接协议，填写服务根地址及可选认证凭据。">
    <form className="overlay-form" onSubmit={submit}>
      <div className="overlay-body form-fields">
        <FormError message={save.error ? errorMessage(save.error) : ""} />
        <Field label="服务名称" required error={fields.name}>
          {(props) => <Input {...props} required maxLength={128} value={draft.name}
            onChange={(event) => change("name", event.target.value)} />}
        </Field>
        {bridge ? <p>桥接协议 · {bridgeNames[draft.kind]}</p> : <Field label="桥接协议">
          {(props) => <Select {...props} value={draft.kind} options={protocols}
            onValueChange={(value) => change("kind", value as BridgeType)} />}
        </Field>}
        <Field label="服务根地址" required error={fields.base_url} help="填写服务根地址，例如 http://wewe-rss:4000。">
          {(props) => <Input {...props} type="url" inputMode="url" required maxLength={512} value={draft.url}
            onChange={(event) => change("url", event.target.value)} />}
        </Field>
        {draft.kind === "wewe_rss" && <Field label="默认 Feed 格式" error={fields.config_json}>
          {(props) => <Select {...props} value={draft.feedFormat} options={feedFormats}
            onValueChange={(value) => change("feedFormat", value as FeedFormat)} />}
        </Field>}
        <Field label="认证方式">
          {(props) => <Select {...props} value={draft.mode} options={authModes}
            onValueChange={(value) => change("mode", value as BridgeAuthMode)} />}
        </Field>
        {draft.mode === "header_key" && <Field label="认证请求头名称" required error={fields.auth_header_name}>
          {(props) => <Input {...props} required maxLength={128} value={draft.header}
            onChange={(event) => change("header", event.target.value)} />}
        </Field>}
        {draft.mode === "query_key" && <Field label="认证查询参数名" help="留空使用 key。" error={fields.config_json}>
          {(props) => <Input {...props} maxLength={64} value={draft.queryParam}
            onChange={(event) => change("queryParam", event.target.value)} />}
        </Field>}
        {draft.mode !== "none" && <Field label="认证凭据" error={fields.auth_token}
          help={bridge?.credential_configured ? "已配置。留空保留当前凭据。" : "按桥接服务的认证设置选填。"}>
          {(props) => <Input {...props} type="password" autoComplete="new-password" maxLength={4096}
            disabled={draft.clear} value={draft.token} onChange={(event) => change("token", event.target.value)} />}
        </Field>}
        {bridge?.credential_configured && draft.mode !== "none" && <Checkbox label="清空已保存的凭据"
          checked={draft.clear} onCheckedChange={(value) => change("clear", value === true)} />}
        {bridge?.credential_configured && draft.mode === "none" && <p className="muted">保存后会清空已保存的凭据。</p>}
        <Checkbox label="启用桥接服务" checked={draft.enabled} onCheckedChange={(value) => change("enabled", value === true)} />
        <Checkbox label="设为默认桥接服务" disabled={!draft.enabled} checked={draft.enabled && draft.primary}
          onCheckedChange={(value) => change("primary", value === true)} />
      </div>
      <div className="form-actions">
        <Button variant="secondary" onClick={requestClose} disabled={save.isPending}>取消</Button>
        <Button type="submit" loading={save.isPending} loadingLabel="正在保存…">保存</Button>
      </div>
    </form>
    {confirmClose && <Dialog open title="放弃桥接配置？" description="本次填写的内容尚未保存。"
      focusOnClose={() => returnFocus.current} onOpenChange={(open) => { if (!open) setConfirmClose(false); }}>
      <div className="form-actions">
        <Button variant="secondary" onClick={() => setConfirmClose(false)}>继续编辑</Button>
        <Button variant="danger" onClick={close}>放弃更改</Button>
      </div>
    </Dialog>}
  </Drawer>;
}
