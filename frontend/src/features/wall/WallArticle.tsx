import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Bookmark, ChevronsUp } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { User } from "../../api/accounts";
import { detailQuery } from "../../api/reader";
import { formatTime } from "../../api/sources";
import { wallPolling, type WallCard } from "../../api/wall";
import { ArticleMarkdown, safeArticleLink } from "../../components/ArticleMarkdown";
import { Drawer } from "../../components/ui/Overlay";
import { Badge } from "../../components/ui/Surfaces";
import { BasketAction, useBasket } from "../reports/Basket";
import { WallQueryContent } from "./WallQueryContent";

export type OpenArticle = (article: WallCard, trigger: HTMLButtonElement) => void;

export function WallArticle({ article, open, compact = false }: {
  article: WallCard; open: OpenArticle; compact?: boolean;
}) {
  const title = article.title_translated || article.title;
  const basket = useBasket();
  const fetched = compact ? article.fetched_at : article.published_at ?? article.fetched_at;
  return <article className="wall-article" data-compact={compact || undefined}>
    <p className="wall-line">
      <span className="wall-article-meta">{article.source_title}</span>
      <time className="wall-article-meta" dateTime={fetched}>{formatTime(fetched)}</time>
    </p>
    <button className="wall-article-title" type="button" aria-haspopup="dialog"
      onClick={(event) => open(article, event.currentTarget)}>
      <span className="visually-hidden">查看文章 </span>{title}
    </button>
    {!compact && title !== article.title && <p className="muted">{article.title}</p>}
    {!compact && article.one_liner && <p>{article.one_liner}</p>}
    <div className="wall-chips">
      {article.importance_score !== null && article.importance_score >= 4 &&
        <Badge tone={article.importance_score >= 5 ? "emphasis" : "warning"}>
          <ChevronsUp aria-hidden="true" />高重要度 {article.importance_score}/5
        </Badge>}
      {!compact && <>
        <span className="muted">{article.state.is_read ? "已读" : "未读"}</span>
        {article.state.is_starred && <Badge><Bookmark aria-hidden="true" />已收藏</Badge>}
        {(basket.query.data ? basket.ids.has(article.id) : article.in_basket) && <Badge>已选材</Badge>}
        {article.tags.map((tag) => <Badge key={tag.id}>{tag.name}</Badge>)}
      </>}
    </div>
    <BasketAction id={article.id} title={title} compact />
  </article>;
}

function ArticlePreview({ user, article, refreshSeconds }: { user: User; article: WallCard; refreshSeconds?: number }) {
  const detail = useQuery({ ...detailQuery(user, article.id), ...wallPolling(refreshSeconds ?? false) });
  return <WallQueryContent label="文章详情" query={detail}>{(data) => {
    const title = data.title_translated || data.title;
    const { content_markdown: manuscript, enrichment } = data;
    const truncated = manuscript.length > 1800;
    const excerpt = truncated ? manuscript.slice(0, 1800).trimEnd() + "\n\n…" : manuscript;
    return <>
      <div className="wall-preview-title">
        <h3>{title}</h3>
        {title !== data.title && <p className="muted" lang={data.language ?? undefined}>{data.title}</p>}
        <p className="wall-line muted">
          <span>{data.source_title}</span>
          <time dateTime={data.published_at ?? data.fetched_at}>{formatTime(data.published_at ?? data.fetched_at)}</time>
        </p>
      </div>
      <section className="wall-preview-section">
        <h3>AI 摘要</h3>
        <p>{data.one_liner || "暂无 AI 摘要。"}</p>
        {!!enrichment?.key_points.length && <ul>{enrichment.key_points.map((point, index) =>
          <li key={index}>{point}</li>)}</ul>}
      </section>
      <section className="wall-preview-section">
        <h3>原文预览</h3>
        {manuscript
          ? <ArticleMarkdown preview value={excerpt} base={safeArticleLink(data.original_url)} />
          : <p className="muted">暂无正文。</p>}
      </section>
    </>;
  }}</WallQueryContent>;
}

export function WallArticleDrawer({ user, article, close, focusOnClose, actions, refreshSeconds }: {
  user: User;
  article: WallCard | null;
  close: () => void;
  focusOnClose: () => HTMLElement | null;
  actions?: ReactNode;
  refreshSeconds?: number;
}) {
  return <Drawer className="wall-drawer" open={article !== null} onOpenChange={(open) => { if (!open) close(); }}
    title="文章详情" description="查看摘要要点和原文预览。" focusOnClose={focusOnClose}>
    {article && <div className="wall-drawer-layout">
      <div className="overlay-body wall-preview"><ArticlePreview user={user} article={article} refreshSeconds={refreshSeconds} /></div>
      <div className="form-actions">
        {actions}
        <Link to={"/reader?article=" + article.id} className="button" data-variant="secondary">
          <span className="button-content">打开阅读器<ArrowRight aria-hidden="true" /></span>
        </Link>
      </div>
    </div>}
  </Drawer>;
}
