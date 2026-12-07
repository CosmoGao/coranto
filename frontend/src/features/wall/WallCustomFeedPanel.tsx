import { useQuery } from "@tanstack/react-query";
import { Rss, Tag } from "lucide-react";
import { useId } from "react";
import type { User } from "../../api/accounts";
import { wallFeedQuery, type WallWidgetView, type WallWidget } from "../../api/wall";
import { Card } from "../../components/ui/Surfaces";
import { WallArticle, type OpenArticle } from "./WallArticle";
import { WallQueryContent } from "./WallQueryContent";
import { wallWidgetTitle } from "./wallLayout";

export function WallCustomFeedPanel({ user, widget, refreshSeconds, open }: {
  user: User; widget: WallWidget<"tag_feed" | "source_feed"> & Pick<WallWidgetView, "stale_refs_pruned">;
  refreshSeconds?: number; open: OpenArticle;
}) {
  const heading = useId();
  const label = wallWidgetTitle(widget);
  const options = wallFeedQuery(user, widget, refreshSeconds);
  const feed = useQuery(options);
  const Icon = widget.type === "tag_feed" ? Tag : Rss;
  return <section className="wall-panel" aria-labelledby={heading}>
    <Card className="wall-surface">
      <h2 id={heading}><Icon aria-hidden="true" />{label}</h2>
      {widget.stale_refs_pruned && options.enabled &&
        <p className="wall-stale">已移除失效的筛选引用。</p>}
      {options.enabled ? <WallQueryContent query={feed} label={label}>{({ items }) => items.length
        ? <ol className="wall-entries">{items.map((article) =>
          <li key={article.id}><WallArticle article={article} open={open} /></li>)}</ol>
        : <p className="wall-empty">暂无符合筛选条件的文章。</p>
      }</WallQueryContent> : <p className="wall-empty">筛选引用已失效。请在自定义布局中重新选择。</p>}
    </Card>
  </section>;
}
