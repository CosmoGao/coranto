import * as Popover from "@radix-ui/react-popover";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, ChevronLeft, ChevronRight, CircleAlert, Filter, Inbox, Layers2, Link2, RefreshCw, Search, X } from "lucide-react";
import { useEffect, useEffectEvent, useId, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { api, errorMessage } from "../../api/client";
import { clustersKey } from "../../api/clusters";
import {
  articleKey, detailQuery, listQuery, readerDetails, readerLists, readerSourcesQuery, tagQuery, tagsKey,
  type Article, type ArticleDetail, type ArticleSort, type ArticleState, type ArticleTag, type ReaderFilters,
  type EnrichmentBatchReceipt,
} from "../../api/reader";
import { formatTime, groupQuery, sourcesKey } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Input, Select } from "../../components/ui/Fields";
import { Drawer } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { useOptionalProcessingQueue } from "../queue/ProcessingQueue";
import { useBasket } from "../reports/Basket";
import { WechatImportDialog } from "../sources/WechatImportDialog";
import { ArticleTagEditor, ReaderArticleDetail, type UpdateState } from "./ArticleDetails";
import { ReaderFilterPane } from "./ReaderFilters";
import { SummaryRetryConfirmation, SummaryRetryResult, type SelectedSummary } from "./SummaryRetryBatch";

const EMPTY_FILTERS: ReaderFilters = {
  q: "", source_id: "", group_id: "", tag_ids: "", is_read: "", is_starred: "", enrichment_status: "", dedupe_clusters: false,
};
const SORTS = [
  { value: "published_desc", label: "最近发布" },
  { value: "fetched_desc", label: "最近入库" },
  { value: "importance_desc", label: "重要度优先" },
];
const BATCH = {
  read: { label: "标为已读", values: { is_read: true } },
  unread: { label: "标为未读", values: { is_read: false } },
  star: { label: "收藏", values: { is_starred: true } },
  unstar: { label: "取消收藏", values: { is_starred: false } },
};
const WIDTH = "(min-width: 1200px)";
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;

