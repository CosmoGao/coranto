import { api } from "./client";
import { sourcesKey, type Health, type Page, type Source, type SourceType } from "./sources";

export type SourcePack = {
  id: string;
  slug: string;
  name: string;
  description: string;
  category: string;
  is_official: boolean;
  created_by_user_id: string | null;
  owner_display_name: string | null;
  can_edit: boolean;
  source_count: number;
  created_at: string;
  updated_at: string;
};

export type PackSource = {
  id: string;
  title: string;
  source_type: SourceType;
  site_url: string | null;
  feed_url: string | null;
  health_status: Health;
  note: string;
  already_subscribed: boolean;
};

export type PackDetail = SourcePack & { items: PackSource[] };
export type PackFields = Pick<SourcePack, "name" | "description" | "category"> & {
  is_official?: boolean;
  source_ids?: string[];
  notes?: Record<string, string>;
};
export type PackSubscribe = { source_ids: string[]; group_id?: string; create_group_name?: string };
export type PackSubscribeResult = { subscribed: number; existing: number; skipped: number; group_id: string | null };

export const packsKey = (userId: string) => ["source-packs", userId] as const;
export const packPath = (id: string) => "/source-packs/" + id;

export const packsQuery = (userId: string, page: number, size: number, q: string, category: string) => ({
  queryKey: [...packsKey(userId), "list", page, size, q, category],
  queryFn: ({ signal }: { signal: AbortSignal }) => {
    const params = new URLSearchParams({ page: String(page), page_size: String(size), q, category });
    return api<Page<SourcePack>>("/source-packs?" + params, { signal });
  },
  networkMode: "always" as const,
  retry: false as const,
});

export const packQuery = (userId: string, id: string) => ({
  queryKey: [...packsKey(userId), "detail", id],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<PackDetail>(packPath(id), { signal }),
  networkMode: "always" as const,
  retry: false as const,
});

export const packCandidatesQuery = (userId: string, page: number, q: string) => ({
  queryKey: [...sourcesKey(userId), "pack-candidates", page, q],
  queryFn: ({ signal }: { signal: AbortSignal }) => {
    const params = new URLSearchParams({ pack_eligible: "true", sort: "name_asc", page: String(page), q });
    return api<Page<Source>>("/sources?" + params, { signal });
  },
  networkMode: "always" as const,
  retry: false as const,
});
