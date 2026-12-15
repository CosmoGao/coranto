import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, CircleAlert, CircleCheck, ExternalLink, FileText, Languages, Layers2, PanelLeftClose, PanelLeftOpen, Plus, Tags } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import type { User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import {
  articleKey, generateArticleEnrichment, relatedQuery, retryArticleEnrichment, tagOptions,
  type ArticleDetail, type ArticleState, type ArticleTag, type Tag, type Translation,
} from "../../api/reader";
import { formatTime } from "../../api/sources";
import { ArticleMarkdown, safeArticleLink } from "../../components/ArticleMarkdown";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { useOptionalProcessingQueue } from "../queue/ProcessingQueue";
import { BasketAction } from "../reports/Basket";

export type UpdateState = Pick<Partial<ArticleState>, "is_read" | "is_starred">;
const MODES = [
  { id: "original", label: "原文" },
  { id: "translated", label: "译文" },
  { id: "parallel", label: "双语对照" },
] as const;
type Mode = typeof MODES[number]["id"];

const normalizedTag = (name: string) => name.normalize("NFKC").toLowerCase().replace(/\s+/gu, "");

function RelatedCoverage({ user, id, onFollow }: { user: User; id: string; onFollow: (id: string) => void }) {
  const query = useQuery(relatedQuery(user, id));
  const denied = query.error instanceof ApiError && [401, 403, 404].includes(query.error.status);
  const related = denied ? undefined : query.data;
  return <section className="reader-related" aria-labelledby="reader-related-title">
    <div className="reader-section-heading">
      <h3 id="reader-related-title">关联事件与多源报道</h3>
      {related?.cluster && related.cluster.source_count > 1 && <Badge>
        <Layers2 aria-hidden="true" />{related.cluster.source_count} 个来源
      </Badge>}
    </div>
    {query.isPending && <Skeleton label="正在查找关联报道…" rows={2} />}
    {query.isError && <div className="reader-section-heading">
      <p className="field-error" role="status">{errorMessage(query.error)}</p>
      <Button variant="secondary" size="compact" onClick={() => void query.refetch()}>重试关联报道</Button>
    </div>}
    {related && !related.items.length && <p className="muted">
      {related.embedding_available ? "近 72 小时暂无匹配的报道。" : "这篇文章暂时没有可用的向量。"}
    </p>}
    {!!related?.items.length && <ul className="reader-related-list">
      {related.items.map((item) => {
        const title = item.title_translated || item.title;
        return <li key={item.id}>
          <div>
            <Link to={`/reader?article=${item.id}`} replace onClick={(event) => {
              if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) onFollow(item.id);
            }}>{title}</Link>
            <p className="reader-meta">{item.source_title} · {formatTime(item.published_at ?? item.fetched_at)}</p>
            {item.one_liner && <p>{item.one_liner}</p>}
          </div>
          <BasketAction id={item.id} title={title} compact inlineFeedback />
        </li>;
      })}
    </ul>}
    {related?.cluster && <Link className="reader-external" to={`/wall?cluster=${related.cluster.id}`}>查看事件全部报道</Link>}
  </section>;
}

