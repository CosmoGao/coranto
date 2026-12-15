import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, KeyRound, Plus } from "lucide-react";
import { useId, useRef, useState, type FormEvent, type MouseEvent } from "react";
import { roleLabels } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { OAUTH_ADMIN, oauthProviderNames, oauthProvidersKey, type OAuthProvider } from "../../api/oauth";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { PermissionPage } from "../WorkspacePages";

type Overlay = { kind: "edit"; provider?: OAuthProvider } | { kind: "delete"; provider: OAuthProvider };
const protocols = Object.entries(oauthProviderNames).map(([value, label]) => ({ value, label }));
const roles = Object.entries(roleLabels).map(([value, label]) => ({ value, label }));
const endpoints = [
  { key: "authorize_url", label: "授权端点 URL" },
  { key: "token_url", label: "令牌端点 URL" },
  { key: "userinfo_url", label: "用户信息端点 URL" },
  { key: "jwks_uri", label: "JWKS URL" },
] as const;

const providerPath = (provider: OAuthProvider) => OAUTH_ADMIN + "/" + encodeURIComponent(provider.id);

export function OAuthProviders({ userId }: { userId: string }) {
  const query = useQueryClient();
  const notify = useToast();
  const [overlay, setOverlay] = useState<Overlay>();
  const add = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const list = useQuery({
    queryKey: [...oauthProvidersKey, "admin", userId],
    queryFn: ({ signal }) => api<OAuthProvider[]>(OAUTH_ADMIN, { signal }),
    retry: false,
  });
  const remove = useMutation({
    mutationFn: (provider: OAuthProvider) => api<void>(providerPath(provider), { method: "DELETE" }),
    onSuccess: () => {
      opener.current = null;
      done("登录提供商已删除");
    },
  });

  function open(event: MouseEvent<HTMLButtonElement>, next: Overlay) {
    opener.current = event.currentTarget;
    remove.reset();
    setOverlay(next);
  }
  function focusOnClose() { return opener.current?.isConnected ? opener.current : add.current; }
  function done(message: string) {
    setOverlay(undefined);
    void query.invalidateQueries({ queryKey: oauthProvidersKey });
    notify(message);
  }

  const denied = list.error instanceof ApiError ? list.error.status : null;
  if (denied === 401 || denied === 403) return <PermissionPage sessionExpired={denied === 401} />;
  return (
    <section className="admin-page" aria-labelledby="oauth-heading">
      <header className="page-header">
        <div>
          <h2 id="oauth-heading">单点登录配置</h2>
          <p>管理飞书和 OIDC 登录及账号准入。</p>
        </div>
        <Button ref={add} onClick={(event) => open(event, { kind: "edit" })}>
          <Plus aria-hidden="true" />新增提供商
        </Button>
      </header>
      <Card>
        {list.isPending && <Skeleton label="正在读取登录提供商…" variant="list" />}
        {list.isError && <EmptyState heading="h3" icon={CircleAlert} title="无法读取登录提供商" description={errorMessage(list.error)}
          action={<Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>} />}
        {list.data?.length === 0 && <EmptyState heading="h3" icon={KeyRound} title="暂无登录提供商"
          description="新增并启用提供商后，登录页会出现外部登录入口。" />}
        {!!list.data?.length && <ul className="provider-list" aria-label="登录提供商">
          {list.data.map((provider) => <ProviderRow key={provider.id} provider={provider}
            edit={(event) => open(event, { kind: "edit", provider })}
            remove={(event) => open(event, { kind: "delete", provider })} />)}
        </ul>}
      </Card>
      {overlay?.kind === "edit" && <ProviderEditor provider={overlay.provider} focusOnClose={focusOnClose}
        close={() => setOverlay(undefined)} saved={() => done("登录提供商已保存")} />}
      {overlay?.kind === "delete" && <Dialog open title="删除登录提供商？"
        description={`将移除「${overlay.provider.display_name}」的登录配置和密钥。有账号绑定时须先解绑。`}
        onOpenChange={(open) => { if (!open && !remove.isPending) setOverlay(undefined); }}
        focusOnOpen={() => cancel.current} focusOnClose={focusOnClose}>
        {remove.error && <div className="overlay-body"><FormError message={errorMessage(remove.error)} /></div>}
        <div className="form-actions">
          <Button ref={cancel} variant="secondary" disabled={remove.isPending} onClick={() => setOverlay(undefined)}>取消</Button>
          <Button variant="danger" loading={remove.isPending} loadingLabel="正在删除…"
            onClick={() => remove.mutate(overlay.provider)}>删除提供商</Button>
        </div>
      </Dialog>}
    </section>
  );
}

