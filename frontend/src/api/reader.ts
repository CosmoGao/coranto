import type { User } from "./accounts";
import { api } from "./client";
import { clustersKey, type ClusterSummary, type RelatedArticles } from "./clusters";
import { sourcesKey, type Page, type Source } from "./sources";

export type Tag = {
  id: string;
  parent_id: string | null;
  name: string;
  slug: string;
  color_token: string | null;
  sort_order: number;
  article_count: number;
};
export type ArticleTag = { id: string; name: string; origin: "ai" | "manual" };
export type ArticleState = {
  is_read: boolean;
  is_starred: boolean;
  read_at: string | null;
  starred_at: string | null;
  note: string | null;
};
export type Article = {
  id: string;
  source_id: string;
  source_title: string;
  title: string;
  title_translated: string | null;
  one_liner: string | null;
  importance_score: number | null;
  published_at: string | null;
  fetched_at: string;
  tags: ArticleTag[];
  state: ArticleState;
  cluster?: ClusterSummary | null;
  enrichment_summary?: EnrichmentSummary | null;
};
export type WorkStatus = "pending" | "processing" | "completed" | "failed";
type EnrichmentBilledScope = "user" | "system_shared";
export type EnrichmentSummary = {
  status: WorkStatus;
  billed_scope: EnrichmentBilledScope;
  retry_billed_scope?: EnrichmentBilledScope | null;
  failure_version: string | null;
  can_retry: boolean;
};
export type Enrichment = EnrichmentSummary & Pick<Article, "title_translated" | "one_liner" | "importance_score"> & {
  target_lang: string;
  key_points: string[];
  suggested_tags: string[];
  error_message: string | null;
  previous_error_message: string | null;
  retry_id: string | null;
};
export type EnrichmentBatchSelection = { article_id: string; failure_version: string };
export type EnrichmentBatchReceipt = { batch_id: string; queued: number; skipped: number };
type EnrichmentBatchProgress = EnrichmentBatchReceipt & {
  target_lang: string;
  remaining: number;
  succeeded: number;
  failed: number;
  cancelled?: number;
  entries: {
    position: number;
    status: "pending" | "processing" | "succeeded" | "failed" | "skipped" | "cancelled" | null;
    article_id: string | null;
    title: string | null;
    billed_scope: EnrichmentBilledScope | null;
    reason_code: string | null;
    reason_message: string | null;
  }[];
};
export type Translation = {
  status: WorkStatus | "not_requested" | "already_target_language";
  target_lang: string;
  segments_json: { index: number; original_md: string; translated_md: string }[];
  translated_markdown: string | null;
  completed_parts: number;
  error_code: string | null;
  error_message: string | null;
};
export type ArticleDetail = Article & {
  can_generate_enrichment: boolean;
  author: string | null;
  language: string | null;
  original_url: string;
  content_markdown: string;
  enrichment: Enrichment | null;
  translation: Translation;
};
export type ArticleSort = "published_desc" | "fetched_desc" | "importance_desc";
export type ReaderFilters = {
  q: string;
  source_id: string;
  group_id: string;
  tag_ids: string;
  is_read: string;
  is_starred: string;
  enrichment_status: "failed" | "";
  dedupe_clusters: boolean;
};
export type ArticleFilters = {
  q?: string;
  source_id?: string[] | string;
  group_id?: string;
  tag_ids?: string[] | string;
  tag_mode?: "or" | "and";
  exclude_tag_ids?: string[];
  date_from?: string;
  date_to?: string;
  date_field?: "published_at" | "fetched_at";
  is_read?: boolean | string;
  is_starred?: boolean | string;
  enrichment_status?: "failed" | "";
  min_importance?: number;
  in_basket?: boolean;
  dedupe_clusters?: boolean;
};

export const tagsKey = (userId: string) => ["tags", userId] as const;
export const readerKey = (userId: string) => ["reader", userId] as const;
export const readerLists = (userId: string) => [...readerKey(userId), "list"] as const;
export const readerDetails = (userId: string) => [...readerKey(userId), "article"] as const;
export const articleKey = (user: User, id: string) => [...readerDetails(user.id), user.preferred_lang, id] as const;

export const tagQuery = (userId: string) => ({
  queryKey: tagsKey(userId),
  queryFn: ({ signal }: { signal: AbortSignal }) => api<Tag[]>("/tags", { signal }),
  retry: false,
});

export function listQuery(user: User, filters: ArticleFilters, sort: ArticleSort, page: number, size: number) {
  return {
    queryKey: [...readerLists(user.id), user.preferred_lang, filters, sort, page, size],
    queryFn: ({ signal }: { signal: AbortSignal }) => {
      const params = new URLSearchParams({ sort, page: String(page), page_size: String(size) });
      for (const [key, value] of Object.entries(filters)) {
        if (Array.isArray(value)) {
          for (const id of value) params.append(key, id);
        } else if (value !== undefined && value !== "") {
          params.set(key, String(value));
        }
      }
      return api<Page<Article>>(`/articles?${params}`, { signal });
    },
    retry: false,
  };
}

export const detailQuery = (user: User, id: string) => ({
  queryKey: articleKey(user, id),
  queryFn: ({ signal }: { signal: AbortSignal }) => api<ArticleDetail>(`/articles/${id}`, { signal }),
  retry: false,
});

export function generateArticleEnrichment(id: string) {
  return api<Enrichment>(`/articles/${id}/enrichment`, { method: "POST" });
}

export function retryArticleEnrichment(id: string, failureVersion: string) {
  return api<Enrichment>(`/articles/${id}/enrichment/retry`, {
    method: "POST", body: { failure_version: failureVersion },
  });
}

const enrichmentBatchesPath = "/articles/enrichment/retry-batches";

export function retryEnrichmentBatch(articles: EnrichmentBatchSelection[]) {
  return api<EnrichmentBatchReceipt>(enrichmentBatchesPath, { method: "POST", body: { articles } });
}

export const enrichmentBatchQuery = (userId: string, id: string) => ({
  queryKey: [...readerKey(userId), "enrichment-batch", id],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<EnrichmentBatchProgress>(`${enrichmentBatchesPath}/${id}`, { signal }),
  retry: false as const,
});

export const relatedQuery = (user: User, id: string) => ({
  queryKey: [...clustersKey(user.id), "related", user.preferred_lang, id],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<RelatedArticles>(`/articles/${id}/related`, { signal }),
  retry: false as const,
  refetchInterval: 15_000,
});

export const readerSourcesQuery = (userId: string) => ({
  queryKey: [...sourcesKey(userId), "reader"],
  queryFn: async ({ signal }: { signal: AbortSignal }) => {
    const sources: Source[] = [];
    let page = 1;
    while (true) {
      const result = await api<Page<Source>>(`/sources?page_size=100&page=${page++}&sort=name_asc`, { signal });
      sources.push(...result.items);
      if (!result.has_next) return sources;
    }
  },
  retry: false,
});

export function tagBranches(tags: Tag[], parent: string | null = null): Tag[] {
  return tags.filter((tag) => tag.parent_id === parent);
}

export function tagOptions(tags: Tag[], parent: string | null = null, path = ""): { value: string; label: string }[] {
  return tagBranches(tags, parent).flatMap((tag) => {
    const label = path ? `${path} / ${tag.name}` : tag.name;
    return [{ value: tag.id, label }, ...tagOptions(tags, tag.id, label)];
  });
}
