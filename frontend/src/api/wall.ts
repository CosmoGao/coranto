import type { QueryClient } from "@tanstack/react-query";
import type { User } from "./accounts";
import { api } from "./client";
import { clustersKey, type ClusterView, type ClusterWindow } from "./clusters";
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

const wallKey = (user: User) => ["wall", user.id, user.preferred_lang] as const;

export function wallQuery<T>(user: User, endpoint: string) {
  return {
    queryKey: [...wallKey(user), endpoint],
    queryFn: ({ signal }: { signal: AbortSignal }) => api<T>("/wall/" + endpoint, { signal }),
    retry: false as const,
    refetchInterval: 60_000,
  };
}

type WallClusters = { window: ClusterWindow; items: ClusterView[] };

export const wallClustersQuery = (user: User, window: ClusterWindow) => ({
  queryKey: [...clustersKey(user.id), "wall", user.preferred_lang, window],
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api<WallClusters>(`/wall/clusters?window=${window}&multi_source_only=true`, { signal }),
  retry: false as const,
  refetchInterval: 60_000,
});

const STREAM_LIMIT = 30;
export const STREAM_REFRESH_SECONDS = 30;

export function streamQuery(user: User) {
  const queryKey = [...wallKey(user), "stream"];
  return {
    queryKey,
    retry: false as const,
    gcTime: 0,
    refetchInterval: STREAM_REFRESH_SECONDS * 1000,
    queryFn: async ({ signal, client }: { signal: AbortSignal; client: QueryClient }): Promise<StreamData> => {
      const previous = client.getQueryData<StreamData>(queryKey);
      const params = new URLSearchParams({ limit: String(STREAM_LIMIT) });
      if (previous?.cursor) {
        // 保留服务端的微秒精度，避免 JavaScript Date 截断同批入库游标。
        params.set("since", previous.cursor.fetched_at);
        params.set("since_id", previous.cursor.id);
      }
      const page = await api<StreamPage>("/wall/stream?" + params, { signal });
      if (!page.items.length && previous) return previous;

      // 接口返回最新一页，覆盖最近 30 条的展示范围。
      const newIds = new Set(page.items.map(({ id }) => id));
      return {
        items: [...page.items, ...(previous?.items ?? []).filter(({ id }) => !newIds.has(id))].slice(0, STREAM_LIMIT),
        cursor: page.next_since ?? previous?.cursor ?? null,
      };
    },
  };
}