function ArticleSummary({ article, user }: { article: ArticleDetail; user: User }) {
  const client = useQueryClient();
  const notify = useToast();
  const queue = useOptionalProcessingQueue();
  const queryKey = articleKey(user, article.id);
  const submit = useMutation({
    mutationFn: (version?: string) => version ? retryArticleEnrichment(article.id, version) : generateArticleEnrichment(article.id),
    onSuccess: async (enrichment) => {
      await client.cancelQueries({ queryKey, exact: true });
      client.setQueryData<ArticleDetail>(queryKey, (current) => current && {
        ...current, enrichment, can_generate_enrichment: false,
        ...(enrichment.status === "completed" && {
          title_translated: enrichment.title_translated,
          one_liner: enrichment.one_liner,
          importance_score: enrichment.importance_score,
        }),
      });
      queue?.invalidateQueue();
      if (enrichment.status === "pending" || enrichment.status === "processing") {
        notify("已加入加工队列");
      }
    },
    onError: () => { void client.invalidateQueries({ queryKey, exact: true }); },
  });
  const { enrichment } = article;
  const failureVersion = enrichment?.can_retry ? enrichment.failure_version : null;
  const inQueue = enrichment?.status === "pending" || enrichment?.status === "processing";
  const billingLabel = enrichment?.billed_scope === "user" ? "个人配额" : "共享预算";

  return <section className="reader-summary" aria-labelledby="reader-summary-title">
    <div className="reader-section-heading reader-summary-header">
      <h3 id="reader-summary-title">AI 情报提要</h3>
      {article.importance_score !== null && (
        <Badge tone={article.importance_score >= 5 ? "emphasis" : article.importance_score >= 4 ? "warning" : "neutral"}>
          重要度 {article.importance_score} / 5
        </Badge>
      )}
    </div>
    {!enrichment && <p className="muted">这篇文章暂无 AI 摘要。</p>}
    {article.can_generate_enrichment && !inQueue && <div className="reader-summary-cta">
      <p className="muted">按需生成一次摘要将使用你的个人 Token 配额。</p>
      <Button variant="secondary" size="compact" loading={submit.isPending}
        loadingLabel="正在提交…" onClick={() => submit.mutate(undefined)}>生成 AI 摘要</Button>
    </div>}
    {enrichment?.status === "failed" && <p className="field-error" role="status">
      {enrichment.retry_id ? "本次重试失败：" : "上次失败："}{enrichment.error_message ?? "摘要加工失败。"}
    </p>}
    {inQueue && <>
      <Skeleton label={enrichment.status === "pending" ? "摘要已排队…" : "正在加工摘要…"} rows={2} />
      {queue && <div className="reader-actions">
        <span className="muted">已加入加工队列</span>
        <Button variant="secondary" size="compact" onClick={(event) => queue.openDrawer(event.currentTarget)}>
          查看加工队列
        </Button>
      </div>}
    </>}
    {enrichment?.previous_error_message && <p className="muted">上次失败：{enrichment.previous_error_message}</p>}
    {enrichment?.status === "completed" && enrichment.retry_id && <p className="muted" role="status">摘要已更新</p>}
    {failureVersion && <div className="reader-actions">
      {enrichment?.retry_billed_scope && enrichment.retry_billed_scope !== enrichment.billed_scope &&
        <span className="muted">重试摘要将使用共享预算。</span>}
      <Button variant="secondary" size="compact" loading={submit.isPending}
        loadingLabel="正在提交…" onClick={() => submit.mutate(failureVersion)}>重试摘要</Button>
    </div>}
    {submit.error && <FormError message={errorMessage(submit.error)} />}
    {article.one_liner && <p className="reader-summary-lead">{article.one_liner}</p>}
    {!!enrichment?.key_points.length && <ul className="reader-summary-points">
      {enrichment.key_points.map((point, index) => <li key={index}>{point}</li>)}
    </ul>}
    {enrichment && <div className="reader-summary-footer">
      <span className="reader-summary-billing" title={`计费归属：${billingLabel}`}>{billingLabel}</span>
    </div>}
  </section>;
}

