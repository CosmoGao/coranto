import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowRight, BarChart3, List, Radio, RefreshCw } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import type { User } from "../../api/accounts";
import { driftLink, formatParseRate } from "../../api/drift";
import { formatTime } from "../../api/sources";
import {
  STREAM_REFRESH_SECONDS, streamQuery, wallQuery, type SourceHealth, type TrendWindow, type WallTrends,
} from "../../api/wall";
import { Button } from "../../components/ui/Button";
import { Card, Table } from "../../components/ui/Surfaces";
import { DriftAlertBadge, hasDriftDetails, SourceHealthBadge } from "../sources/SourceHealthBadge";
import { WallArticle, type OpenArticle } from "./WallArticle";
import { WallQueryContent } from "./WallQueryContent";

const STREAM_PREVIEW = 4;
const HEALTH_PREVIEW = 4;

export function WallStreamPanel({ user, open }: { user: User; open: OpenArticle }) {
  const query = useQuery(streamQuery(user));
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  return <section aria-labelledby="wall-stream" className="wall-panel">
    <Card className="wall-surface">
      <div className="wall-line">
        <h2 id="wall-stream"><Radio aria-hidden="true" />实时新情报</h2>
        <Button variant="secondary" size="compact" disabled={query.isFetching || query.fetchStatus === "paused"}
          aria-label="刷新实时新情报" onClick={() => void query.refetch({ cancelRefetch: false })}>
          <RefreshCw aria-hidden="true" />刷新
        </Button>
      </div>
      <p className="wall-caption">
        每 {STREAM_REFRESH_SECONDS} 秒刷新
        <span role="status">{query.isFetching && query.data ? " · 刷新中…" : ""}</span>
      </p>
      <WallQueryContent query={query} label="实时新情报">{({ items }) => items.length ? <>
        <ol className="wall-entries" id={listId}>
          {items.slice(0, expanded ? undefined : STREAM_PREVIEW).map((article) =>
            <li key={article.id}><WallArticle article={article} open={open} compact /></li>)}
        </ol>
        {items.length > STREAM_PREVIEW && <Button variant="ghost" size="compact" aria-expanded={expanded}
          aria-controls={listId} onClick={() => setExpanded(!expanded)}>
          {expanded ? "收起新情报" : `显示全部 ${items.length} 条`}
        </Button>}
      </> : <p className="wall-empty">尚无新情报。已静默的订阅源在此隐藏。</p>}</WallQueryContent>
    </Card>
  </section>;
}

const changeLabel = (change: number) => change > 0 ? "+" + change : String(change);
const CHART_LIMIT = 6;

function TrendChart({ items }: Pick<WallTrends, "items">) {
  const most = items[0].article_count;
  return <>
    <ol className="wall-trend-chart" aria-label="标签热度条形图">
      {items.slice(0, CHART_LIMIT).map((item) => <li key={item.tag_id}>
        <div className="wall-line">
          <span>{item.name}</span>
          <span className="number">{item.article_count} 篇</span>
        </div>
        <div className="wall-bar" aria-hidden="true">
          <span style={{ inlineSize: 100 * item.article_count / most + "%" }} />
        </div>
        <span className="wall-caption number">较上期 {changeLabel(item.change)}</span>
      </li>)}
    </ol>
    {items.length > CHART_LIMIT && <p className="wall-caption">图表显示前 {CHART_LIMIT} 个标签。表格可查看全部。</p>}
  </>;
}

function TrendTable({ items }: Pick<WallTrends, "items">) {
  return <Table label="标签趋势数据区" caption="标签趋势数据（单位：篇）">
    <thead><tr>
      <th scope="col">标签</th><th scope="col">本期</th><th scope="col">上期</th><th scope="col">变化</th>
    </tr></thead>
    <tbody>{items.map((item) => <tr key={item.tag_id}>
      <th scope="row">{item.name}</th><td>{item.article_count}</td><td>{item.previous_count}</td>
      <td>{changeLabel(item.change)}</td>
    </tr>)}</tbody>
  </Table>;
}

