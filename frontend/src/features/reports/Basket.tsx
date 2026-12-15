import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CircleAlert, Plus, ShoppingBasket, X } from "lucide-react";
import { createContext, useContext, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { api, errorMessage } from "../../api/client";
import { readerLists } from "../../api/reader";
import { basketKey, type Basket } from "../../api/reports";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { COMPACT_COUNT_MAX, formatCompactCount } from "../../components/ui/compactCount";
import { useToast } from "../../components/ui/Feedback";
import { Drawer } from "../../components/ui/Overlay";
import { EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import "./basket.css";

type Change = ({ action: "add" | "remove"; ids: string[] } | { action: "clear" }) & { inlineFeedback?: boolean };

function useBasketData(userId: string) {
  const client = useQueryClient();
  const notify = useToast();
  const key = basketKey(userId);
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api<Basket>("/basket", { signal }),
    staleTime: 30_000,
    retry: false,
  });
  const change = useMutation({
    scope: { id: userId + ":basket" },
    mutationFn: (input: Change) => {
      const { action } = input;
      if (action === "clear") return api<Basket>("/basket", { method: "DELETE" });
      const { ids } = input;
      if (action === "remove") {
        return api<Basket>("/basket/items/" + ids[0], { method: "DELETE" });
      }
      return ids.length === 1
        ? api<Basket>("/basket/items", { method: "POST", body: { article_id: ids[0] } })
        : api<Basket>("/basket/items/batch", { method: "POST", body: { article_ids: ids } });
    },
    onMutate: () => client.cancelQueries({ queryKey: key, exact: true }),
    onSuccess: (basket, input) => {
      const previous = client.getQueryData<Basket>(key)?.items.length ?? 0;
      client.setQueryData(key, basket);
      void client.invalidateQueries({ queryKey: readerLists(userId) });
      void client.invalidateQueries({ queryKey: ["wall", userId] });
      if (input.inlineFeedback) return;
      if (input.action === "add") {
        notify(basket.items.length > previous ? "已加入报告选材篮" : "文章已在报告选材篮中");
      } else {
        notify(input.action === "clear" ? "报告选材篮已清空" : "已移出报告选材篮");
      }
    },
    onError: (error, input) => { if (!input.inlineFeedback) notify(errorMessage(error), "info"); },
  });
  const ids = new Set((query.data?.items ?? []).map(({ article }) => article.id));
  const toggle = (id: string) => change.mutate({ action: ids.has(id) ? "remove" : "add", ids: [id] });
  return { query, change, ids, toggle, available: !!query.data && !change.isPending };
}

const BasketContext = createContext<ReturnType<typeof useBasketData> | null>(null);

export function BasketProvider({ userId, children }: { userId: string; children: ReactNode }) {
  const value = useBasketData(userId);
  return <BasketContext.Provider value={value}>{children}</BasketContext.Provider>;
}

export function useBasket() {
  const value = useContext(BasketContext);
  if (!value) throw new Error("报告选材篮需要登录后的应用壳");
  return value;
}

export function BasketAction({ id, title, compact = false, inlineFeedback = false }: {
  id: string; title: string; compact?: boolean; inlineFeedback?: boolean;
}) {
  const { ids, toggle, available, change } = useBasket();
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const selected = ids.has(id);
  const busy = change.isPending && change.variables?.action !== "clear" && change.variables?.ids.includes(id);
  const label = selected ? "移出选材篮" : "加入选材篮";
  const button = <Button variant={compact ? "ghost" : "secondary"} size="compact" aria-label={label + (compact ? " " + title : "")}
    disabled={!available} loading={busy} loadingLabel="正在更新…"
    onClick={() => {
      if (!inlineFeedback) {
        toggle(id);
        return;
      }
      setError("");
      setMessage("");
      change.mutate({ action: selected ? "remove" : "add", ids: [id], inlineFeedback: true }, {
        onSuccess: () => setMessage(selected ? "已移出选材篮" : "已加入选材篮"),
        onError: (failure) => setError(errorMessage(failure)),
      });
    }}>
    {selected ? <X aria-hidden="true" /> : <Plus aria-hidden="true" />}{label}
  </Button>;
  return inlineFeedback ? <div>{button}<FormError message={error} />
    <span className="visually-hidden" role="status">{message}</span>
  </div> : button;
}

