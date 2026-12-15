import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { CLI_ENGINE_LABELS, cliAuthStatusKey, type CLIEngine, type CLIAuthStatus, type LLMProvider, type LLMProviderProbe } from "../../api/ai";
import { api, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, FormError } from "../../components/ui/Surfaces";

const KEYS = [["up", "↑"], ["down", "↓"], ["enter", "Enter"], ["tab", "Tab"], ["escape", "Esc"], ["ctrl_c", "Ctrl+C"]];
const STATUS: Record<string, string> = {
  active: "等待完成授权，登录状态将自动更新。", authenticated: "已登录", expired: "会话已过期，请重新连接。",
  failed: "登录未完成，请重新连接。", closed: "会话已关闭。",
};
type Prompt = { url?: string; device_code?: string };
type Probe = { busy?: boolean; error?: string; result?: LLMProviderProbe };

export function CLILoginDrawer({ engine, providerName, stagingId, path, close, focusOnClose, refresh, test, probe }: {
  engine: CLIEngine; providerName: string; stagingId?: string; path: string; close: () => void; focusOnClose: () => HTMLElement | null;
  refresh: () => void; test?: () => void; probe?: Probe;
}) {
  const query = stagingId ? "?staging_id=" + encodeURIComponent(stagingId) : "";
  const [mode, setMode] = useState(engine === "agy" ? "authorization_code" : engine === "codebuddy" ? "callback" : "device");
  const [session, setSession] = useState("");
  const [status, setStatus] = useState("");
  const [prompt, setPrompt] = useState<Prompt>({});
  const [lines, setLines] = useState<string[]>([]);
  const [value, setValue] = useState("");
  const [callback, setCallback] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const active = status === "active";
  const mounted = useRef(true);
  const current = useRef("");
  const onRefresh = useRef(refresh);
  useEffect(() => { onRefresh.current = refresh; }, [refresh]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (current.current) void api(current.current, { method: "DELETE" }).catch(() => {});
    };
  }, []);

  useEffect(() => {
    if (!session) return;
    const stream = new EventSource("/api/v1" + session + "/events" + query);
    const timer = window.setTimeout(() => {
      stream.close(); setStatus("expired"); setPrompt({}); setValue(""); setCallback(""); onRefresh.current();
    }, 901_000);
    stream.addEventListener("output", (event) => {
      const { text } = JSON.parse(event.data);
      setLines((prev) => [...prev.slice(-99), text]);
    });
    stream.addEventListener("auth_prompt", (event) => setPrompt(JSON.parse(event.data)));
    stream.addEventListener("status", (event) => {
      const next = JSON.parse(event.data).status;
      setStatus(next);
      if (next !== "active") {
        stream.close(); window.clearTimeout(timer); setPrompt({}); setValue(""); setCallback(""); onRefresh.current();
      }
    });
    stream.onerror = () => {
      if (stream.readyState === EventSource.CLOSED) {
        window.clearTimeout(timer); setStatus("closed"); setPrompt({}); onRefresh.current();
      } else setNotice("连接中断，正在恢复登录进度…");
    };
    stream.onopen = () => setNotice("");
    return () => { stream.close(); window.clearTimeout(timer); };
  }, [session, query]);

  async function start() {
    setBusy(true); setError(""); setNotice(""); setLines([]); setPrompt({});
    try {
      const data = await api<{ session_id: string }>(path + "/sessions" + query, { method: "POST", body: { mode } });
      const resource = path + "/sessions/" + data.session_id;
      if (!mounted.current) { await api(resource + query, { method: "DELETE" }); return; }
      current.current = resource + query; setSession(resource); setStatus("active");
    } catch (e) { setError(errorMessage(e)); onRefresh.current(); }
    finally { setBusy(false); }
  }
  async function send(action: string, body: object) {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await api<{ status_code?: number }>(session + "/" + action + query, { method: "POST", body });
      if (action === "callback") { setCallback(""); setNotice("回调已送达 · HTTP " + result.status_code); }
      else setValue("");
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }

  return <Drawer open title="网页连接登录" description={providerName + " · " + CLI_ENGINE_LABELS[engine]} focusOnClose={focusOnClose}
    onOpenChange={(open) => { if (!open) close(); }}>
    <div className="overlay-body form-fields">
      {engine === "grok_build" && !active && <Field label="登录方式">{(attrs) =>
        <Select {...attrs} value={mode} disabled={busy} onValueChange={setMode} options={[
          { value: "device", label: "设备码" }, { value: "oauth", label: "浏览器回调" },
        ]} />}</Field>}
      {!active && status !== "authenticated" && <Button loading={busy} loadingLabel="正在连接…" onClick={() => void start()}>开始登录</Button>}
      <p role="status">{STATUS[status]}</p>
      {prompt.url?.startsWith("https://") && <a href={prompt.url} target="_blank" rel="noopener noreferrer">打开厂商授权页 ↗</a>}
      {prompt.device_code && <div className="llm-actions"><strong className="cli-device-code">{prompt.device_code}</strong>
        <Button variant="secondary" onClick={() => {
          if (!navigator.clipboard) { setNotice("请选中设备码并复制。"); return; }
          void navigator.clipboard.writeText(prompt.device_code!).then(() => setNotice("设备码已复制。")).catch(() => setNotice("请选中设备码并复制。"));
        }}>复制设备码</Button></div>}
      {(active || lines.length > 0) && <section aria-label="登录终端"><h3>登录终端</h3>
        <pre className="cli-terminal" role="log" aria-live="polite" tabIndex={0}>{lines.join("\n") || "等待登录提示…"}</pre>
      </section>}
      {active && <>
        <div className="llm-actions" aria-label="终端按键">{KEYS.map(([key, label]) =>
          <Button key={key} variant="secondary" size="compact" disabled={busy || (mode === "device" && key !== "ctrl_c")}
            aria-label={"发送 " + label} onClick={() => void send("input", { key })}>{label}</Button>)}</div>
        {(engine === "agy" || engine === "codebuddy") && <form className="form-fields" onSubmit={(e) => {
          e.preventDefault(); if (!busy && value) void send("input", { text: value });
        }}>
          <Field label={engine === "agy" && prompt.url ? "粘贴授权码" : "登录菜单输入"}>{(attrs) =>
            <Input {...attrs} value={value} type="password" autoComplete="off" maxLength={2048}
              onChange={(e) => setValue(e.target.value)} />}</Field>
          <Button type="submit" variant="secondary" disabled={busy || !value}>发送输入</Button>
        </form>}
        {(mode === "callback" || mode === "oauth") && <form className="form-fields" onSubmit={(e) => {
          e.preventDefault(); if (!busy && callback) void send("callback", { callback_url: callback });
        }}>
          <Field label="粘贴完整回调地址" help="浏览器跳转至 localhost 后可能提示无法打开。请从地址栏复制完整网址。">{(attrs) =>
            <Input {...attrs} value={callback} type="password" autoComplete="off" maxLength={8192}
              onChange={(e) => setCallback(e.target.value)} />}</Field>
          <Button type="submit" variant="secondary" disabled={busy || !callback}>回递回调地址</Button>
        </form>}
      </>}
      {status === "authenticated" && test && <>
        <Button onClick={test} loading={probe?.busy} loadingLabel="正在测试…">执行原生 CLI 探针测试</Button>
        {probe?.result && <p role="status" className="llm-probe-ok number">聊天模型连接成功 · {probe.result.latency_ms} ms</p>}
        <FormError message={probe?.error} />
      </>}
      <FormError message={error} /><p role="status">{notice}</p>
    </div>
    <div className="form-actions"><Button variant="secondary" onClick={close}>{active ? "结束并关闭" : "关闭"}</Button></div>
  </Drawer>;
}

