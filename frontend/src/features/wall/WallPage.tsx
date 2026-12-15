import { useQuery } from "@tanstack/react-query";
import { LayoutGrid, Maximize, Rss, Settings2, Tag, TriangleAlert } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { formatTime } from "../../api/sources";
import {
  wallLayoutQuery, wallQuery, type MetricKey, type WallCard, type WallColumns, type WallOverview, type WallWidget, type WallWidgetView,
} from "../../api/wall";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Surfaces";
import { BasketAction } from "../reports/Basket";
import { WallArticle, WallArticleDrawer, type OpenArticle } from "./WallArticle";
import { WallClusterComparison, WallClusterPanel } from "./WallClusterPanel";
import { WallCustomFeedPanel } from "./WallCustomFeedPanel";
import { WallLayoutDrawer } from "./WallLayoutDrawer";
import { WallPresentationBar } from "./WallPresentationBar";
import { WallQueryContent } from "./WallQueryContent";
import { WallHealthPanel, WallStreamPanel, WallTrendsPanel } from "./WallSidePanels";
import { usePresentation } from "./usePresentation";
import { groupWallBands, wallWidgetTitle } from "./wallLayout";
import "./wall.css";

const METRICS = [
  { key: "ingested_24h", label: "新入库", recent: true },
  { key: "high_importance_24h", label: "高重要度", recent: true },
  { key: "unread_total", label: "未读总量", recent: false },
  { key: "unhealthy_sources_count", label: "异常信息源", recent: false },
] as const satisfies readonly { key: MetricKey; label: string; recent: boolean }[];

