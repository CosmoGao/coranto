import { useQueryClient } from "@tanstack/react-query";
import { Minimize } from "lucide-react";
import { useCallback, useEffect, useState, useSyncExternalStore, type Ref } from "react";
import type { User } from "../../api/accounts";
import { wallKey, type PresentationSettings } from "../../api/wall";
import { ThemeControl } from "../../components/layout/Theme";
import { Button } from "../../components/ui/Button";

const time = new Intl.DateTimeFormat("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });

function WallClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const interval = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(interval);
  }, []);
  return <time className="wall-clock number" aria-label={"当前时间 " + time.format(now)} dateTime={now.toISOString()}>{time.format(now)}</time>;
}

function WallSyncStatus({ user, seconds }: { user: User; seconds: number }) {
  const cache = useQueryClient().getQueryCache();
  const subscribe = useCallback((notify: () => void) => cache.subscribe(notify), [cache]);
  const status = useSyncExternalStore(subscribe, () => {
    const states = cache.findAll({ queryKey: wallKey(user), type: "active" }).map((query) => query.state);
    const lastSync = Math.max(0, ...states.map(({ dataUpdatedAt }) => dataUpdatedAt));
    const last = lastSync ? " · 上次同步 " + time.format(lastSync) : "";
    if (states.some(({ fetchStatus }) => fetchStatus === "paused")) return "网络离线" + last;
    if (states.some(({ fetchStatus }) => fetchStatus === "fetching")) return "刷新中…" + last;
    if (states.some(({ status }) => status === "error")) return "有组件刷新失败" + last;
    return lastSync ? "每 " + seconds + " 秒静默刷新" + last : "等待首次同步";
  });
  return <p className="wall-sync">{status}</p>;
}

export function WallPresentationBar({ user, settings, heading, exitButton, exit }: {
  user: User; settings: PresentationSettings; heading: Ref<HTMLHeadingElement>;
  exitButton: Ref<HTMLButtonElement>; exit: () => void;
}) {
  return <header className="wall-presentation-bar">
    <h1 ref={heading} tabIndex={-1}>邸报 <span lang="en">Coranto</span> · 情报大屏</h1>
    <div className="wall-options">
      {settings.show_clock && <WallClock />}
      <WallSyncStatus user={user} seconds={settings.refresh_interval_seconds} />
      <ThemeControl user={user} quickSwitch />
      <Button ref={exitButton} variant="secondary" onClick={exit}><Minimize aria-hidden="true" />退出投屏</Button>
    </div>
  </header>;
}