function ProviderRow({ provider, edit, remove }: {
  provider: OAuthProvider; edit: (event: MouseEvent<HTMLButtonElement>) => void;
  remove: (event: MouseEvent<HTMLButtonElement>) => void;
}) {
  const probe = useMutation({
    mutationFn: (target: OAuthProvider) =>
      api<{ message: string }>(providerPath(target) + "/test", { method: "POST" }),
  });
  return <li>
    <div className="provider-info">
      <div className="provider-heading">
        <h3>{provider.display_name}</h3>
        <Badge tone={provider.is_enabled ? "success" : "neutral"}>{provider.is_enabled ? "已启用" : "已停用"}</Badge>
        {provider.source === "environment" && <Badge tone="info">环境变量托管（只读）</Badge>}
      </div>
      <p className="muted provider-meta">{oauthProviderNames[provider.provider_type]} · {provider.slug} ·
        {provider.credential_configured ? " 凭据已配置" : " 凭据未配置"}</p>
      <p className="provider-meta">
        {provider.redirect_uri ? <>回调地址 <code className="admin-inline-code">{provider.redirect_uri}</code></>
          : "请配置公开访问地址后查看回调地址。"}
      </p>
    </div>
    <div className="provider-row-actions">
      <div className="source-actions">
        <Button variant="secondary" size="compact" aria-label={`测试连接 ${provider.display_name}`} loading={probe.isPending}
          loadingLabel="正在测试…" onClick={() => probe.mutate(provider)}>测试连接</Button>
        {provider.source === "database" && <>
          <Button variant="ghost" size="compact" aria-label={`编辑 ${provider.display_name}`} onClick={edit}>编辑</Button>
          <Button variant="danger-ghost" size="compact" aria-label={`删除 ${provider.display_name}`} onClick={remove}>删除</Button>
        </>}
      </div>
      {probe.variables === provider && (
        <p role="status" className={probe.isError ? "source-error" : "source-success"}>
          {probe.isError ? errorMessage(probe.error) : probe.data?.message}
        </p>
      )}
    </div>
  </li>;
}

