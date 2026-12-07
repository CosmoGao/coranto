import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Radio } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { api, errorMessage } from "../../api/client";
import { channelKey, channelsQuery, deliveryKey, scheduleKey, type Channel, type ChannelType } from "../../api/schedules";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { useToast } from "../../components/ui/Feedback";
import { Badge, Card, EmptyState, FormError, Skeleton, Table } from "../../components/ui/Surfaces";
import { DeleteConfirm, ReportReadError } from "./ReportControls";
import { CHANNEL_LABELS, fieldError, ReportEditor } from "./ScheduleControls";

const TYPES = (Object.entries(CHANNEL_LABELS) as [ChannelType, string][]).map(([value, label]) => ({ value, label }));
const BASE = "/notification-channels";

function ChannelEditor({ channel, userId, close, focusOnClose }: {
  channel: Channel | null; userId: string; close: () => void; focusOnClose: () => HTMLElement | null;
}) {
  const cache = useQueryClient();
  const toast = useToast();
  const smtp = channel?.channel_type === "email_smtp" ? channel.config : undefined;
  const [kind, setKind] = useState<ChannelType>(channel?.channel_type ?? "feishu_webhook");
  const [name, setName] = useState(channel?.name ?? "");
  const [enabled, setEnabled] = useState(channel?.is_enabled ?? true);
  const [msgType, setMsgType] = useState(channel?.channel_type === "feishu_webhook" ? channel.config.msg_type : "interactive");
  const [relay, setRelay] = useState({
    host: smtp?.host ?? "", port: String(smtp?.port ?? 587), security: smtp?.security ?? "starttls",
    from_address: smtp?.from_address ?? "", to_addresses: smtp?.to_addresses.join(", ") ?? "",
    subject_prefix: smtp?.subject_prefix ?? "",
  });
  const [secrets, setSecrets] = useState({ webhook_url: "", signing_secret: "", headers: "", username: "", password: "" });
  const [clear, setClear] = useState(false);
  const [headersError, setHeadersError] = useState("");
  const [dirty, setDirty] = useState(false);
  const save = useMutation({
    gcTime: 0,
    mutationFn: async () => {
      let credentials: object = {};
      if (!clear) {
        if (kind === "email_smtp") {
          credentials = { username: secrets.username || undefined, password: secrets.password || undefined };
        } else {
          credentials = {
            webhook_url: secrets.webhook_url.trim() || undefined,
            signing_secret: secrets.signing_secret || undefined,
            headers: kind === "generic_webhook" && secrets.headers.trim() ? JSON.parse(secrets.headers) : undefined,
          };
        }
      }
      const config = kind === "email_smtp"
        ? { ...relay, port: Number(relay.port), to_addresses: relay.to_addresses.split(/[,，]/).map((value) => value.trim()).filter(Boolean) }
        : kind === "feishu_webhook" ? { msg_type: msgType } : {};
      return api<Channel>(channel ? `${BASE}/${channel.id}` : BASE, {
        method: channel ? "PATCH" : "POST",
        body: { name, is_enabled: enabled, config, credentials, ...(channel ? { clear_credentials: clear } : { channel_type: kind }) },
      });
    },
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: channelKey(userId) });
      toast(channel ? "推送通道已更新" : "推送通道已创建");
      close();
    },
  });

  function updateRelay<K extends keyof typeof relay>(key: K, value: (typeof relay)[K]) {
    setRelay((previous) => ({ ...previous, [key]: value }));
    setDirty(true);
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!clear && kind === "generic_webhook" && secrets.headers.trim()) {
      try {
        const parsed: unknown = JSON.parse(secrets.headers);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed) ||
          Object.values(parsed).some((value) => typeof value !== "string")) throw new Error();
      } catch {
        setHeadersError("请输入请求头名称到字符串值的 JSON 对象。");
        event.currentTarget.querySelector<HTMLInputElement>("[name=headers]")?.focus();
        return;
      }
    }
    save.mutate();
  }
  function secretField(key: keyof typeof secrets, label: string, help?: string, required?: boolean) {
    return <Field label={label} help={help} required={required}
      error={key === "headers" ? headersError || fieldError(save.error, "credentials") : fieldError(save.error, "credentials")}>
      {(field) => <Input {...field} name={key} type="password" autoComplete="new-password" disabled={clear}
        required={required && !clear} value={secrets[key]} onChange={(event) => {
          setSecrets({ ...secrets, [key]: event.target.value });
          if (key === "headers") setHeadersError("");
          setDirty(true);
        }} />}
    </Field>;
  }
  const description = channel ? "留空保留原有凭据。勾选清空凭据后保存可移除已存的凭据。" : "选择通道类型并填写接收报告所需的设置。";
  return <ReportEditor title={channel ? "编辑推送通道" : "新建推送通道"} description={description}
    submitLabel="保存通道" saving={save.isPending} error={save.error} dirty={dirty}
    onSubmit={submit} close={close} focusOnClose={focusOnClose}>
    <Field label="通道名称" required error={fieldError(save.error, "name")}>{(field) =>
      <Input {...field} required maxLength={128} value={name} onChange={(event) => { setName(event.target.value); setDirty(true); }} />}
    </Field>
    {channel ? <p className="muted">{CHANNEL_LABELS[kind]}</p> :
      <Field label="通道类型">{(field) => <Select {...field} value={kind} options={TYPES}
        onValueChange={(value) => { setKind(value as ChannelType); setDirty(true); }} />}</Field>}
    {kind !== "email_smtp" && secretField("webhook_url", "Webhook URL",
      kind === "feishu_webhook" ? "填写飞书自定义机器人的 HTTPS 地址。" : undefined,
      !channel)}
    {kind !== "email_smtp" && secretField("signing_secret", "加签密钥")}
    {kind === "generic_webhook" && secretField("headers", "自定义请求头", "使用单行 JSON 对象，名称和值均用双引号。")}
    {kind === "feishu_webhook" && <Field label="飞书消息格式">{(field) =>
      <Select {...field} value={msgType} options={[{ value: "interactive", label: "消息卡片" }, { value: "post", label: "富文本" }]}
        onValueChange={(value) => { setMsgType(value as typeof msgType); setDirty(true); }} />}</Field>}
    {kind === "email_smtp" && <>
      <Field label="SMTP 主机" required error={fieldError(save.error, "config")}>{(field) =>
        <Input {...field} required value={relay.host} onChange={(event) => updateRelay("host", event.target.value)} />}</Field>
      <div className="report-filter-grid">
        <Field label="端口">{(field) => <Select {...field} value={relay.port}
          options={[25, 465, 587, 2525].map((port) => ({ value: String(port), label: String(port) }))}
          onValueChange={(value) => updateRelay("port", value)} />}</Field>
        <Field label="连接安全">{(field) => <Select {...field} value={relay.security}
          options={[{ value: "starttls", label: "STARTTLS" }, { value: "ssl", label: "TLS" }, { value: "none", label: "无加密中继" }]}
          onValueChange={(value) => updateRelay("security", value as typeof relay.security)} />}</Field>
      </div>
      {secretField("username", "SMTP 用户名")}
      {secretField("password", "SMTP 密码")}
      <Field label="发件邮箱" required>{(field) =>
        <Input {...field} type="email" required value={relay.from_address} onChange={(event) => updateRelay("from_address", event.target.value)} />}</Field>
      <Field label="收件邮箱" help="最多 10 位，使用逗号分隔。" required>{(field) =>
        <Input {...field} required value={relay.to_addresses} onChange={(event) => updateRelay("to_addresses", event.target.value)} />}</Field>
      <Field label="主题前缀">{(field) =>
        <Input {...field} maxLength={100} value={relay.subject_prefix} onChange={(event) => updateRelay("subject_prefix", event.target.value)} />}</Field>
    </>}
    {channel?.credential_configured && <Checkbox label="清空凭据" checked={clear}
      onCheckedChange={(checked) => { setClear(checked === true); setDirty(true); }} />}
    <Checkbox label="启用此通道" checked={enabled}
      onCheckedChange={(checked) => { setEnabled(checked === true); setDirty(true); }} />
  </ReportEditor>;
}