function Overview({ user, widget, refreshSeconds }: {
  user: User; widget: WallWidget<"overview">; refreshSeconds?: number;
}) {
  const query = useQuery(wallQuery<WallOverview>(user, "overview", refreshSeconds));
  const heading = useId();
  const label = wallWidgetTitle(widget);
  return <section className="wall-panel" aria-labelledby={heading}>
    <h2 id={heading}>{label}</h2>
    <WallQueryContent label={label} query={query} skeletonVariant="cards" skeletonRows={4}>{(metrics) => <dl className="wall-metrics">
      {METRICS.map(({ key, label, recent }) => {
        const alert = key === "unhealthy_sources_count" && metrics[key] > 0;
        return <Card key={key} className="wall-metric" data-alert={alert ? "true" : undefined}>
          <dt className="wall-line">
            <span>{label}</span>
            <span className="wall-caption">{recent ? "近 24 小时" : "当前"}</span>
          </dt>
          <dd className="wall-metric-value number" data-alert={alert ? "true" : undefined}>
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

function Columns({ user, widget, refreshSeconds, open }: {
  user: User; widget: WallWidget<"columns">; refreshSeconds?: number; open: OpenArticle;
}) {
  const [group, setGroup] = useState(widget.config.group_by);
  const query = useQuery(wallQuery<WallColumns>(user, "columns?group_by=" + group + "&limit_per_col=" + widget.config.limit_per_col, refreshSeconds));
  const heading = useId();
  const label = wallWidgetTitle(widget);
  return <section className="wall-panel wall-board" aria-labelledby={heading}>
    <div className="wall-line">
      <h2 id={heading}><LayoutGrid aria-hidden="true" />{label}</h2>
      <div className="wall-options" role="group" aria-label="卡片分栏方式">
        <Button variant="secondary" size="compact" aria-pressed={group === "tag"} onClick={() => setGroup("tag")}>
          <Tag aria-hidden="true" />主题标签
        </Button>
        <Button variant="secondary" size="compact" aria-pressed={group === "source"} onClick={() => setGroup("source")}>
          <Rss aria-hidden="true" />信息源
        </Button>
      </div>
    </div>
    <WallQueryContent label={label} query={query} skeletonVariant="cards" skeletonRows={3}>{({ columns }) => columns.length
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

function Panel({ user, widget, refreshSeconds, open, openCluster }: {
  user: User; widget: WallWidgetView; refreshSeconds?: number; open: OpenArticle;
  openCluster: (id: string, trigger: HTMLButtonElement) => void;
}) {
  const options = { user, refreshSeconds };
  switch (widget.type) {
    case "overview": return <Overview {...options} widget={widget} />;
    case "columns": return <Columns {...options} widget={widget} open={open} />;
    case "clusters": return <WallClusterPanel {...options} widget={widget} open={openCluster} />;
    case "stream": return <WallStreamPanel {...options} widget={widget} open={open} />;
    case "trends": return <WallTrendsPanel {...options} widget={widget} />;
    case "source_health": return <WallHealthPanel {...options} widget={widget} />;
    case "tag_feed":
    case "source_feed": return <WallCustomFeedPanel {...options} widget={widget} open={open} />;
  }
}

export function WallPage({ user }: { user: User }) {
  const layout = useQuery(wallLayoutQuery(user.id));
  const [layoutOpen, setLayoutOpen] = useState(false);
  const [layoutChanges, setLayoutChanges] = useState(0);
  const [article, setArticle] = useState<WallCard | null>(null);
  const [params, setParams] = useSearchParams();
  const cluster = params.get("cluster") ?? "";
  const clusterId = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(cluster) ? cluster : null;
  const opener = useRef<HTMLButtonElement>(null);
  const clusterOpener = useRef<HTMLButtonElement>(null);
  const layoutButton = useRef<HTMLButtonElement>(null);
  const enterButton = useRef<HTMLButtonElement>(null);
  const exitButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { presenting, enter, exit } = usePresentation(article !== null || clusterId !== null);
  const wasPresenting = useRef(false);
  const settings = layout.data?.presentation;
  const refreshSeconds = presenting ? settings?.refresh_interval_seconds : undefined;

  useLayoutEffect(() => {
    if (wasPresenting.current !== presenting) {
      wasPresenting.current = presenting;
      (presenting ? exitButton : enterButton).current?.focus();
    }
  }, [presenting]);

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
  function renderWidget(widget: WallWidgetView) {
    return <div key={widget.id} data-span={widget.span} className="wall-grid-item">
      <Panel key={layoutChanges + ":" + JSON.stringify(widget.config)} user={user} widget={widget}
        refreshSeconds={refreshSeconds} open={open} openCluster={(id, trigger) => {
          clusterOpener.current = trigger;
          chooseCluster(id);
        }} />
    </div>;
  }
  return <div className="wall-page" data-presenting={presenting ? "true" : undefined}
    data-density={presenting ? settings?.density : undefined}>
    {presenting && settings ? <WallPresentationBar user={user} settings={settings} heading={heading}
      exitButton={exitButton} exit={exit} /> : <header className="page-header wall-header">
      <h1 ref={heading} tabIndex={-1}>情报大屏</h1>
      <div className="wall-options" role="group" aria-label="大屏操作">
        <Button ref={layoutButton} variant="secondary" aria-haspopup="dialog" disabled={!settings}
          onClick={() => setLayoutOpen(true)}><Settings2 aria-hidden="true" />自定义布局</Button>
        <Button ref={enterButton} variant="secondary" disabled={!settings} onClick={enter}>
          <Maximize aria-hidden="true" />全屏投屏
        </Button>
      </div>
    </header>}
    <div className="wall-content">
      <WallQueryContent label="大屏布局" query={layout} skeletonVariant="cards" skeletonRows={3}>{({ widgets }) => <div className="wall-bands">
        {groupWallBands(widgets).map((band) => {
          switch (band.kind) {
            case "full":
              return renderWidget(band.widget);
            case "split":
              return <div key={`split:${band.main[0].id}:${band.aside[0].id}`} className="wall-band-split">
                <div className="wall-band-main">{band.main.map(renderWidget)}</div>
                <div className="wall-band-aside">{band.aside.map(renderWidget)}</div>
              </div>;
            case "wide-only":
              return <div key={`wide:${band.widgets[0].id}`} className="wall-band-wide">
                {band.widgets.map(renderWidget)}
              </div>;
            case "narrow-only":
              return <div key={`narrow:${band.widgets[0].id}`} className="wall-band-narrow">
                {band.widgets.map(renderWidget)}
              </div>;
          }
        })}
      </div>}</WallQueryContent>
    </div>
    {layoutOpen && layout.data && <WallLayoutDrawer user={user} layout={layout.data} close={() => setLayoutOpen(false)}
      focusOnClose={() => layoutButton.current} onApplied={() => setLayoutChanges((changes) => changes + 1)} />}
    {clusterId && <WallClusterComparison key={clusterId} user={user} id={clusterId} close={() => chooseCluster(null)}
      refreshSeconds={refreshSeconds}
      focusOnClose={() => clusterOpener.current?.isConnected ? clusterOpener.current : heading.current} />}
    <WallArticleDrawer user={user} article={article} close={() => setArticle(null)} refreshSeconds={refreshSeconds}
      actions={article ? <BasketAction id={article.id} title={article.title_translated || article.title} /> : undefined}
      focusOnClose={() => opener.current?.isConnected ? opener.current : heading.current} />
  </div>;
}
