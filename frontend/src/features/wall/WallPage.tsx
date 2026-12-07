import { useQuery } from "@tanstack/react-query";
import { LayoutGrid, Maximize, Minimize, Rss, Tag, TriangleAlert } from "lucide-react";
import { useId, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { formatTime } from "../../api/sources";
import { wallQuery, type GroupBy, type MetricKey, type WallCard, type WallColumns, type WallOverview } from "../../api/wall";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Surfaces";
import { BasketAction } from "../reports/Basket";
import { WallArticle, WallArticleDrawer, type OpenArticle } from "./WallArticle";
import { WallClusterPanel } from "./WallClusterPanel";
import { WallQueryContent } from "./WallQueryContent";
import { WallHealthPanel, WallStreamPanel, WallTrendsPanel } from "./WallSidePanels";
import { usePresentation } from "./usePresentation";
import "./wall.css";

const METRICS = [
  { key: "ingested_24h", label: "新入库", recent: true },
  { key: "high_importance_24h", label: "高重要度", recent: true },
  { key: "unread_total", label: "未读总量", recent: false },
  { key: "unhealthy_sources_count", label: "异常信息源", recent: false },
] as const satisfies readonly { key: MetricKey; label: string; recent: boolean }[];

function Overview({ user }: { user: User }) {
  const query = useQuery(wallQuery<WallOverview>(user, "overview"));
  return <section className="wall-panel" aria-label="情报概览">
    <WallQueryContent label="情报概览" query={query}>{(metrics) => <dl className="wall-metrics">
      {METRICS.map(({ key, label, recent }) => {
        const alert = key === "unhealthy_sources_count" && metrics[key] > 0;
        return <Card key={key} className="wall-metric">
          <dt className="wall-line">
            <span>{label}</span>
            <span className="wall-caption">{recent ? "近 24 小时" : "当前"}</span>
          </dt>
          <dd className="wall-metric-value number" data-alert={alert || undefined}>
            {alert && <TriangleAlert aria-hidden="true" />}{metrics[key].toLocaleString("zh-CN")}
          </dd>
          <dd className="wall-caption">
            {metrics.definitions[key]}
            <span className="visually-hidden">
              {recent ? `，${formatTime(metrics.window_24h.start)} 至 ${formatTime(metrics.window_24h.end)}`
                : `，截至 ${formatTime(metrics.window_24h.end)}`}
            </span>
          </dd>
        </Card>;
      })}
    </dl>}</WallQueryContent>
  </section>;
}

const COLUMN_PREVIEW = 3;

function Column({ column, open }: { column: WallColumns["columns"][number]; open: OpenArticle }) {
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  return <Card className="wall-column">
    <div className="wall-column-heading wall-line">
      <h3>{column.title}</h3><span className="wall-caption number">{column.items.length} 篇</span>
    </div>
    <ol className="wall-column-articles" id={listId}>
      {column.items.slice(0, expanded ? undefined : COLUMN_PREVIEW).map((article) =>
        <li key={article.id}><WallArticle article={article} open={open} /></li>)}
    </ol>
    {column.items.length > COLUMN_PREVIEW && <Button variant="ghost" size="compact" aria-expanded={expanded}
      aria-controls={listId} onClick={() => setExpanded(!expanded)}>
      {expanded ? "收起本栏文章" : `再显示 ${column.items.length - COLUMN_PREVIEW} 篇`}
    </Button>}
  </Card>;
}

function Columns({ user, open }: { user: User; open: OpenArticle }) {
  const [group, setGroup] = useState<GroupBy>("tag");
  const query = useQuery(wallQuery<WallColumns>(user, "columns?group_by=" + group + "&limit_per_col=8"));
  return <section className="wall-panel wall-board" aria-labelledby="wall-board">
    <div className="wall-line">
      <h2 id="wall-board"><LayoutGrid aria-hidden="true" />卡片墙</h2>
      <div className="wall-options" role="group" aria-label="卡片分栏方式">
        <Button variant="secondary" size="compact" aria-pressed={group === "tag"} onClick={() => setGroup("tag")}>
          <Tag aria-hidden="true" />主题标签
        </Button>
        <Button variant="secondary" size="compact" aria-pressed={group === "source"} onClick={() => setGroup("source")}>
          <Rss aria-hidden="true" />信息源
        </Button>
      </div>
    </div>
    <WallQueryContent label="卡片墙" query={query}>{({ columns }) => columns.length
      ? <div className="wall-columns">
        {columns.map((column) => <Column key={group + column.id} column={column} open={open} />)}
      </div>
      : <Card className="wall-board-empty">
        <p>{group === "tag" ? "暂无带主题标签的文章。" : "暂无订阅文章。"}</p>
        <Link className="wall-link" to={group === "tag" ? "/reader" : "/sources"}>
          {group === "tag" ? "前往阅读器打标" : "管理信息源"}
        </Link>
      </Card>
    }</WallQueryContent>
  </section>;
}

export function WallPage({ user }: { user: User }) {
  const [article, setArticle] = useState<WallCard | null>(null);
  const [params, setParams] = useSearchParams();
  const cluster = params.get("cluster") ?? "";
  const clusterId = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(cluster) ? cluster : null;
  const opener = useRef<HTMLButtonElement>(null);
  const clusterOpener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { presenting, toggle } = usePresentation(article !== null || clusterId !== null);
  const open: OpenArticle = (selection, trigger) => {
    opener.current = trigger;
    setArticle(selection);
  };
  function chooseCluster(id: string | null) {
    const next = new URLSearchParams(params);
    if (id) next.set("cluster", id);
    else next.delete("cluster");
    setParams(next, { replace: true });
  }
  const FullscreenIcon = presenting ? Minimize : Maximize;
  return <div className="wall-page" data-presenting={presenting || undefined}>
    <header className="page-header wall-header">
      <h1 ref={heading} tabIndex={-1}>情报大屏</h1>
      <Button variant="secondary" onClick={toggle}>
        <FullscreenIcon aria-hidden="true" />{presenting ? "退出投屏" : "全屏投屏"}
      </Button>
    </header>
    <Overview user={user} />
    <div className="wall-dashboard">
      <Columns user={user} open={open} />
      <div className="wall-side">
        <WallClusterPanel user={user} selected={clusterId} open={(id, trigger) => {
          clusterOpener.current = trigger;
          chooseCluster(id);
        }} close={() => chooseCluster(null)}
          focusOnClose={() => clusterOpener.current?.isConnected ? clusterOpener.current : heading.current} />
        <WallStreamPanel user={user} open={open} />
        <WallTrendsPanel user={user} />
        <WallHealthPanel user={user} />
      </div>
    </div>
    <WallArticleDrawer user={user} article={article} close={() => setArticle(null)}
      actions={article ? <BasketAction id={article.id} title={article.title_translated || article.title} /> : undefined}
      focusOnClose={() => opener.current?.isConnected ? opener.current : heading.current} />
  </div>;
}
