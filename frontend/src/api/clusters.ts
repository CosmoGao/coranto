import type { User } from "./accounts";
import { api } from "./client";

export type ClusterWindow = "24h" | "72h" | "7d";
export type ClusterSummary = {
  id: string;
  article_count: number;
  source_count: number;
  collapsed_duplicates: number;
};
export type ClusterView = ClusterSummary & {
  title: string;
  summary: string | null;
  lead_article_id: string;
  max_importance: number | null;
  first_seen_at: string;
  last_seen_at: string;
};
export type RelatedArticle = {
  id: string;
  source_id: string;
  source_title: string;
  title: string;
  title_translated: string | null;
  one_liner: string | null;
  published_at: string | null;
  fetched_at: string;
  similarity: number | null;
};
export type ClusterDetail = ClusterView & {
  articles: (RelatedArticle & { is_primary: boolean; is_near_duplicate: boolean })[];
};
export type RelatedArticles = {
  embedding_available: boolean;
  cluster: ClusterSummary | null;
  items: RelatedArticle[];
};

export const clustersKey = (userId: string) => ["clusters", userId] as const;

export const clusterDetailQuery = (user: User, id: string) => ({
  queryKey: [...clustersKey(user.id), "detail", user.preferred_lang, id],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<ClusterDetail>(`/clusters/${id}`, { signal }),
  retry: false as const,
});