function useDesktop() {
  const [wide, setWide] = useState(() => matchMedia(WIDTH).matches);
  useEffect(() => {
    const query = matchMedia(WIDTH);
    const change = () => setWide(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  return wide;
}

function ArticleRow({ item, current, selected, disabled, toggle, onOpen, buttonRef }: {
  item: Article; current: boolean; selected: boolean; disabled: boolean;
  toggle: () => void; onOpen: () => void; buttonRef: (button: HTMLButtonElement | null) => void;
}) {
  const title = item.title_translated || item.title;
  const unread = !item.state.is_read;
  const highImportance = item.importance_score !== null && item.importance_score >= 4;
  const multiSource = !!(item.cluster && item.cluster.source_count > 1);
  const hasChips = highImportance || item.state.is_starred || item.enrichment_summary?.status === "failed" || multiSource || item.tags.length > 0;
  return (
    <li className="reader-row" data-current={current || undefined} data-unread={unread ? "true" : undefined}>
      <Checkbox className="reader-check" label={`选择 ${title}`} checked={selected} disabled={disabled} onCheckedChange={toggle} />
      <button type="button" className="reader-open" ref={buttonRef} aria-current={current || undefined} onClick={onOpen}>
        <span className="reader-meta">
          {unread && <span className="reader-unread-dot" aria-hidden="true" />}
          <span>{item.source_title} · {formatTime(item.published_at ?? item.fetched_at)}</span>
          {unread && <span className="reader-unread-label"> · 未读</span>}
        </span>
        <strong className="reader-row-title">{title}</strong>
        {title !== item.title && <span className="reader-original-title">{item.title}</span>}
        {item.one_liner && <span className="reader-excerpt">{item.one_liner}</span>}
        {hasChips && <span className="reader-chips">
          {highImportance && (
            <Badge tone={item.importance_score! >= 5 ? "emphasis" : "warning"}>
              重要度 {item.importance_score}/5
            </Badge>
          )}
          {item.state.is_starred && <Badge>已收藏</Badge>}
          {item.enrichment_summary?.status === "failed" && <Badge tone="danger">摘要失败</Badge>}
          {multiSource && <Badge>
            <Layers2 aria-hidden="true" />关联 {item.cluster!.source_count} 个来源
          </Badge>}
          {item.tags.map((tag) => <Badge key={tag.id}>{tag.name}</Badge>)}
        </span>}
      </button>
    </li>
  );
}

export function ReaderPage({ user }: { user: User }) {
  const client = useQueryClient();
  const notify = useToast();
  const basket = useBasket();
  const queue = useOptionalProcessingQueue();
  const desktop = useDesktop();
  const filterTitleId = useId();
  const [params, setParams] = useSearchParams();
  const candidate = params.get("article") ?? "";
  const selectedArticle = uuid.test(candidate) ? candidate : "";
  const batchCandidate = params.get("summary_batch") ?? "";
  const summaryBatchId = uuid.test(batchCandidate) ? batchCandidate : "";
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [draft, setDraft] = useState("");
  const [sort, setSort] = useState<ArticleSort>("published_desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [checked, setChecked] = useState(new Map<string, Article["enrichment_summary"]>());
  const [batch, setBatch] = useState<keyof typeof BATCH>("read");
  const [retrySelection, setRetrySelection] = useState<SelectedSummary[] | null>(null);
  const [retryReceipt, setRetryReceipt] = useState<EnrichmentBatchReceipt | null>(null);
  const [filterOpen, setFilterOpen] = useState(false);
  const [immersive, setImmersive] = useState(false);
  const [trackedArticle, setTrackedArticle] = useState(selectedArticle);
  const [editor, setEditor] = useState<string | null>(null);
  const articleButtons = useRef(new Map<string, HTMLButtonElement>());
  const articleList = useRef<HTMLElement>(null);
  const detailScroll = useRef<HTMLElement>(null);
  const detailOpener = useRef<HTMLButtonElement>(null);
  const relatedTarget = useRef<string | null>(null);
  const tagOpener = useRef<HTMLButtonElement>(null);
  const filterTrigger = useRef<HTMLButtonElement>(null);
  const retryTrigger = useRef<HTMLButtonElement>(null);

  if (trackedArticle !== selectedArticle) {
    setTrackedArticle(selectedArticle);
    if (immersive) setImmersive(false);
  }
  const activeImmersive = desktop && !!selectedArticle && immersive;

  const groups = useQuery(groupQuery(user.id));
  const sources = useQuery(readerSourcesQuery(user.id));
  const tags = useQuery(tagQuery(user.id));
  const articles = useQuery({
    ...listQuery(user, filters, sort, page, pageSize), placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
  const detail = useQuery({
    ...detailQuery(user, selectedArticle), enabled: !!selectedArticle,
    refetchInterval: ({ state }) => {
      const article = state.data;
      return article && [article.enrichment?.status, article.translation.status].some(
        (status) => status === "pending" || status === "processing",
      ) ? 1600 : false;
    },
  });

  function updateArticle(id: string, update: Partial<ArticleDetail>) {
    client.setQueryData<ArticleDetail>(articleKey(user, id), (data) => data && { ...data, ...update });
  }
  function invalidateStates() {
    void client.invalidateQueries({ queryKey: readerLists(user.id) });
    void client.invalidateQueries({ queryKey: sourcesKey(user.id) });
  }
  const stateChange = useMutation({
    mutationFn: ({ id, values }: { id: string; values: UpdateState }) =>
      api<ArticleState>(`/articles/${id}/state`, { method: "PATCH", body: values }),
    onSuccess: (state, { id }) => {
      updateArticle(id, { state });
      invalidateStates();
    },
  });
  const batchChange = useMutation({
    mutationFn: (ids: string[]) => api<{ updated: number }>("/articles/batch-state", {
      method: "POST", body: { article_ids: ids, ...BATCH[batch].values },
    }),
    onSuccess: ({ updated }) => {
      setChecked(new Map());
      invalidateStates();
      if (selectedArticle) void client.invalidateQueries({ queryKey: articleKey(user, selectedArticle) });
      notify(`已更新 ${updated} 篇文章`);
    },
  });

  useEffect(() => {
    detailScroll.current?.scrollTo({ top: 0 });
  }, [selectedArticle]);
  useEffect(() => {
    if (detail.data && relatedTarget.current === detail.data.id) {
      relatedTarget.current = null;
      detailScroll.current?.querySelector<HTMLElement>("[data-article-heading]")?.focus();
    }
  }, [detail.data]);

  function chooseArticle(id: string) {
    if (id) detailOpener.current = articleButtons.current.get(id) ?? null;
    if (id !== selectedArticle) setImmersive(false);
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      if (id) next.set("article", id);
      else next.delete("article");
      return next;
    }, { replace: true });
  }

  function pageState(next: number) {
    setPage(next);
    setChecked(new Map());
    batchChange.reset();
    articleList.current?.scrollTo({ top: 0 });
  }
  function changeFilters(values: Partial<ReaderFilters>) {
    setFilters((current) => ({ ...current, ...values }));
    setFilterOpen(false);
    pageState(1);
  }
  function apply(event: FormEvent) {
    event.preventDefault();
    changeFilters({ q: draft.trim() });
  }
  function reset() {
    setDraft("");
    setSort("published_desc");
    changeFilters(EMPTY_FILTERS);
  }

  function batchSubmitted(receipt: EnrichmentBatchReceipt) {
    setRetryReceipt(receipt);
    setRetrySelection(null);
    setChecked(new Map());
    articleList.current?.scrollTo({ top: 0 });
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      next.set("summary_batch", receipt.batch_id);
      return next;
    }, { replace: true });
    void client.invalidateQueries({ queryKey: readerLists(user.id) });
    void client.invalidateQueries({ queryKey: readerDetails(user.id) });
    queue?.invalidateQueue();
    if (receipt.queued > 0) {
      notify(`已加入加工队列（排队 ${receipt.queued} 篇）`);
    }
  }

  function updateTags(id: string, next: ArticleTag[]) {
    updateArticle(id, { tags: next });
    void client.invalidateQueries({ queryKey: tagsKey(user.id) });
    void client.invalidateQueries({ queryKey: readerLists(user.id) });
  }

  function openEditor(element?: HTMLButtonElement) {
    if (!detail.data) return;
    tagOpener.current = element ?? document.querySelector<HTMLButtonElement>("[data-reader-edit-tags]");
    setEditor(detail.data.id);
  }

  const onShortcut = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || event.isComposing) return;
    if (event.target instanceof HTMLElement && event.target.closest(
      'input, textarea, select, [role="combobox"], [contenteditable]:not([contenteditable="false"])',
    )) return;
    if (document.querySelector('[role="dialog"], [role="listbox"]')) return;
    const key = event.key.toLowerCase();
    if (key === "j" || key === "k") {
      const items = articles.data?.items ?? [];
      if (articles.isPlaceholderData || !items.length) return;
      event.preventDefault();
      const current = items.findIndex((item) => item.id === selectedArticle);
      const next = items[current < 0 ? 0 : Math.max(0, Math.min(current + (key === "j" ? 1 : -1), items.length - 1))];
      const wasImmersive = activeImmersive;
      chooseArticle(next.id);
      if (desktop) {
        if (wasImmersive) requestAnimationFrame(() => articleButtons.current.get(next.id)?.focus());
        else articleButtons.current.get(next.id)?.focus();
      }
      return;
    }
    if (!detail.data || event.repeat) return;
    if (key === "t") {
      event.preventDefault();
      openEditor();
    } else if (key === "b" && basket.available) {
      event.preventDefault();
      basket.toggle(detail.data.id);
    } else if ((key === "m" || key === "s") && !stateChange.isPending && !batchChange.isPending) {
      event.preventDefault();
      const article = detail.data;
      stateChange.mutate({ id: article.id, values: key === "m" ? { is_read: !article.state.is_read } : { is_starred: !article.state.is_starred } });
    }
  });
  useEffect(() => {
    const handle = (event: KeyboardEvent) => onShortcut(event);
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- Effect Event 在监听期间读取最新的页面状态。
  }, []);

  const filtered = Object.values(filters).some(Boolean);
  const activePaneFilterCount = [
    filters.group_id,
    filters.source_id,
    filters.tag_ids,
    filters.enrichment_status === "failed",
    filters.dedupe_clusters,
  ].filter(Boolean).length;
  const items = articles.data?.items ?? [];
  const selected = items.filter((item) => checked.has(item.id));
  const selectionCount = selected.length;
  const retryable = selected.flatMap<SelectedSummary>(({ id }) => {
    const seen = checked.get(id);
    return seen?.can_retry && seen.failure_version
      ? [{ article_id: id, failure_version: seen.failure_version, billed_scope: seen.retry_billed_scope ?? seen.billed_scope }]
      : [];
  });
  const hasReadOnlySummary = selected.some(({ enrichment_summary: summary }) =>
    summary?.status === "failed" && (summary.retry_billed_scope ?? summary.billed_scope) === "system_shared" && !summary.can_retry,
  );
  const canSelect = !articles.isPlaceholderData && !batchChange.isPending;
  const sourceError = sources.error ?? groups.error;
  const pane = <ReaderFilterPane filters={filters} groups={groups.data ?? []} sources={sources.data ?? []} tags={tags.data ?? []}
    sourcePending={sources.isPending || groups.isPending} tagsPending={tags.isPending}
    sourceError={sourceError} tagsError={tags.error} change={changeFilters}
    retrySources={() => { void sources.refetch(); void groups.refetch(); }} retryTags={() => void tags.refetch()} />;
  const articlePanel = <>
    {selectedArticle && detail.isPending && <div className="reader-detail-status"><Skeleton label="正在加载文章详情…" variant="article" /></div>}
    {detail.isError && <div className="reader-detail-status"><EmptyState icon={CircleAlert} title="无法加载文章详情" description={errorMessage(detail.error)}
      action={<Button variant="secondary" onClick={() => void detail.refetch()}>重试详情</Button>} /></div>}
    {stateChange.error && stateChange.variables?.id === selectedArticle && (
      <div className="reader-detail-status"><FormError message={errorMessage(stateChange.error)} /></div>
    )}
    {detail.data && <ReaderArticleDetail key={detail.data.id} user={user} article={detail.data}
      updatingState={stateChange.isPending || batchChange.isPending}
      canImmersive={desktop}
      immersive={activeImmersive}
      onImmersiveChange={setImmersive}
      onState={(values) => stateChange.mutate({ id: detail.data.id, values })}
      onEditTags={openEditor}
      onTags={(next) => updateTags(detail.data.id, next)}
      onRelated={(id) => { relatedTarget.current = id; setImmersive(false); }}
      onTranslation={(translation) => updateArticle(detail.data.id, { translation })} />}
  </>;

  return <div className="reader-page">
    <header className="reader-header">
      <h1>阅读器</h1>
      <div className="reader-header-actions">
        <WechatImportDialog userId={user.id} trigger={<Button variant="secondary">
          <Link2 aria-hidden="true" />导入公众号文章
        </Button>} />
        {desktop && <details className="reader-shortcuts">
          <summary>快捷键</summary>
          <p><kbd>J</kbd> 下一篇 · <kbd>K</kbd> 上一篇 · <kbd>M</kbd> 已读状态 · <kbd>S</kbd> 收藏 · <kbd>B</kbd> 加入或移出选材篮 · <kbd>T</kbd> 标签</p>
        </details>}
      </div>
    </header>
    <div className="reader-grid" data-immersive={activeImmersive ? "true" : undefined}>
      <section className="reader-list" ref={articleList} tabIndex={0} aria-label="文章列表">
        <div className="reader-scope-bar">
          <div className="reader-scope-group" role="group" aria-label="文章范围">
            <Button variant="ghost" size="compact" aria-pressed={!filters.is_read && !filters.is_starred}
              onClick={() => changeFilters({ is_read: "", is_starred: "" })}>全部</Button>
            <Button variant="ghost" size="compact" aria-pressed={filters.is_read === "false"}
              onClick={() => changeFilters({ is_read: filters.is_read === "false" ? "" : "false", is_starred: "" })}>未读</Button>
            <Button variant="ghost" size="compact" aria-pressed={filters.is_starred === "true"}
              onClick={() => changeFilters({ is_read: "", is_starred: filters.is_starred === "true" ? "" : "true" })}>收藏</Button>
          </div>
          {desktop ? <Popover.Root open={filterOpen} onOpenChange={setFilterOpen}>
            <Popover.Trigger asChild>
              <Button ref={filterTrigger} variant="secondary" size="compact" className="reader-filter-trigger"
                data-active={activePaneFilterCount > 0 ? "true" : undefined}>
                <Filter aria-hidden="true" />
                <span>来源与标签</span>
                {activePaneFilterCount > 0 && <span className="reader-filter-count number">{activePaneFilterCount}</span>}
              </Button>
            </Popover.Trigger>
            <Popover.Portal>
              <Popover.Content className="reader-filter-popover" align="end" sideOffset={6} collisionPadding={12}
                aria-labelledby={filterTitleId}>
                <div className="reader-filter-popover-header">
                  <strong id={filterTitleId}>来源与标签</strong>
                  <Popover.Close asChild>
                    <Button variant="ghost" size="compact" iconOnly aria-label="关闭来源与标签"><X aria-hidden="true" /></Button>
                  </Popover.Close>
                </div>
                <div className="reader-filter-popover-body">{pane}</div>
              </Popover.Content>
            </Popover.Portal>
          </Popover.Root> : <Drawer side="left" open={filterOpen} onOpenChange={setFilterOpen}
            title="筛选与来源" description="按来源、阅读状态、标签或摘要状态筛选文章。"
            focusOnClose={() => filterTrigger.current}
            trigger={<Button ref={filterTrigger} variant="secondary" size="compact" className="reader-filter-trigger"
              data-active={activePaneFilterCount > 0 ? "true" : undefined}>
              <Filter aria-hidden="true" />
              <span>筛选与来源</span>
              {activePaneFilterCount > 0 && <span className="reader-filter-count number">{activePaneFilterCount}</span>}
            </Button>}>
            <div className="overlay-body reader-filter-drawer">{pane}</div>
          </Drawer>}
        </div>
        <form className="reader-toolbar" role="search" aria-label="筛选文章" onSubmit={apply}>
          <div className="reader-search">
            <Input aria-label="搜索文章" placeholder="搜索标题、摘要或正文" maxLength={255} value={draft} onChange={(event) => setDraft(event.target.value)} />
            <Button type="submit" variant="secondary" iconOnly aria-label="搜索"><Search aria-hidden="true" /></Button>
          </div>
          <div className="reader-tools">
            <Select aria-label="文章排序" value={sort} onValueChange={(value) => { setSort(value as ArticleSort); pageState(1); }} options={SORTS} />
            <Button variant="ghost" onClick={reset} disabled={!filtered && !draft && sort === "published_desc"}>重置</Button>
            <Button variant="ghost" iconOnly aria-label="刷新文章" disabled={articles.isFetching} onClick={() => {
              void articles.refetch();
              if (selectedArticle) {
                void detail.refetch();
                void client.invalidateQueries({ queryKey: [...clustersKey(user.id), "related"] });
              }
            }}><RefreshCw aria-hidden="true" /></Button>
          </div>
        </form>
        {summaryBatchId && <SummaryRetryResult userId={user.id} id={summaryBatchId}
          receipt={retryReceipt?.batch_id === summaryBatchId ? retryReceipt : null} />}
        {articles.isPending && <Skeleton label="正在加载文章…" variant="list" />}
        {articles.isError && <EmptyState icon={CircleAlert} title="无法加载文章" description={errorMessage(articles.error)}
          action={<Button variant="secondary" onClick={() => void articles.refetch()}>重试</Button>} />}
        {articles.data && <div className="reader-results" aria-busy={articles.isFetching}>
          <div className="reader-results-heading">
            <span role="status">{articles.isFetching ? "正在更新…" : `共 ${articles.data.total} 篇`}</span>
            {!!items.length && <Checkbox label="本页全选" disabled={!canSelect}
              checked={selectionCount === items.length ? true : selectionCount ? "indeterminate" : false}
              onCheckedChange={(include) => setChecked(new Map(include
                ? items.map(({ id, enrichment_summary }) => [id, checked.has(id) ? checked.get(id) : enrichment_summary])
                : []))} />}
          </div>
          {!!selectionCount && <div className="reader-batch">
            <span>本页已选 {selectionCount} 篇</span>
            <Select aria-label="批量操作" value={batch} disabled={!canSelect} onValueChange={(value) => setBatch(value as keyof typeof BATCH)}
              options={Object.entries(BATCH).map(([value, { label }]) => ({ value, label }))} />
            <Button variant="secondary" disabled={stateChange.isPending || !canSelect} loading={batchChange.isPending} loadingLabel="正在更新…"
              onClick={() => batchChange.mutate(selected.map(({ id }) => id))}>应用到已选</Button>
            <Button variant="secondary" disabled={!canSelect || !basket.available}
              onClick={() => basket.change.mutate({ action: "add", ids: selected.map(({ id }) => id) },
                { onSuccess: () => setChecked(new Map()) })}>加入选材篮</Button>
            <Button ref={retryTrigger} variant="secondary" disabled={!canSelect || !retryable.length}
              onClick={() => setRetrySelection(retryable)}>补跑所选摘要</Button>
            {hasReadOnlySummary && <span className="reader-retry-help">共享摘要由可查看该文章的管理员补跑。</span>}
          </div>}
          <FormError message={batchChange.error ? errorMessage(batchChange.error) : undefined} />
          {items.length ? <ul className="reader-rows">
            {items.map((item) => <ArticleRow key={item.id} item={item} current={item.id === selectedArticle}
              selected={checked.has(item.id)} disabled={!canSelect}
              buttonRef={(button) => { if (button) articleButtons.current.set(item.id, button); else articleButtons.current.delete(item.id); }}
              toggle={() => setChecked((previous) => {
                const next = new Map(previous);
                // 保留勾选时看到的版本，后台刷新后仍由服务端复核。
                if (next.has(item.id)) next.delete(item.id); else next.set(item.id, item.enrichment_summary);
                return next;
              })}
              onOpen={() => chooseArticle(item.id)} />)}
          </ul> : <EmptyState icon={Inbox} title={filtered ? "没有匹配的文章" : page > 1 ? "本页没有文章" : "暂无文章"}
            description={filtered ? "可调整筛选后重新查看。" : page > 1 ? "可返回前一页查看。" : "采集完成后，订阅文章会出现在这里。"}
            action={filtered ? <Button variant="secondary" onClick={reset}>清除筛选</Button>
              : page === 1 && !sources.data?.length ? <Link to="/sources">管理信息源</Link> : undefined} />}
          {(items.length > 0 || page > 1) && <div className="reader-pagination" aria-label="文章分页">
            <Button variant="secondary" iconOnly aria-label="上一页" disabled={page === 1 || !canSelect}
              onClick={() => pageState(page - 1)}><ChevronLeft aria-hidden="true" /></Button>
            <span>第 {page} 页</span>
            <Button variant="secondary" iconOnly aria-label="下一页" disabled={!articles.data.has_next || !canSelect}
              onClick={() => pageState(page + 1)}><ChevronRight aria-hidden="true" /></Button>
            <Select aria-label="每页文章数" value={String(pageSize)} onValueChange={(value) => { setPageSize(Number(value)); pageState(1); }}
              options={[20, 50, 100].map((size) => ({ value: String(size), label: `${size} 篇` }))} />
          </div>}
        </div>}
      </section>

      {desktop ? <section className="reader-detail" ref={detailScroll} tabIndex={0} aria-label="文章详情">
        {selectedArticle ? articlePanel : <div className="reader-detail-status">
          <EmptyState icon={BookOpen} title="选择一篇文章" description="点击标题打开详情，也可以使用 J 和 K 切换。" />
        </div>}
      </section> : <Drawer className="reader-detail-drawer" open={!!selectedArticle}
        onOpenChange={(open) => { if (!open) chooseArticle(""); }} focusOnClose={() => detailOpener.current?.isConnected ? detailOpener.current : articleList.current}
        title="文章详情" description="阅读原文、摘要和全文译文。">
        <section className="overlay-body reader-detail" ref={detailScroll} aria-label="正文与关联报道">{articlePanel}</section>
      </Drawer>}
    </div>
    {retrySelection && <SummaryRetryConfirmation selection={retrySelection}
      close={() => setRetrySelection(null)} submitted={batchSubmitted}
      focusOnClose={() => retryTrigger.current && !retryTrigger.current.disabled ? retryTrigger.current : articleList.current} />}
    {editor && detail.data?.id === editor && <ArticleTagEditor article={detail.data}
      tags={tags.data ?? []} loading={tags.isPending} error={tags.error} retry={() => void tags.refetch()}
      close={() => setEditor(null)} focusOnClose={() => tagOpener.current}
      saved={(next) => { updateTags(editor, next); setEditor(null); notify("文章标签已更新"); }} />}
  </div>;
}
