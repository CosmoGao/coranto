import { Bookmark, CircleAlert, CircleCheck, ExternalLink, FileText, Languages, Tags } from "lucide-react";
import { useState, type FormEvent } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, errorMessage } from "../../api/client";
import { tagOptions, type ArticleDetail, type ArticleState, type ArticleTag, type Tag, type Translation } from "../../api/reader";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";

export type UpdateState = Pick<Partial<ArticleState>, "is_read" | "is_starred">;
const MODES = [
  { id: "original", label: "原文" },
  { id: "translated", label: "译文" },
  { id: "parallel", label: "双语对照" },
] as const;
type Mode = typeof MODES[number]["id"];

function safeLink(url: string, base?: string): string {
  try {
    const result = new URL(url, base);
    return (result.protocol === "https:" || result.protocol === "http:") && !result.username && !result.password
      ? result.href : "";
  } catch {
    return "";
  }
}

function ArticleMarkdown({ value, base }: { value: string; base: string }) {
  return <div className="article-markdown">
    <Markdown skipHtml remarkPlugins={[remarkGfm]} urlTransform={(url) => safeLink(url, base)}
      components={{
        h1: ({ children }) => <h3>{children}</h3>,
        h2: ({ children }) => <h3>{children}</h3>,
        a: ({ href, children }) => href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>,
        img: ({ src, alt }) => src ? <a href={src} target="_blank" rel="noopener noreferrer">{alt || "打开原文图片"}</a> : <span>{alt}</span>,
        table: ({ children }) => <div className="article-table" role="region" aria-label="正文表格" tabIndex={0}><table>{children}</table></div>,
      }}>{value}</Markdown>
  </div>;
}

const normalizedTag = (name: string) => name.normalize("NFKC").toLowerCase().replace(/\s+/gu, "");

export function ReaderArticleDetail({
  article, onState, updatingState, onEditTags, onTags, onTranslation,
}: {
  article: ArticleDetail;
  onState: (values: UpdateState) => void;
  updatingState: boolean;
  onEditTags: (element: HTMLButtonElement) => void;
  onTags: (tags: ArticleTag[]) => void;
  onTranslation: (translation: Translation) => void;
}) {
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
  const link = safeLink(article.original_url);
  const names = new Set(article.tags.map(({ name }) => normalizedTag(name)));
  const suggestions = (enrichment?.suggested_tags ?? []).filter((tag) => !names.has(normalizedTag(tag)));
  const displayMode = available ? mode : "original";

  async function request() {
    setTranslationError("");
    setTranslationBusy(true);
    try {
      onTranslation(await api<Translation>(`/articles/${article.id}/translate`, { method: "POST" }));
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
    <article className="reader-article">
      <header className="reader-article-header">
        <div className="reader-meta">{article.source_title} · {formatTime(article.published_at ?? article.fetched_at)}
          {article.author && <span> · {article.author}</span>}</div>
        <h2>{heading}</h2>
        {heading !== article.title && <p className="muted">{article.title}</p>}
        <div className="reader-actions">
          <Button variant="secondary" size="compact" disabled={updatingState} aria-pressed={article.state.is_read}
            onClick={() => onState({ is_read: !article.state.is_read })}>
            <CircleCheck aria-hidden="true" />{article.state.is_read ? "标为未读" : "标为已读"}
          </Button>
          <Button variant="secondary" size="compact" disabled={updatingState} aria-pressed={article.state.is_starred}
            onClick={() => onState({ is_starred: !article.state.is_starred })}>
            <Bookmark aria-hidden="true" />{article.state.is_starred ? "取消收藏" : "收藏"}
          </Button>
          {link && <a className="reader-external" href={link} target="_blank" rel="noopener noreferrer">打开原网页 <ExternalLink aria-hidden="true" /></a>}
        </div>
      </header>

      <section className="reader-summary" aria-labelledby="reader-summary-title">
        <div className="reader-section-heading">
          <h3 id="reader-summary-title">AI 摘要</h3>
          {article.importance_score !== null && <Badge tone={article.importance_score >= 4 ? "warning" : "neutral"}>
            重要度 {article.importance_score} / 5
          </Badge>}
        </div>
        {enrichment?.status === "failed" && <p className="field-error" role="status">{enrichment.error_message ?? "摘要加工失败。"}</p>}
        {(enrichment?.status === "pending" || enrichment?.status === "processing") && <Skeleton label={enrichment.status === "pending" ? "摘要已排队…" : "正在加工摘要…"} rows={2} />}
        {!enrichment && <p className="muted">这篇文章暂无 AI 摘要。</p>}
        {article.one_liner && <p>{article.one_liner}</p>}
        {!!enrichment?.key_points.length && <ul>{enrichment.key_points.map((point, index) => <li key={index}>{point}</li>)}</ul>}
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
          <span>建议采纳</span>
          {suggestions.map((tag, index) => <Button key={index} size="compact" variant="secondary" aria-label={`采纳 ${tag}`}
            disabled={!!adopting} loading={adopting === tag} loadingLabel="正在采纳…" onClick={() => void adopt(tag)}>{tag}</Button>)}
        </div>}
        <FormError message={tagError} />
      </section>

      <section className="reader-content" aria-label="文章正文">
        <div className="reader-content-tools">
          <div className="reader-actions" role="group" aria-label="正文视图">
            {MODES.map(({ id, label }) => <Button key={id} size="compact" variant="ghost"
              aria-pressed={displayMode === id} disabled={id !== "original" && !available} onClick={() => setMode(id)}>{label}</Button>)}
          </div>
          {!available && !targetLanguage && <Button size="compact" disabled={inQueue || !article.content_markdown}
            loading={translationBusy} loadingLabel="正在提交…" onClick={() => void request()}>
            <Languages aria-hidden="true" />{translation.status === "failed" ? "重试全文翻译" : "全文翻译"}
          </Button>}
        </div>
        {inQueue && <p className="reader-translation-status" role="status">
          {translation.status === "pending" ? "全文翻译已排队" : "正在翻译全文"}
          {translation.completed_parts > 0 ? `，已处理 ${translation.completed_parts} 段` : ""}
        </p>}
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