export function BasketContents({ close, compact = false }: { close?: () => void; compact?: boolean }) {
  const basket = useBasket();
  const [confirmClear, setConfirmClear] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const items = basket.query.data?.items ?? [];
  const count = items.length;
  return <>
    <div className={compact ? undefined : "overlay-body basket-drawer-items"}>
      {basket.query.isPending && <Skeleton label="正在读取选材篮…" rows={2} variant="list" />}
      {basket.query.error && <EmptyState icon={CircleAlert} title="选材篮读取失败"
        description={errorMessage(basket.query.error)}
        action={<Button variant="secondary" onClick={() => void basket.query.refetch()}>重试选材篮</Button>} />}
      {basket.change.error && <p className="field-error" role="alert">{errorMessage(basket.change.error)}</p>}
      {basket.query.data && <>
        {!compact && (
          <div className="basket-count-bar">
            <p className="basket-count-status muted number" role="status">
              已选 {count} / {basket.query.data.limit} 篇
            </p>
          </div>
        )}
        {count ? <ul className="basket-items" aria-label="选材篮文章">
          {items.map(({ id, article }) => {
            const title = article.title_translated || article.title;
            return <li key={id}>
              <div className="basket-item-body">
                {compact ? (
                  <strong className="basket-item-title">{title}</strong>
                ) : (
                  <Link className="basket-item-title" to={"/reader?article=" + article.id} onClick={close}>{title}</Link>
                )}
                <p className="basket-item-meta muted number">
                  {article.source_title} · {formatTime(article.published_at ?? article.fetched_at)}
                </p>
              </div>
              <Button variant="ghost" size="compact" iconOnly aria-label={"移出选材篮 " + title}
                disabled={!basket.available}
                onClick={() => basket.change.mutate({ action: "remove", ids: [article.id] })}><X aria-hidden="true" /></Button>
            </li>;
          })}
        </ul> : <p className="basket-empty muted">从筛选结果、阅读器或情报大屏加入文章。</p>}
      </>}
    </div>
    {!compact && (
      <div className="form-actions basket-drawer-actions" data-confirming={(confirmClear && count > 0) || undefined}>
        {confirmClear && count > 0 ? <>
          <div className="basket-clear-confirm">
            <p className="number">清空选材篮中的 {count} 篇文章？原文章会保留。</p>
          </div>
          <div className="basket-clear-buttons">
            <Button ref={cancel} variant="secondary" disabled={basket.change.isPending}
              onClick={() => setConfirmClear(false)}>保留选材</Button>
            <Button variant="danger" loading={basket.change.isPending} loadingLabel="正在清空…"
              onClick={() => basket.change.mutate({ action: "clear" }, { onSuccess: () => setConfirmClear(false) })}>确认清空</Button>
          </div>
        </> : <>
          <Button variant="danger-ghost" disabled={!count || !basket.available} onClick={() => {
            setConfirmClear(true);
            requestAnimationFrame(() => cancel.current?.focus());
          }}>清空</Button>
          {count > 0 && <Link to="/reports#report-generator" className="button" data-variant="primary" onClick={close}>
            <span className="button-content">去生成报告<ArrowRight aria-hidden="true" /></span>
          </Link>}
        </>}
      </div>
    )}
  </>;
}

export function BasketTrigger({ mobile = false, onClick }: { mobile?: boolean; onClick: (e: HTMLButtonElement) => void }) {
  const { query, ids } = useBasket();
  const count = query.data ? ids.size : null;
  const displayCount = formatCompactCount(count);
  const capped = count !== null && Number.isFinite(count) && Math.floor(count) > COMPACT_COUNT_MAX;
  const exactLabel = count === null ? "报告选材篮" : `报告选材篮 ${count} 篇`;
  const label = capped && displayCount !== null
    ? `报告选材篮 ${displayCount}，共 ${count} 篇`
    : exactLabel;
  return (
    <Button
      variant="secondary"
      size="compact"
      className={mobile ? "basket-trigger-mobile" : "basket-trigger"}
      aria-label={label}
      title={count !== null ? exactLabel : undefined}
      aria-haspopup="dialog"
      data-testid={mobile ? "basket-trigger-mobile" : "basket-trigger-sidebar"}
      onClick={(event) => onClick(event.currentTarget)}
    >
      <ShoppingBasket aria-hidden="true" />
      {!mobile && <span className="basket-trigger-label">选材篮</span>}
      {displayCount !== null && <span className="basket-count number">{displayCount}</span>}
    </Button>
  );
}

export function BasketDrawer({ open, onOpenChange, onNavigate, focusOnClose }: {
  open: boolean; onOpenChange: (open: boolean) => void; onNavigate: () => void;
  focusOnClose: () => HTMLElement | null;
}) {
  return <Drawer open={open} onOpenChange={onOpenChange} title="报告选材篮"
    description="已选文章在切换页面和筛选后保留。" focusOnClose={focusOnClose}>
    <div className="basket-drawer-layout">
      <BasketContents close={onNavigate} />
    </div>
  </Drawer>;
}
