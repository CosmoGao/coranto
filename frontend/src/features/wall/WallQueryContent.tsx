import { CircleAlert, RotateCw } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { Skeleton, type SkeletonVariant } from "../../components/ui/Surfaces";

export function WallQueryContent<T>({
  label, query, skeletonVariant = "list", skeletonRows = 2, children,
}: {
  label: string;
  query: {
    data: T | undefined;
    error: Error | null;
    isPending: boolean;
    isFetching: boolean;
    fetchStatus: "fetching" | "paused" | "idle";
    refetch: (options: { cancelRefetch: boolean }) => Promise<unknown>;
  };
  skeletonVariant?: SkeletonVariant;
  skeletonRows?: number;
  children: (data: T) => ReactNode;
}) {
  const offline = query.fetchStatus === "paused";
  const denied = query.error instanceof ApiError && [401, 403, 404].includes(query.error.status);
  const data = denied ? undefined : query.data;
  if (query.isPending && !offline) {
    return <Skeleton label={"正在加载" + label + "…"} rows={skeletonRows} variant={skeletonVariant} />;
  }

  return <>
    {offline && <p className="muted" role="status">
      {data === undefined ? "网络离线，恢复连接后将自动加载。" : "网络离线，当前显示上次加载的数据。"}
    </p>}
    {query.error && <div className="wall-error">
      <div role="status">
        <p><CircleAlert aria-hidden="true" />{label}加载失败</p>
        <span>{errorMessage(query.error)}{data !== undefined && " 当前显示上次加载的数据。"}</span>
      </div>
      <Button variant="secondary" size="compact" aria-label={"重试" + label} disabled={query.isFetching || offline}
        onClick={() => void query.refetch({ cancelRefetch: false })}><RotateCw aria-hidden="true" />重试</Button>
    </div>}
    {data !== undefined && children(data)}
  </>;
}