export function ReaderArticleDetail({
  user, article, onState, updatingState, onEditTags, onTags, onTranslation, onRelated,
  canImmersive = false, immersive = false, onImmersiveChange,
}: {
  user: User;
  article: ArticleDetail;
  onState: (values: UpdateState) => void;
  updatingState: boolean;
  onEditTags: (element: HTMLButtonElement) => void;
  onTags: (tags: ArticleTag[]) => void;
  onTranslation: (translation: Translation) => void;
  onRelated: (id: string) => void;
  canImmersive?: boolean;
  immersive?: boolean;
  onImmersiveChange?: (immersive: boolean) => void;
}) {
  const notify = useToast();
  const queue = useOptionalProcessingQueue();
  const [mode, setMode] = useState<Mode>("original");
  const [translationBusy, setTranslationBusy] = useState(false);
  const [translationError, setTranslationError] = useState("");
  const [tagError, setTagError] = useState("");
  const [adopting, setAdopting] = useState<string | null>(null);
  const { enrichment, translation } = article;
  const available = translation.status === "completed";
  const inQueue = translation.status === "pending" || translation.status === "processing";
  const targetLanguage = translation.status === "already_target_language";
  const heading = article.title_translated || article.title;
  const link = safeArticleLink(article.original_url);
  const names = new Set(article.tags.map(({ name }) => normalizedTag(name)));
  const suggestions = (enrichment?.suggested_tags ?? []).filter((tag) => !names.has(normalizedTag(tag)));
  const displayMode = available ? mode : "original";

  function selectMode(next: Mode) {
    setMode(next);
    if (next !== "parallel" && immersive) {
      onImmersiveChange?.(false);
    }
  }

  async function request() {
    setTranslationError("");
    setTranslationBusy(true);
    try {
      const next = await api<Translation>(`/articles/${article.id}/translate`, { method: "POST" });
      onTranslation(next);
      queue?.invalidateQueue();
      if (next.status === "pending" || next.status === "processing") {
        notify("已加入加工队列");
      }
    } catch (error) {
      setTranslationError(errorMessage(error));
    } finally {
      setTranslationBusy(false);
    }
  }

  async function adopt(name: string) {
    setTagError("");
    setAdopting(name);
    try {
      onTags(await api<ArticleTag[]>(`/articles/${article.id}/tags`, {
        method: "PUT", body: { tag_ids: article.tags.map(({ id }) => id), adopt_suggestions: [name] },
      }));
    } catch (error) {
      setTagError(errorMessage(error));
    } finally {
      setAdopting(null);
    }
  }

  return (
    <article className="reader-article" data-mode={displayMode}>
      <div className="reader-canvas-bar">
        <div className="reader-canvas-bar-left">
          <div className="reader-view-switch" role="group" aria-label="正文视图">
            {MODES.map(({ id, label }) => <Button key={id} size="compact" variant="ghost"
              aria-pressed={displayMode === id} disabled={id !== "original" && !available}
              onClick={() => selectMode(id)}>{label}</Button>)}
          </div>
          {!available && !targetLanguage && <Button variant="secondary" size="compact"
            disabled={inQueue || !article.content_markdown}
            loading={translationBusy} loadingLabel="正在提交…" onClick={() => void request()}>
            <Languages aria-hidden="true" />{translation.status === "failed" ? "重试全文翻译" : "全文翻译"}
          </Button>}
        </div>
        <div className="reader-canvas-bar-right">
          <Button variant="ghost" size="compact" disabled={updatingState} aria-pressed={article.state.is_read}
            onClick={() => onState({ is_read: !article.state.is_read })}>
            <CircleCheck aria-hidden="true" />{article.state.is_read ? "标为未读" : "标为已读"}
          </Button>
          <Button variant="ghost" size="compact" disabled={updatingState} aria-pressed={article.state.is_starred}
            onClick={() => onState({ is_starred: !article.state.is_starred })}>
            <Bookmark aria-hidden="true" />{article.state.is_starred ? "取消收藏" : "收藏"}
          </Button>
          <BasketAction id={article.id} title={heading} inlineFeedback />
          {canImmersive && (displayMode === "parallel" || immersive) && onImmersiveChange && (
            <Button variant="secondary" size="compact" aria-pressed={immersive}
              onClick={() => onImmersiveChange(!immersive)}>
              {immersive ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
              {immersive ? "展开列表" : "沉浸阅读"}
            </Button>
          )}
          {link && <a className="reader-external" href={link} target="_blank" rel="noopener noreferrer">
            打开原网页 <ExternalLink aria-hidden="true" />
          </a>}
        </div>
      </div>

      <div className="reader-article-body">
        <header className="reader-article-header">
          <div className="reader-masthead-meta">
            <span className="reader-kicker">{article.source_title}</span>
            <span className="reader-meta">
              {formatTime(article.published_at ?? article.fetched_at)}
              {article.author && <span> · {article.author}</span>}
            </span>
          </div>
          <h2 tabIndex={-1} data-article-heading>{heading}</h2>
          {heading !== article.title && <p className="reader-article-subtitle">{article.title}</p>}
        </header>

        <ArticleSummary article={article} user={user} />

        <section className="reader-content" aria-label="文章正文">
          {inQueue && <div className="reader-actions">
            <p className="reader-translation-status" role="status">
              {translation.status === "pending" ? "全文翻译已排队（已加入加工队列）" : "正在翻译全文"}
              {translation.completed_parts > 0 ? `，已处理 ${translation.completed_parts} 段` : ""}
            </p>
            {queue && <Button variant="secondary" size="compact" onClick={(event) => queue.openDrawer(event.currentTarget)}>
              查看加工队列
            </Button>}
          </div>}
          {targetLanguage && <p className="muted" role="status">原文已是目标语言（{translation.target_lang}）。</p>}
          {translation.status === "failed" && <p className="field-error" role="status">{translation.error_message}</p>}
          <FormError message={translationError} />
          {displayMode === "parallel" ? (
            <div className="reader-alignment">
              {translation.segments_json.map((segment) => <div className="reader-segment" key={segment.index}>
                <div aria-label="原文段落" lang={article.language ?? undefined}>
                  {segment.index === 0 && <h3>原文</h3>}
                  <ArticleMarkdown value={segment.original_md} base={link} />
                </div>
                <div aria-label="译文段落" lang={translation.target_lang}>
                  {segment.index === 0 && <h3>译文</h3>}
                  <ArticleMarkdown value={segment.translated_md} base={link} />
                </div>
              </div>)}
            </div>
          ) : displayMode === "translated" && translation.translated_markdown ? (
            <div lang={translation.target_lang}><ArticleMarkdown value={translation.translated_markdown} base={link} /></div>
          ) : article.content_markdown ? (
            <div lang={article.language ?? undefined}><ArticleMarkdown value={article.content_markdown} base={link} /></div>
          ) : <EmptyState icon={FileText} title="暂无正文" description="可打开原网页继续阅读。" />}
        </section>

        <section className="reader-article-tags" aria-labelledby="reader-article-tags-title">
          <div className="reader-section-heading">
            <h3 id="reader-article-tags-title">个人标签</h3>
            <Button variant="ghost" size="compact" disabled={!!adopting}
              onClick={(event) => onEditTags(event.currentTarget)} data-reader-edit-tags>
              <Tags aria-hidden="true" />编辑标签
            </Button>
          </div>
          {article.tags.length ? <ul className="reader-chips" aria-label="当前标签">
            {article.tags.map((tag) => <li key={tag.id}><Badge>{tag.name}</Badge></li>)}
          </ul> : <p className="muted">暂无标签</p>}
          {!!suggestions.length && <div className="reader-suggestions" aria-label="建议标签">
            <span className="reader-suggestions-label">建议采纳</span>
            {suggestions.map((tag, index) => (
              <button
                key={index}
                type="button"
                className="reader-suggestion-chip"
                aria-label={adopting === tag ? "正在采纳…" : `采纳 ${tag}`}
                aria-busy={adopting === tag || undefined}
                disabled={!!adopting}
                data-loading={adopting === tag || undefined}
                onClick={() => void adopt(tag)}
              >
                {adopting !== tag && <Plus aria-hidden="true" />}
                <span>{adopting === tag ? "正在采纳…" : tag}</span>
              </button>
            ))}
          </div>}
          <FormError message={tagError} />
        </section>

        <RelatedCoverage user={user} id={article.id} onFollow={onRelated} />
      </div>
    </article>
  );
}

export function ArticleTagEditor({ article, tags, loading, error: listError, retry, close, focusOnClose, saved }: {
  article: ArticleDetail; tags: Tag[]; loading: boolean; error: unknown; retry: () => void;
  close: () => void; focusOnClose: () => HTMLElement | null; saved: (tags: ArticleTag[]) => void;
}) {
  const [checked, setChecked] = useState(new Set(article.tags.map(({ id }) => id)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || loading || listError) return;
    setBusy(true);
    setError("");
    try {
      saved(await api<ArticleTag[]>(`/articles/${article.id}/tags`, {
        method: "PUT", body: { tag_ids: [...checked] },
      }));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <Dialog open onOpenChange={(open) => { if (!open && !busy) close(); }} focusOnClose={focusOnClose}
    title="编辑文章标签" description="选择要保留在此文章上的个人标签。">
    <form id="article-tag-editor" className="overlay-body form-fields" onSubmit={(event) => void submit(event)}>
      <FormError message={error} />
      {loading && <Skeleton label="正在加载个人标签…" rows={2} />}
      {!!listError && <EmptyState icon={CircleAlert} title="无法加载标签" description={errorMessage(listError)}
        action={<Button variant="secondary" onClick={retry}>重试</Button>} />}
      {!loading && !listError && !tags.length && <p>还没有个人标签。请在标签管理新建，或从文章建议中采纳。</p>}
      {tagOptions(tags).map(({ value, label }) => <Checkbox key={value} label={label} checked={checked.has(value)}
        disabled={busy} onCheckedChange={(include) => {
          setChecked((items) => {
            const updated = new Set(items);
            if (include) updated.add(value);
            else updated.delete(value);
            return updated;
          });
        }} />)}
    </form>
    <div className="form-actions">
      <Button variant="secondary" disabled={busy} onClick={close}>取消</Button>
      <Button form="article-tag-editor" type="submit" loading={busy} loadingLabel="正在保存…" disabled={loading || !!listError}>保存标签</Button>
    </div>
  </Dialog>;
}