export function WallTrendsPanel({ user }: { user: User }) {
  const [window, setWindow] = useState<TrendWindow>("24h");
  const [table, setTable] = useState(false);
  const query = useQuery(wallQuery<WallTrends>(user, "trending-tags?window=" + window));
  return <section aria-labelledby="wall-trends" className="wall-panel">
    <Card className="wall-surface">
      <h2 id="wall-trends"><BarChart3 aria-hidden="true" />热门标签趋势</h2>
      <div className="wall-line">
        <div className="wall-options" role="group" aria-label="标签趋势时间窗口">
          <Button variant="secondary" size="compact" aria-pressed={window === "24h"} onClick={() => setWindow("24h")}>24 小时</Button>
          <Button variant="secondary" size="compact" aria-pressed={window === "7d"} onClick={() => setWindow("7d")}>7 天</Button>
        </div>
        <Button variant="secondary" size="compact" onClick={() => setTable(!table)}>
          {table ? <BarChart3 aria-hidden="true" /> : <List aria-hidden="true" />}
          {table ? "查看图表" : "查看表格"}
        </Button>
      </div>
      <p className="wall-caption">按个人打标时间统计文章数，与紧邻的同长周期比较。</p>
      <WallQueryContent query={query} label="热门标签趋势">{({ items }) => items.length
        ? table ? <TrendTable items={items} /> : <TrendChart items={items} />
        : <p className="wall-empty">这段时间暂无打标记录。可切换时间范围或在阅读器中添加标签。</p>
      }</WallQueryContent>
    </Card>
  </section>;
}

export function WallHealthPanel({ user }: { user: User }) {
  const query = useQuery(wallQuery<SourceHealth[]>(user, "source-health"));
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  return <section aria-labelledby="wall-health" className="wall-panel">
    <Card className="wall-surface">
      <div className="wall-line">
        <h2 id="wall-health"><Activity aria-hidden="true" />信息源健康</h2>
        <Link to="/sources" className="wall-link">管理信息源<ArrowRight aria-hidden="true" /></Link>
      </div>
      <WallQueryContent query={query} label="信息源健康">{(sources) => sources.length ? <>
        <ul className="wall-entries wall-health-list" id={listId}>
          {sources.slice(0, expanded ? undefined : HEALTH_PREVIEW).map((source) => <li key={source.source_id}>
            <div className="wall-line">
              <h3>{source.title}</h3>
              <SourceHealthBadge status={source.health_status} />
            </div>
            <p className="wall-caption">
              最近成功 {source.last_success_at ? <time dateTime={source.last_success_at}>{formatTime(source.last_success_at)}</time> : "—"}
              {" · 连续失败 "}{source.consecutive_failures} 次
              {source.last_parse_rate != null && <>{" · 解析率 "}<span className="number">{formatParseRate(source.last_parse_rate)}</span></>}
            </p>
            {hasDriftDetails(source.health_status, source.active_alert) && <div className="wall-drift">
              {source.active_alert && <DriftAlertBadge alert={source.active_alert} />}
              <Link to={driftLink(source.source_id)} className="wall-link" aria-label={"诊断与修复 " + source.title}>
                诊断与修复<ArrowRight aria-hidden="true" />
              </Link>
            </div>}
            {source.last_error_summary && <p className="wall-source-error">{source.last_error_summary}</p>}
          </li>)}
        </ul>
        {sources.length > HEALTH_PREVIEW && <Button variant="ghost" size="compact" aria-expanded={expanded}
          aria-controls={listId} onClick={() => setExpanded(!expanded)}>
          {expanded ? "收起信息源" : `显示全部 ${sources.length} 个源`}
        </Button>}
      </> : <p className="wall-empty">暂无订阅源。添加源后可查看采集状态。</p>}</WallQueryContent>
    </Card>
  </section>;
}