function ProviderEditor({ provider, close, saved, focusOnClose }: {
  provider?: OAuthProvider; close: () => void; saved: () => void; focusOnClose: () => HTMLElement | null;
}) {
  const [protocol, setProtocol] = useState<string>(provider?.provider_type ?? "oidc");
  const [role, setRole] = useState<string>(provider?.default_role ?? "member");
  const [enabled, setEnabled] = useState(provider?.is_enabled ?? false);
  const [autoRegister, setAutoRegister] = useState(provider?.auto_register ?? false);
  const [autoLink, setAutoLink] = useState(provider?.auto_link_by_verified_email ?? false);
  const autoLinkHint = useId();
  const [dirty, setDirty] = useState(false);
  const [discard, setDiscard] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const name = useRef<HTMLInputElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const fields = error instanceof ApiError ? error.fields : {};

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    const value = (key: string) => String(data.get(key) ?? "").trim();
    const secret = data.get("client_secret");
    const body = {
      ...(provider ? {} : { slug: value("slug"), provider_type: protocol }),
      ...(secret ? { client_secret: secret } : {}),
      display_name: value("display_name"),
      client_id: value("client_id"),
      issuer_url: value("issuer_url") || null,
      authorize_url: value("authorize_url") || null,
      token_url: value("token_url") || null,
      userinfo_url: value("userinfo_url") || null,
      jwks_uri: value("jwks_uri") || null,
      scopes: value("scopes"),
      is_enabled: enabled,
      auto_register: autoRegister,
      default_role: role,
      allowed_email_domains: value("allowed_email_domains").split(/[，,]/).map((domain) => domain.trim()).filter(Boolean),
      auto_link_by_verified_email: autoLink,
    };
    setError(null);
    setPending(true);
    try {
      await api(provider ? providerPath(provider) : OAUTH_ADMIN, { method: provider ? "PATCH" : "POST", body });
      saved();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  function requestClose() {
    if (pending) return;
    if (dirty) setDiscard(true);
    else close();
  }

  return <>
    <Drawer open title={provider ? "编辑登录提供商" : "新增登录提供商"}
      description="保存后可在提供商列表查看回调地址。"
      onOpenChange={(open) => { if (!open) requestClose(); }} focusOnOpen={() => name.current} focusOnClose={focusOnClose}>
      <form className="overlay-form" onSubmit={(event) => void save(event)} onChange={() => setDirty(true)}>
        <div className="overlay-body form-fields">
          <FormError message={error ? errorMessage(error) : undefined} />
          <Field label="显示名称" error={fields.display_name} required>
            {(props) => <Input {...props} ref={name} name="display_name" maxLength={128} required defaultValue={provider?.display_name} />}
          </Field>
          {provider ? <p>提供商标识 <code>{provider.slug}</code> · {oauthProviderNames[provider.provider_type]}</p> : <>
            <Field label="提供商标识" help="用于回调地址，保存后固定。可使用小写字母、数字、下划线和连字符。" error={fields.slug} required>
              {(props) => <Input {...props} name="slug" maxLength={64} pattern="[a-z0-9][a-z0-9_\-]{0,63}" required />}
            </Field>
            <Field label="协议" required>{(props) => <Select {...props} value={protocol} required options={protocols}
              onValueChange={(value) => { setDirty(true); setProtocol(value); }} />}</Field>
          </>}
          {protocol === "oidc" && <Field label="OIDC Issuer URL" error={fields.issuer_url} required>
            {(props) => <Input {...props} name="issuer_url" type="url" maxLength={512} required defaultValue={provider?.issuer_url ?? ""} />}
          </Field>}
          <Field label="Client ID" error={fields.client_id} required>
            {(props) => <Input {...props} name="client_id" maxLength={255} required defaultValue={provider?.client_id} />}
          </Field>
          <Field label="Client Secret" help={provider ? "留空保留现有密钥。" : "保存后仅显示配置状态。"} error={fields.client_secret} required={!provider}>
            {(props) => <Input {...props} name="client_secret" type="password" autoComplete="new-password" maxLength={4096} required={!provider} />}
          </Field>
          <details>
            <summary>高级端点与授权范围</summary>
            <div className="form-fields oauth-endpoints">
              {endpoints.filter(({ key }) => protocol === "oidc" || key !== "jwks_uri").map(({ key, label }) =>
                <Field key={key} label={label} error={fields[key]}>
                  {(props) => <Input {...props} name={key} type="url" maxLength={512} defaultValue={provider?.[key] ?? ""} />}
                </Field>)}
              <Field label="授权范围" error={fields.scopes}
                help={protocol === "oidc" ? "使用空格分隔，默认请求 openid email profile。" : "使用空格分隔。"}>
                {(props) => <Input {...props} name="scopes" maxLength={512} defaultValue={provider?.scopes} />}
              </Field>
            </div>
          </details>
          <Checkbox label="启用登录" checked={enabled} onCheckedChange={(value) => { setDirty(true); setEnabled(value === true); }} />
          {provider?.is_enabled && !enabled && <p className="oauth-warning">停用后，依赖此提供商的用户需要改用其他登录方式。</p>}
          <Checkbox label="允许自动注册" checked={autoRegister} onCheckedChange={(value) => { setDirty(true); setAutoRegister(value === true); }} />
          <Field label="新用户默认角色">{(props) => <Select {...props} value={role} options={roles}
            onValueChange={(value) => { setDirty(true); setRole(value); }} />}</Field>
          {role === "admin" && <p className="oauth-warning">自动注册会为符合准入条件的新用户授予管理员权限。</p>}
          <Field label="允许的邮箱域名" error={fields.allowed_email_domains} help="以逗号分隔。配置后，仅接受符合要求的已验证邮箱。">
            {(props) => <Input {...props} name="allowed_email_domains" defaultValue={provider?.allowed_email_domains.join(", ")} />}
          </Field>
          <Checkbox label="按已验证邮箱自动绑定现有账号" checked={autoLink}
            aria-describedby={autoLink ? autoLinkHint : undefined}
            onCheckedChange={(value) => { setDirty(true); setAutoLink(value === true); }} />
          {autoLink && <p id={autoLinkHint} className="oauth-warning">
            {protocol === "feishu"
              ? "飞书用户信息接口没有邮箱验证标记（email_verified）。启用后会信任当前飞书应用返回的邮箱和企业邮箱，建议按需配置「允许的邮箱域名」。"
              : "启用后，提供商确认的邮箱可直接关联站内同邮箱账号。"}
          </p>}
        </div>
        <div className="form-actions">
          <Button ref={cancel} variant="secondary" disabled={pending} onClick={requestClose}>取消</Button>
          <Button type="submit" loading={pending} loadingLabel="正在保存…">保存提供商</Button>
        </div>
      </form>
    </Drawer>
    {discard && <Dialog open title="放弃修改？" description="关闭后需重新填写尚未保存的登录配置。"
      onOpenChange={setDiscard} focusOnOpen={() => keep.current} focusOnClose={() => cancel.current}>
      <div className="form-actions">
        <Button ref={keep} variant="secondary" onClick={() => setDiscard(false)}>继续编辑</Button>
        <Button variant="danger" onClick={close}>放弃修改</Button>
      </div>
    </Dialog>}
  </>;
}
