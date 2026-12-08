import { BookOpen, Bookmark, Inbox } from "lucide-react";
import { Link } from "react-router";
import { errorMessage } from "../../api/client";
import { tagBranches, type ReaderFilters as Filters, type Tag } from "../../api/reader";
import type { Group, Source } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox } from "../../components/ui/Fields";
import { Skeleton } from "../../components/ui/Surfaces";

function TagFilters({ tags, parent = null, selected, onSelect }: {
  tags: Tag[]; parent?: string | null; selected: string; onSelect: (id: string) => void;
}) {
  const branches = tagBranches(tags, parent);
  if (!branches.length) return null;
  return <ul className="reader-nav-list">
    {branches.map((tag) => <li key={tag.id}>
      <Button variant="ghost" aria-pressed={selected === tag.id} onClick={() => onSelect(tag.id)}>
        <span>{tag.name}</span><span className="reader-count">{tag.article_count}</span>
      </Button>
      <TagFilters tags={tags} parent={tag.id} selected={selected} onSelect={onSelect} />
    </li>)}
  </ul>;
}

export function ReaderFilterPane({
  filters, groups, sources, tags, sourcePending, tagsPending, sourceError, tagsError, change, retrySources, retryTags,
}: {
  filters: Filters;
  groups: Group[];
  sources: Source[];
  tags: Tag[];
  sourcePending: boolean;
  tagsPending: boolean;
  sourceError: unknown;
  tagsError: unknown;
  change: (values: Partial<Filters>) => void;
  retrySources: () => void;
  retryTags: () => void;
}) {
  const all = { group_id: "", source_id: "", tag_ids: "", is_read: "", is_starred: "" };
  const selectedFeed = !!(filters.group_id || filters.source_id || filters.tag_ids);
  function sourceRows(items: Source[]) {
    return <ul className="reader-nav-list">{items.map((source) => <li key={source.id}>
      <Button variant="ghost" aria-pressed={filters.source_id === source.id} onClick={() => change({
        ...all, source_id: filters.source_id === source.id ? "" : source.id,
      })}>
        <span>{source.subscription.custom_title ?? source.title}</span>
        <span className="reader-count" aria-label={`${source.unread_count} 篇未读`}>{source.unread_count}</span>
      </Button>
    </li>)}</ul>;
  }

  return <nav className="reader-filters-pane" aria-label="阅读器来源与标签">
    <div className="reader-quick">
      <Button variant="ghost" aria-pressed={!selectedFeed && !filters.is_read && !filters.is_starred} onClick={() => change(all)}>
        <BookOpen aria-hidden="true" />全部文章
      </Button>
      <Button variant="ghost" aria-pressed={filters.is_read === "false"}
        onClick={() => change({ ...all, is_read: filters.is_read ? "" : "false" })}><Inbox aria-hidden="true" />未读</Button>
      <Button variant="ghost" aria-pressed={filters.is_starred === "true"}
        onClick={() => change({ ...all, is_starred: filters.is_starred ? "" : "true" })}><Bookmark aria-hidden="true" />收藏</Button>
    </div>
    <Checkbox label="仅看摘要失败" checked={filters.enrichment_status === "failed"}
      onCheckedChange={(checked) => change({ enrichment_status: checked === true ? "failed" : "" })} />
    <section className="reader-nav-section" aria-label="来源分组">
      <h2>来源分组</h2>
      {sourcePending && <Skeleton label="正在加载来源…" rows={2} />}
      {!!sourceError && <div className="reader-inline-error" role="status">
        <p>{errorMessage(sourceError)}</p><Button variant="secondary" size="compact" onClick={retrySources}>重试来源</Button>
      </div>}
      {groups.map((group) => <div key={group.id} className="reader-source-group">
        <Button variant="ghost" aria-pressed={filters.group_id === group.id} onClick={() => change({
          ...all, group_id: filters.group_id === group.id ? "" : group.id,
        })}><strong>{group.name}</strong></Button>
        {sourceRows(sources.filter((source) => source.subscription.group_id === group.id))}
      </div>)}
      {sourceRows(sources.filter((source) => !groups.some((group) => group.id === source.subscription.group_id)))}
      {!sourcePending && !sourceError && !sources.length && <Link to="/sources">添加信息源</Link>}
    </section>
    <section className="reader-nav-section" aria-label="标签筛选">
      <h2>个人标签</h2>
      {tagsPending && <Skeleton label="正在加载标签…" rows={2} />}
      {!!tagsError && <div className="reader-inline-error" role="status">
        <p>{errorMessage(tagsError)}</p><Button variant="secondary" size="compact" onClick={retryTags}>重试标签</Button>
      </div>}
      <TagFilters tags={tags} selected={filters.tag_ids} onSelect={(id) => change({
        ...all, tag_ids: filters.tag_ids === id ? "" : id,
      })} />
      <Link to="/tags">管理标签</Link>
    </section>
  </nav>;
}
