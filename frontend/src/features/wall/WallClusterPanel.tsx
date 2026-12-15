import { useQuery } from "@tanstack/react-query";
import { Layers2, Plus } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import type { User } from "../../api/accounts";
import { errorMessage } from "../../api/client";
import { clusterDetailQuery, type ClusterWindow } from "../../api/clusters";
import { formatTime } from "../../api/sources";
import { wallClustersQuery, wallPolling, type WallWidget } from "../../api/wall";
import { Button } from "../../components/ui/Button";
import { Select } from "../../components/ui/Fields";
import { Drawer } from "../../components/ui/Overlay";
import { Badge, Card, FormError } from "../../components/ui/Surfaces";
import { useBasket } from "../reports/Basket";
import { WallQueryContent } from "./WallQueryContent";
import { CLUSTER_WINDOWS, wallWidgetTitle } from "./wallLayout";

export function WallClusterComparison({ user, id, close, focusOnClose, refreshSeconds }: {
  user: User; id: string; close: () => void; focusOnClose: () => HTMLElement | null; refreshSeconds?: number;
}) {
  const detail = useQuery({ ...clusterDetailQuery(user, id), ...wallPolling(refreshSeconds ?? false) });
  const basket = useBasket();
  const [basketError, setBasketError] = useState("");
  const [basketMessage, setBasketMessage] = useState("");
  const cluster = detail.isError ? undefined : detail.data;
  const missing = cluster?.articles.filter(({ id }) => !basket.ids.has(id)).map(({ id }) => id) ?? [];
  const remaining = basket.query.data ? basket.query.data.limit - basket.ids.size : null;
  const full = remaining !== null && missing.length > remaining;

  return <Drawer open onOpenChange={(open) => { if (!open) close(); }} focusOnClose={focusOnClose}
    title="多源报道对比" description="对照各来源的标题、发布时间和摘要。">
    <div className="overlay-body wall-cluster-detail">
      <WallQueryContent label="事件报道" query={detail}>{(result) => <>
        <div>
          <h3>{result.title}</h3>
          <p className="muted">{result.source_count} 个来源 · {result.article_count} 篇报道</p>
        </div>
        <ul className="wall-entries">
          {result.articles.map((article) => <li key={article.id}>
            <div className="wall-line">
              <strong>{article.source_title}</strong>
              {article.is_primary && <Badge>主报道</Badge>}
              {article.is_near_duplicate && <Badge>近似重复</Badge>}
            </div>
            <Link className="wall-link" to={`/reader?article=${article.id}`}>{article.title_translated || article.title}</Link>
            <p className="muted">{formatTime(article.published_at ?? article.fetched_at)}</p>
            {article.one_liner && <p>{article.one_liner}</p>}
          </li>)}
        </ul>
      </>}</WallQueryContent>
      <FormError message={basketError} />
      <span className="visually-hidden" role="status">{basketMessage}</span>
    </div>
    <div className="form-actions">
      {full && <p className="muted">选材篮还可加入 {remaining} 篇，此事件有 {missing.length} 篇待加入。</p>}
      <Button variant="secondary" onClick={close}>返回大屏</Button>
      {cluster && <Button disabled={!basket.available || full || !missing.length}
        loading={basket.change.isPending && basket.change.variables?.action === "add"}
        loadingLabel="正在加入…" onClick={() => {
          setBasketError("");
          setBasketMessage("");
          basket.change.mutate({ action: "add", ids: missing, inlineFeedback: true }, {
            onSuccess: () => setBasketMessage("已将事件报道加入选材篮。"),
            onError: (error) => setBasketError(errorMessage(error)),
          });
        }}>
        <Plus aria-hidden="true" />{missing.length ? "整簇加入选材篮" : "整簇已在选材篮"}
      </Button>}
    </div>
  </Drawer>;
}

export function WallClusterPanel({ user, widget, refreshSeconds, open }: {
  user: User; widget: WallWidget<"clusters">; refreshSeconds?: number;
  open: (id: string, button: HTMLButtonElement) => void;
}) {
  const [window, setWindow] = useState(widget.config.window);
  const clusters = useQuery(wallClustersQuery(user, window, widget.config, refreshSeconds));
  const heading = useId();
  const label = wallWidgetTitle(widget);

  return <section className="wall-panel" aria-labelledby={heading}>
    <div className="wall-line">
      <h2 id={heading}><Layers2 aria-hidden="true" />{label}</h2>
      <Select aria-label={label + "时间范围"} value={window} options={CLUSTER_WINDOWS}
        onValueChange={(value) => setWindow(value as ClusterWindow)} />
    </div>
    <Card className="wall-surface">
      <WallQueryContent label={label} query={clusters}>{({ items }) => items.length
        ? <ul className="wall-entries wall-cluster-list">
          {items.map((cluster) => <li key={cluster.id}>
            <button className="wall-cluster-card" type="button" aria-haspopup="dialog"
              onClick={(event) => open(cluster.id, event.currentTarget)}>
              <span className="wall-cluster-meta wall-chips">
                <Badge><Layers2 aria-hidden="true" />{cluster.source_count} 个来源</Badge>
                <span className="wall-caption number">{cluster.article_count} 篇报道</span>
              </span>
              <span className="wall-cluster-title">{cluster.title}</span>
              {cluster.summary && <span className="wall-cluster-summary">{cluster.summary}</span>}
            </button>
          </li>)}
        </ul>
        : <p className="wall-empty">{widget.config.multi_source_only ? "这一时段暂无多源事件。" : "这一时段暂无事件。"}</p>}
      </WallQueryContent>
    </Card>
  </section>;
}