export function NotificationChannels({ userId }: { userId: string }) {
  const cache = useQueryClient();
  const toast = useToast();
  const list = useQuery(channelsQuery(userId));
  const [editing, setEditing] = useState<Channel | null>();
  const [deleting, setDeleting] = useState<Channel>();
  const [testing, setTesting] = useState<string>();
  const opener = useRef<HTMLButtonElement>(null);
  const create = useRef<HTMLButtonElement>(null);
  const probe = useMutation({
    mutationFn: (id: string) => api(`${BASE}/${id}/test`, { method: "POST" }),
    onSuccess: () => toast("测试消息已送达"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api<void>(`${BASE}/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      opener.current = null;
      setDeleting(undefined);
      void cache.invalidateQueries({ queryKey: channelKey(userId) });
      void cache.invalidateQueries({ queryKey: scheduleKey(userId) });
      void cache.invalidateQueries({ queryKey: deliveryKey(userId) });
      toast("推送通道已删除");
    },
  });
  function focusOnClose() { return opener.current?.isConnected ? opener.current : create.current; }

  return <Card className="report-block">
    <div className="report-toolbar">
      <h2>推送通道</h2>
      <Button ref={create} onClick={(event) => { opener.current = event.currentTarget; setEditing(null); }}>
        <Plus aria-hidden="true" />新建通道
      </Button>
    </div>
    {list.isPending && <Skeleton label="正在加载推送通道…" />}
    {list.isError && <ReportReadError title="无法加载推送通道" error={list.error} retry={() => void list.refetch()} />}
    {list.data && (list.data.length ? <>
      <Table className="report-responsive-table" label="推送通道列表" caption="推送通道">
        <thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">名称</th><th role="columnheader" scope="col">接收目标</th><th role="columnheader" scope="col">状态</th><th role="columnheader" scope="col">操作</th></tr></thead>
        <tbody role="rowgroup">{list.data.map((channel) => <tr role="row" key={channel.id}>
          <th role="rowheader" scope="row">{channel.name}<div className="muted">{CHANNEL_LABELS[channel.channel_type]}</div></th>
          <td role="cell"><span className="report-mobile-label" aria-hidden="true">接收目标</span>{channel.target_hint || "—"}</td>
          <td role="cell"><span className="report-mobile-label" aria-hidden="true">状态</span><div className="report-actions"><Badge tone={channel.is_enabled ? "success" : "neutral"}>{channel.is_enabled ? "已启用" : "已停用"}</Badge>
            {channel.credential_configured && <Badge>凭据已配置</Badge>}</div>
            {channel.credential_updated_at && <div className="muted">凭据更新于 {formatTime(channel.credential_updated_at)}</div>}</td>
          <td role="cell"><div className="report-actions">
            <Button variant="secondary" size="compact" aria-label={`测试推送 ${channel.name}`}
              loading={probe.isPending && testing === channel.id} disabled={probe.isPending && testing !== channel.id}
              loadingLabel="正在测试…" onClick={() => { setTesting(channel.id); probe.mutate(channel.id); }}>测试推送</Button>
            <Button variant="ghost" size="compact" aria-label={`编辑 ${channel.name}`}
              onClick={(event) => { opener.current = event.currentTarget; setEditing(channel); }}>编辑</Button>
            <Button variant="ghost" size="compact" aria-label={`删除 ${channel.name}`}
              onClick={(event) => { opener.current = event.currentTarget; remove.reset(); setDeleting(channel); }}>删除</Button>
          </div></td>
        </tr>)}</tbody>
      </Table>
      <FormError message={probe.error ? errorMessage(probe.error) : undefined} />
    </> : <EmptyState icon={Radio} title="暂无推送通道" description="添加飞书机器人、SMTP 邮件或通用 Webhook 作为报告接收方。" heading="h3" />)}
    {editing !== undefined && <ChannelEditor channel={editing} userId={userId} close={() => setEditing(undefined)} focusOnClose={focusOnClose} />}
    {deleting && <DeleteConfirm kind="推送通道" name={deleting.name} busy={remove.isPending} error={remove.error}
      close={() => setDeleting(undefined)} remove={() => remove.mutate(deleting.id)} focusOnClose={focusOnClose} />}
  </Card>;
}
