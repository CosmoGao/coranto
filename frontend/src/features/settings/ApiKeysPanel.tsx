import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Copy, KeyRound, Plus } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { apiKeysQuery, apiKeyScopes, createApiKey, revokeApiKey, type ApiKey, type ApiKeyScope } from "../../api/apiKeys";
import { ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select, Textarea } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";

const scopeOptions = Object.keys(apiKeyScopes) as ApiKeyScope[];
const expiryOptions = [
  { value: "30", label: "30 天" },
  { value: "90", label: "90 天" },
  { value: "180", label: "180 天" },
  { value: "365", label: "365 天" },
  { value: "never", label: "永不过期" },
];
const keyStatuses = {
  active: { label: "有效", tone: "success" },
  expired: { label: "已过期", tone: "warning" },
  revoked: { label: "已吊销", tone: "neutral" },
} as const;
const dateTime = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

function KeyTime({ value, empty = "—" }: { value: string | null; empty?: string }) {
  return value ? <time className="number" dateTime={value}>{dateTime.format(new Date(value))}</time> : empty;
}

export function ApiKeysPanel({ userId }: { userId: string }) {
  const query = useQueryClient();
  const options = apiKeysQuery(userId);
  const keys = useQuery(options);
  const notify = useToast();
  const [selected, setSelected] = useState<ApiKey | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState<unknown>(null);
  const revokeOpener = useRef<HTMLButtonElement | null>(null);
  const cancelRevoke = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const refresh = () => { void query.invalidateQueries({ queryKey: options.queryKey }); };

  function closeRevoke() {
    setSelected(null);
    setRevokeError(null);
  }

  async function revoke() {
    if (!selected || revoking) return;
    setRevoking(true);
    setRevokeError(null);
    try {
      await revokeApiKey(selected.id);
      revokeOpener.current = null;
      closeRevoke();
      refresh();
      notify("API Key 已吊销");
    } catch (error) {
      setRevokeError(error);
    } finally {
      setRevoking(false);
    }
  }

  return (
    <div className="settings-stack">
      <section className="settings-stack" aria-labelledby="keys-heading">
        <div className="page-header">
          <div>
            <h2 id="keys-heading" tabIndex={-1} ref={heading}>API Key</h2>
            <p>为脚本或客户端创建密钥，最多可同时使用 20 个。</p>
          </div>
          <CreateKeyDialog onCreated={refresh} />
        </div>
        {keys.isPending && <Skeleton label="正在读取 API Key…" rows={2} variant="cards" />}
        {keys.isError && <Card>
          <EmptyState icon={CircleAlert} heading="h3" title="无法读取 API Key" description={errorMessage(keys.error)}
            action={<Button variant="secondary" onClick={() => void keys.refetch()}>重试</Button>} />
        </Card>}
        {keys.data && <>
          <div className="visually-hidden" role="status">{keys.isFetching ? "正在更新 API Key 列表…" : ""}</div>
          {keys.data.length === 0 ? <Card>
            <EmptyState icon={KeyRound} heading="h3" title="暂无 API Key" description="创建密钥后，可在此查看权限、使用记录和有效期。" />
          </Card> : <Card className="settings-list-card">
            <ul className="settings-key-list" aria-label="我的 API Key">
              {keys.data.map((key) => {
                const status = keyStatuses[key.status];
                return <li key={key.id} className="settings-key-item">
                  <div className="settings-key-header">
                    <div className="settings-key-identity">
                      <div className="settings-key-title-row">
                        <h3>{key.name}</h3>
                        <Badge tone={status.tone}>{status.label}</Badge>
                      </div>
                      <code className="settings-code muted">{key.key_prefix}…</code>
                    </div>
                    {key.status === "active" && <div className="settings-actions">
                      <Button variant="danger-ghost" size="compact" aria-label={`吊销 ${key.name}`} onClick={(event) => {
                        revokeOpener.current = event.currentTarget;
                        setSelected(key);
                      }}>吊销</Button>
                    </div>}
                  </div>
                  <p className="settings-key-scopes muted" role="group" aria-label="权限范围">
                    {key.scopes.map((scope) => apiKeyScopes[scope]).join(" · ")}
                  </p>
                  <dl className="settings-key-details">
                    <div><dt>创建时间</dt><dd><KeyTime value={key.created_at} /></dd></div>
                    <div><dt>过期时间</dt><dd><KeyTime value={key.expires_at} empty="永不过期" /></dd></div>
                    <div><dt>最近使用</dt><dd><KeyTime value={key.last_used_at} empty="尚未使用" /></dd>
                      {key.last_used_ip && <dd><code className="settings-code">{key.last_used_ip}</code></dd>}</div>
                  </dl>
                </li>;
              })}
            </ul>
          </Card>}
        </>}
      </section>
      <ConnectionHints />
      <Dialog open={selected !== null} onOpenChange={(open) => { if (!open && !revoking) closeRevoke(); }}
        title="吊销 API Key" description={`吊销「${selected?.name ?? ""}」后，使用该密钥的客户端会立即失去访问权限。`}
        focusOnOpen={() => cancelRevoke.current} focusOnClose={() => revokeOpener.current ?? heading.current}>
        <div className="overlay-form">
          {revokeError ? <div className="overlay-body"><FormError message={errorMessage(revokeError)} /></div> : <div />}
          <div className="form-actions">
            <Button variant="secondary" ref={cancelRevoke} disabled={revoking} onClick={closeRevoke}>取消</Button>
            <Button variant="danger" loading={revoking} loadingLabel="正在吊销…" onClick={() => void revoke()}>确认吊销</Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}

function ConnectionHints() {
  return <section className="settings-stack" aria-labelledby="access-heading">
    <h2 id="access-heading">接入示例</h2>
    <div className="settings-access">
      <Card className="settings-card">
        <h3>REST API</h3>
        <pre className="settings-code">{"GET /api/v1/articles\nAuthorization: Bearer crk_example_placeholder"}</pre>
        <p className="muted">填入密钥和本站 HTTPS 地址。此示例使用读取文章权限。</p>
      </Card>
      <Card className="settings-card">
        <h3>MCP</h3>
        <pre className="settings-code">{"https://coranto.example.com/api/v1/mcp"}</pre>
        <p className="muted">服务端启用 MCP 后，选择 Streamable HTTP，并为密钥授予 MCP 和对应的工具权限。</p>
      </Card>
    </div>
  </section>;
}

function CreateKeyDialog({ onCreated }: { onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [expiry, setExpiry] = useState("90");
  const [scopes, setScopes] = useState<ApiKeyScope[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [scopeError, setScopeError] = useState(false);
  const [secret, setSecret] = useState<string | null>(null);
  const [copyState, setCopyState] = useState<"ready" | "copied" | "manual">("ready");
  const [confirmClose, setConfirmClose] = useState(false);
  const nameInput = useRef<HTMLInputElement>(null);
  const secretInput = useRef<HTMLTextAreaElement>(null);
  const copyButton = useRef<HTMLButtonElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  const scopesId = useId();
  const fields = error instanceof ApiError ? error.fields : {};
  const scopesMessage = scopeError ? "请选择至少一项权限。" : fields.scopes;

  useEffect(() => {
    if (confirmClose) keepButton.current?.focus();
    else if (secret) copyButton.current?.focus();
    else if (open) nameInput.current?.focus();
  }, [open, secret, confirmClose]);

  function resetAndClose() {
    setOpen(false);
    setSecret(null);
    setName("");
    setExpiry("90");
    setScopes([]);
    setScopeError(false);
    setError(null);
    setCopyState("ready");
    setConfirmClose(false);
  }

  function requestClose() {
    if (saving) return;
    if (secret || name || scopes.length > 0 || expiry !== "90") setConfirmClose(true);
    else resetAndClose();
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    if (!scopes.length) {
      setScopeError(true);
      return;
    }
    setSaving(true);
    try {
      const expires_at = expiry === "never" ? null : new Date(Date.now() + Number(expiry) * 86_400_000).toISOString();
      const created = await createApiKey({ name, scopes, expires_at });
      // 明文仅存在于创建弹窗，列表与 mutation 缓存均不接收创建响应。
      setSecret(created.secret_key);
      onCreated();
    } catch (error) {
      setError(error);
    } finally {
      setSaving(false);
    }
  }

  async function copy() {
    if (!secret) return;
    try {
      await navigator.clipboard.writeText(secret);
      setCopyState("copied");
    } catch {
      secretInput.current?.focus();
      secretInput.current?.select();
      setCopyState("manual");
    }
  }

  return <Dialog
    open={open} onOpenChange={(next) => { if (next) setOpen(true); else requestClose(); }}
    title={confirmClose ? (secret ? "关闭密钥展示" : "放弃创建 API Key") : secret ? "API Key 已创建" : "创建 API Key"}
    description={secret ? "密钥仅展示一次。关闭后无法再次查看，请先复制并安全保存。"
      : confirmClose ? "关闭后将丢弃当前填写的名称、权限和有效期。" : "只勾选客户端运行所需的权限。"}
    focusOnOpen={() => nameInput.current}
    trigger={<Button><Plus aria-hidden="true" />创建 API Key</Button>}
  >
    <form className="overlay-form" onSubmit={(event) => void create(event)}>
      <div className="overlay-body form-fields">
        {confirmClose ? null : secret ? <>
          <Field label="完整密钥">
            {(props) => <Textarea {...props} ref={secretInput} className="settings-secret settings-code"
              value={secret} readOnly spellCheck={false} autoComplete="off" rows={3} />}
          </Field>
          <p role="status">{copyState === "copied" ? "已复制密钥。" : copyState === "manual" ? "剪贴板不可用，已选中密钥，可手动复制。" : ""}</p>
        </> : <>
          <FormError message={scopeError ? scopesMessage : error ? errorMessage(error) : undefined} />
          <Field label="密钥名称" error={fields.name} required>
            {(props) => <Input {...props} ref={nameInput} value={name} required maxLength={128} disabled={saving}
              onChange={(event) => setName(event.target.value)} />}
          </Field>
          <Field label="有效期" error={fields.expires_at}>
            {(props) => <Select {...props} options={expiryOptions} value={expiry} onValueChange={setExpiry} disabled={saving} />}
          </Field>
          <fieldset className="settings-scope-options" disabled={saving} aria-describedby={scopesMessage ? scopesId : undefined}>
            <legend className="field-label">权限范围<span className="field-required">必填</span></legend>
            {scopeOptions.map((scope) => <Checkbox key={scope} label={apiKeyScopes[scope]} checked={scopes.includes(scope)}
              disabled={saving} aria-invalid={Boolean(scopesMessage) || undefined}
              onCheckedChange={(checked) => {
                setScopes((current) => checked ? [...current, scope] : current.filter((item) => item !== scope));
                setScopeError(false);
              }} />)}
            {scopesMessage && <p className="field-error" id={scopesId}>{scopesMessage}</p>}
          </fieldset>
        </>}
      </div>
      <div className="form-actions">
        {confirmClose ? <>
          <Button variant="secondary" ref={keepButton} onClick={() => setConfirmClose(false)}>{secret ? "返回密钥" : "继续填写"}</Button>
          <Button variant="danger" onClick={resetAndClose}>{secret ? "关闭并清除密钥" : "放弃创建"}</Button>
        </> : secret ? <>
          <Button variant="secondary" onClick={requestClose}>关闭</Button>
          <Button ref={copyButton} onClick={() => void copy()}><Copy aria-hidden="true" />复制密钥</Button>
        </> : <>
          <Button variant="secondary" onClick={requestClose} disabled={saving}>取消</Button>
          <Button type="submit" loading={saving} loadingLabel="正在创建…">创建密钥</Button>
        </>}
      </div>
    </form>
  </Dialog>;
}