export function CLIConnection({ provider, userId, test, probe, offline, refreshRunner }: {
  offline: boolean; refreshRunner: () => void; provider: LLMProvider; userId: string; test: () => void; probe?: Probe;
}) {
  const path = "/admin/llm-providers/" + provider.id + "/cli-auth";
  const client = useQueryClient();
  const queryKey = cliAuthStatusKey(userId, provider.id, provider.cli_engine);
  const status = useQuery({ queryKey, enabled: !offline, queryFn: ({ signal }) => api<CLIAuthStatus>(path + "/status", { signal }), retry: false });
  const [dialog, setDialog] = useState<"login" | "logout" | null>(null);
  const focusTarget = useRef<HTMLButtonElement>(null);
  const loginButton = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  function focusOnClose() {
    const target = focusTarget.current;
    return target?.disabled ? target.parentElement?.querySelector<HTMLButtonElement>("button:enabled") ?? null : target;
  }
  const logout = useMutation({
    mutationFn: () => api<CLIAuthStatus>(path + "/logout", { method: "POST" }),
    onSuccess: (data) => {
      focusTarget.current = loginButton.current;
      client.setQueryData(queryKey, data); setDialog(null);
      void client.invalidateQueries({ queryKey: ["admin", "llm-providers", userId] });
    },
  });
  const info = offline ? undefined : status.data;
  const badgeTone = offline || status.isError
    ? "warning"
    : status.isPending
      ? "neutral"
      : !info?.installed
        ? "warning"
        : info.authenticated
          ? "success"
          : "neutral";
  return <>
    <Badge tone={badgeTone}>{offline || status.isError ? "Runner 未连接" : status.isPending ? "正在检测…" : !info?.installed ? "CLI 未安装" :
      info.authenticated ? "已登录" : "未登录"}</Badge>
    {info?.version && <p className="muted number">{provider.cli_engine === "grok_build" ? "grok" : provider.cli_engine} {info.version}</p>}
    <div className="llm-actions">
      <Button ref={loginButton} variant="secondary" size="compact" disabled={!info?.installed || info.authenticated}
        onClick={(e) => { focusTarget.current = e.currentTarget; setDialog("login"); }}>网页连接登录</Button>
      <Button variant="danger-ghost" size="compact" disabled={!info || status.isError}
        onClick={(e) => { focusTarget.current = e.currentTarget; logout.reset(); setDialog("logout"); }}>注销凭据</Button>
      {(status.isError || offline) && <Button variant="ghost" size="compact" onClick={() => offline ? refreshRunner() : void status.refetch()}>重新检测</Button>}
    </div>
    {dialog === "login" && provider.cli_engine && <CLILoginDrawer engine={provider.cli_engine} providerName={provider.name} path={path} test={test} probe={probe}
      close={() => setDialog(null)} focusOnClose={focusOnClose}
      refresh={() => void status.refetch()} />}
    {dialog === "logout" && <Dialog open title="注销凭据？" description={"将清除「" + provider.name + "」的登录凭据。再次调用模型前需要重新登录。"}
      onOpenChange={(open) => { if (!open && !logout.isPending) setDialog(null); }}
      focusOnOpen={() => cancel.current} focusOnClose={focusOnClose}>
      <FormError message={logout.error ? errorMessage(logout.error) : undefined} />
      <div className="form-actions"><Button ref={cancel} variant="secondary" disabled={logout.isPending} onClick={() => setDialog(null)}>取消</Button>
        <Button variant="danger" loading={logout.isPending} loadingLabel="正在注销…" onClick={() => logout.mutate()}>确认注销</Button></div>
    </Dialog>}
  </>;
}
