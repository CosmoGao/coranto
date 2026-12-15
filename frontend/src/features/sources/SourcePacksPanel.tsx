import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, PackageOpen, Plus } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import type { User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import {
  packPath, packQuery, packsKey, packsQuery, type PackDetail, type PackSubscribeResult, type SourcePack,
} from "../../api/sharing";
import { sourceNames, sourcesKey } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { PermissionPage } from "../WorkspacePages";
import { SourceHealthBadge } from "./SourceHealthBadge";
import { PackEditor, PackPagination, PackSubscribeDialog } from "./SourcePackDialogs";

const SIZES = [20, 50, 100].map((size) => ({ value: String(size), label: size + " 条" }));
const FILTERS = { q: "", category: "" };
type Overlay = { view: "publish" } | { view: "detail"; pack: SourcePack }
  | { view: "edit" | "subscribe" | "delete"; pack: PackDetail };

function PackDetails({ userId, summary, close, focusOnClose, next }: {
  userId: string; summary: SourcePack; close: () => void; focusOnClose: () => HTMLElement | null;
  next: (overlay: Overlay) => void;
}) {
  const query = useQuery(packQuery(userId, summary.id));
  const data = query.data;
  const available = data?.items.some((item) => !item.already_subscribed);

  return <Drawer open title={data?.name ?? summary.name} description="共享源包详情"
    className="source-pack-overlay" focusOnClose={focusOnClose} onOpenChange={(open) => { if (!open) close(); }}>
    <div className="overlay-form">
      <div className="overlay-body source-pack-content">
        {query.isPending && <Skeleton variant="list" rows={3} label="正在读取源包…" />}
        {query.isError && <EmptyState icon={CircleAlert} title="无法读取源包" description={errorMessage(query.error)}
          action={<Button variant="secondary" onClick={() => void query.refetch()}>重试详情</Button>} />}
        {data && !query.isError && <>
          <dl className="source-card-data source-pack-meta">
            <div><dt>分类</dt><dd>{data.category || "—"}</dd></div>
            <div><dt>发布者</dt><dd>{data.owner_display_name || "—"}</dd></div>
          </dl>
          {data.is_official && <div><Badge tone="info">官方推荐</Badge></div>}
          {data.description && <p>{data.description}</p>}
          <h3>信息源 · <span className="number">{data.items.length}</span></h3>
          {data.items.length === 0 && <p className="muted">此源包目前没有可订阅的公开源。</p>}
          {data.items.length > 0 && <ul className="source-pack-items">
            {data.items.map((item) => <li key={item.id}>
              <div className="source-pack-row">
                <strong>{item.title}</strong>
                <SourceHealthBadge status={item.health_status} />
              </div>
              <p className="muted">{sourceNames[item.source_type]} · {item.already_subscribed ? "已订阅" : "未订阅"}</p>
              {item.note && <p>{item.note}</p>}
            </li>)}
          </ul>}
          {data.items.length > 0 && !available && <p className="muted">你已订阅包内所有可用源。</p>}
        </>}
      </div>
      <div className="form-actions">
        {data?.can_edit && !query.isError && <>
          <Button variant="danger-ghost" onClick={() => next({ view: "delete", pack: data })}>删除源包</Button>
          <Button variant="secondary" onClick={() => next({ view: "edit", pack: data })}>编辑源包</Button>
        </>}
        <Button disabled={!available || query.isError}
          onClick={() => { if (data) next({ view: "subscribe", pack: data }); }}>订阅源包</Button>
      </div>
    </div>
  </Drawer>;
}

export function SourcePacksPanel({ user }: { user: User }) {
  const cache = useQueryClient();
  const toast = useToast();
  const opener = useRef<HTMLButtonElement>(null);
  const publish = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const [overlay, setOverlay] = useState<Overlay>();
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [draft, setDraft] = useState(FILTERS);
  const [filters, setFilters] = useState(FILTERS);
  const key = packsKey(user.id);
  const list = useQuery({
    ...packsQuery(user.id, page, size, filters.q, filters.category), placeholderData: keepPreviousData,
  });
  const denied = list.error instanceof ApiError ? list.error.status : null;
  const isFiltered = !!(filters.q || filters.category);

  const close = () => setOverlay(undefined);
  const focusOnClose = () => opener.current?.isConnected ? opener.current : publish.current;
  const restoreDetail = (pack: PackDetail) => setOverlay({ view: "detail", pack });
  const refresh = () => void cache.invalidateQueries({ queryKey: key });
  const remove = useMutation({
    networkMode: "always",
    mutationFn: (id: string) => api<void>(packPath(id), { method: "DELETE" }),
    onSuccess: () => {
      if (page > 1 && list.data?.items.length === 1) setPage(page - 1);
      close();
      refresh();
      toast("已删除源包");
    },
  });

  function reset() {
    setDraft(FILTERS);
    setFilters(FILTERS);
    setPage(1);
  }
  function apply(event: FormEvent) {
    event.preventDefault();
    setFilters({ q: draft.q.trim(), category: draft.category.trim() });
    setPage(1);
  }
  function subscribed(result: PackSubscribeResult) {
    close();
    refresh();
    void cache.invalidateQueries({ queryKey: sourcesKey(user.id) });
    for (const group of ["reader", "wall", "clusters"]) {
      void cache.invalidateQueries({ queryKey: [group, user.id] });
    }
    const summary = [
      "新增 " + result.subscribed + " 个订阅",
      result.existing > 0 && "已有 " + result.existing + " 个",
      result.skipped > 0 && "跳过 " + result.skipped + " 个不可用的源",
    ].filter(Boolean).join("，");
    toast(summary, result.skipped > 0 ? "info" : "success");
  }

  if (denied === 401 || denied === 403) return <PermissionPage sessionExpired={denied === 401} />;

  return <section className="source-pack-content" aria-label="团队共享源包">
    <div className="source-pack-row">
      <h2>源包列表</h2>
      <Button ref={publish} onClick={(event) => { opener.current = event.currentTarget; setOverlay({ view: "publish" }); }}>
        <Plus aria-hidden="true" />发布源包
      </Button>
    </div>
    <Card className="source-pack-list">
      <form className="source-pack-filters" role="search" aria-label="筛选源包" onSubmit={apply}>
        <Field label="搜索源包">{(field) => <Input {...field} maxLength={255}
          value={draft.q} onChange={(event) => setDraft({ ...draft, q: event.target.value })} />}</Field>
        <Field label="按分类筛选">{(field) => <Input {...field} maxLength={64}
          value={draft.category} onChange={(event) => setDraft({ ...draft, category: event.target.value })} />}</Field>
        <div className="source-actions">
          <Button variant="secondary" type="submit">应用</Button>
          <Button variant="ghost" onClick={reset}>重置</Button>
        </div>
      </form>
      {list.isPending && <Skeleton variant="cards" rows={3} label="正在读取团队源包…" />}
      {list.isError && <div className="list-error" role="status">
        <span>{list.data ? "刷新失败，当前显示上一次结果。" : errorMessage(list.error)}</span>
        <Button variant="secondary" onClick={() => void list.refetch()}>重试列表</Button>
      </div>}
      {list.data && list.data.items.length === 0 && <EmptyState icon={PackageOpen} heading="h3"
        title={isFiltered ? "没有符合条件的源包" : "此页暂无团队源包"}
        description={isFiltered ? "调整名称或分类后再搜索。" : "可从你的公开订阅中选择信息源并发布。"}
        action={isFiltered ? <Button variant="secondary" onClick={reset}>清除筛选</Button> : undefined} />}
      {!!list.data?.items.length && <ul className="source-pack-items">
        {list.data.items.map((pack) => <li key={pack.id} className="source-pack-row">
          <div className="source-pack-content">
            <div className="source-actions"><h3>{pack.name}</h3>{pack.is_official && <Badge tone="info">官方推荐</Badge>}</div>
            <p className="muted number">
              {[pack.category, pack.owner_display_name, pack.source_count + " 个公开源"].filter(Boolean).join(" · ")}
            </p>
            {pack.description && <p>{pack.description}</p>}
          </div>
          <Button variant="secondary" aria-label={"查看源包 " + pack.name} onClick={(event) => {
            opener.current = event.currentTarget;
            setOverlay({ view: "detail", pack });
          }}>查看源包</Button>
        </li>)}
      </ul>}
      {list.data && <div className="user-footer">
        <p className="number" role="status">共 {list.data.total} 个源包{list.isFetching && " · 正在更新…"}</p>
        <PackPagination data={list.data} label="共享源包分页" updating={list.isPlaceholderData} change={setPage}>
          <div className="page-size">
            <Select aria-label="每页条数" value={String(size)} options={SIZES}
              onValueChange={(value) => { setSize(Number(value)); setPage(1); }} />
          </div>
        </PackPagination>
      </div>}
    </Card>
    {overlay?.view === "detail" && <PackDetails userId={user.id} summary={overlay.pack} close={close}
      focusOnClose={focusOnClose} next={(next) => { remove.reset(); setOverlay(next); }} />}
    {(overlay?.view === "publish" || overlay?.view === "edit") && <PackEditor user={user}
      pack={overlay.view === "edit" ? overlay.pack : undefined}
      close={() => { if (overlay.view === "edit") restoreDetail(overlay.pack); else close(); }}
      focusOnClose={focusOnClose} saved={() => {
        if (overlay.view === "publish") { reset(); toast("已发布源包"); }
        else toast("已保存源包");
        close();
        refresh();
      }} />}
    {overlay?.view === "subscribe" && <PackSubscribeDialog userId={user.id} pack={overlay.pack}
      close={() => restoreDetail(overlay.pack)} focusOnClose={focusOnClose} saved={subscribed} />}
    {overlay?.view === "delete" && <Dialog open title="删除源包"
      description={`删除「${overlay.pack.name}」后，成员已添加的订阅仍可使用。`}
      className="source-pack-overlay" focusOnOpen={() => cancel.current} focusOnClose={focusOnClose}
      onOpenChange={(open) => { if (!open && !remove.isPending) restoreDetail(overlay.pack); }}>
      {remove.error && <div className="overlay-body"><FormError message={errorMessage(remove.error)} /></div>}
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={remove.isPending}
          onClick={() => restoreDetail(overlay.pack)}>取消</Button>
        <Button variant="danger" loading={remove.isPending} loadingLabel="正在删除…"
          onClick={() => remove.mutate(overlay.pack.id)}>删除源包</Button>
      </div>
    </Dialog>}
  </section>;
}
