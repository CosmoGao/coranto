import type { QueryClient } from "@tanstack/react-query";
import type { User } from "./accounts";
import { api } from "./client";
import type { ClusterView, ClusterWindow } from "./clusters";
import type { DriftAlertSummary, DriftState } from "./drift";
import type { Article } from "./reader";
import type { Health, SourceType } from "./sources";

type TimeWindow = { start: string; end: string };
export type MetricKey = "ingested_24h" | "high_importance_24h" | "unread_total" | "unhealthy_sources_count";
export type WallOverview = Record<MetricKey, number> & {
  window_24h: TimeWindow;
  definitions: Record<MetricKey, string>;
};

export type WallCard = Omit<Article, "state" | "cluster"> & {
  state: Pick<Article["state"], "is_read" | "is_starred">;
  in_basket: boolean;
};
export type GroupBy = "tag" | "source";
export type WallColumns = {
  group_by: GroupBy;
  columns: { id: string; title: string; items: WallCard[] }[];
};

type Cursor = { fetched_at: string; id: string };
type StreamPage = { items: WallCard[]; next_since: Cursor | null };
type StreamData = { items: WallCard[]; cursor: Cursor | null };

export type TrendWindow = "24h" | "7d";
export type WallTrends = {
  window: TrendWindow;
  current: TimeWindow;
  previous: TimeWindow;
  items: { tag_id: string; name: string; article_count: number; previous_count: number; change: number }[];
};
export type SourceHealth = {
  source_id: string;
  source_type: SourceType;
  title: string;
  health_status: Health;
  last_success_at: string | null;
  consecutive_failures: number;
  last_error_summary: string | null;
  drift_state: DriftState;
  last_parse_rate: number | null;
  active_alert: DriftAlertSummary | null;
};

export type WallSpan = "full" | "wide" | "narrow";
export const WALL_REFRESH_INTERVALS = [15, 30, 60, 120, 300] as const;
export type PresentationSettings = {
  refresh_interval_seconds: (typeof WALL_REFRESH_INTERVALS)[number];
  show_clock: boolean;
  density: "comfortable" | "compact";
};

type FeedOptions = { min_importance: number | null; limit: number };
type WidgetConfigs = {
  overview: Record<string, never>;
  columns: { group_by: GroupBy; limit_per_col: number };
  clusters: { window: ClusterWindow; limit: number; multi_source_only: boolean };
  stream: { limit: number };
  trends: { window: TrendWindow; view: "chart" | "table" };
  source_health: { limit: number; unhealthy_only: boolean };
  tag_feed: FeedOptions & { tag_ids: string[]; tag_mode: "and" | "or" };
  source_feed: FeedOptions & { source_ids: string[] };
};

export type WallWidgetType = keyof WidgetConfigs;
export type WallWidget<Kind extends WallWidgetType = WallWidgetType> = {
  [Type in Kind]: { id: string; title: string | null; span: WallSpan; visible: boolean; type: Type; config: WidgetConfigs[Type] };
}[Kind];
export type WallWidgetView = WallWidget & { stale_refs_pruned?: boolean };
export type WallLayoutConfig = { schema_version: 1; presentation: PresentationSettings; widgets: WallWidget[] };
export type WallLayoutView = Omit<WallLayoutConfig, "widgets"> & { widgets: WallWidgetView[]; is_default: boolean };

export const wallLayoutKey = (userId: string) => ["wall-layout", userId] as const;
export const wallLayoutQuery = (userId: string) => ({
  queryKey: wallLayoutKey(userId),
  queryFn: ({ signal }: { signal: AbortSignal }) => api<WallLayoutView>("/wall/layout", { signal }),
  retry: false as const,
});
export const saveWallLayout = (body: WallLayoutConfig) => api<WallLayoutView>("/wall/layout", { method: "PUT", body });
export const resetWallLayout = () => api<WallLayoutView>("/wall/layout", { method: "DELETE" });

export const wallKey = (user: User) => ["wall", user.id, user.preferred_lang] as const;
export const wallPolling = (seconds: number | false) => ({
  refetchInterval: seconds === false ? false as const : seconds * 1000,
  refetchIntervalInBackground: false as const,
});

export function wallQuery<T>(user: User, endpoint: string, seconds = 60) {
  return {
    queryKey: [...wallKey(user), endpoint],
    queryFn: ({ signal }: { signal: AbortSignal }) => api<T>("/wall/" + endpoint, { signal }),
    retry: false as const,
    ...wallPolling(seconds),
  };
}

type WallClusters = { window: ClusterWindow; items: ClusterView[] };

export function wallClustersQuery(user: User, window: ClusterWindow,
  config?: Pick<WidgetConfigs["clusters"], "limit" | "multi_source_only">, seconds?: number) {
  const params = new URLSearchParams({
    window, multi_source_only: String(config?.multi_source_only ?? true),
  });
  if (config) params.set("limit", String(config.limit));
  return wallQuery<WallClusters>(user, "clusters?" + params, seconds);
}

export function wallFeedQuery(user: User, widget: WallWidget<"tag_feed" | "source_feed">, seconds?: number) {
  const params = new URLSearchParams({ limit: String(widget.config.limit) });
  if (widget.config.min_importance !== null) params.set("min_importance", String(widget.config.min_importance));
  if (widget.type === "tag_feed") {
    for (const id of widget.config.tag_ids) params.append("tag_ids", id);
    params.set("tag_mode", widget.config.tag_mode);
  } else {
    for (const id of widget.config.source_ids) params.append("source_ids", id);
  }
  return {
    ...wallQuery<{ items: WallCard[] }>(user, "feed?" + params, seconds),
    enabled: params.has("tag_ids") || params.has("source_ids"),
  };
}

export const STREAM_REFRESH_SECONDS = 30;

export function streamQuery(user: User, limit: number, seconds = STREAM_REFRESH_SECONDS) {
  const queryKey = [...wallKey(user), "stream", limit];
  return {
    queryKey,
    retry: false as const,
    gcTime: 0,
    ...wallPolling(seconds),
    queryFn: async ({ signal, client }: { signal: AbortSignal; client: QueryClient }): Promise<StreamData> => {
      const previous = client.getQueryData<StreamData>(queryKey);
      const params = new URLSearchParams({ limit: String(limit) });
      if (previous?.cursor) {
        // 保留服务端的微秒精度，避免 JavaScript Date 截断同批入库游标。
        params.set("since", previous.cursor.fetched_at);
        params.set("since_id", previous.cursor.id);
      }
      const page = await api<StreamPage>("/wall/stream?" + params, { signal });
      if (!page.items.length && previous) return previous;

      // 接口返回最新一页，将增量合并到当前组件配置的展示范围内。
      const newIds = new Set(page.items.map(({ id }) => id));
      return {
        items: [...page.items, ...(previous?.items ?? []).filter(({ id }) => !newIds.has(id))].slice(0, limit),
        cursor: page.next_since ?? previous?.cursor ?? null,
      };
    },
  };
}
