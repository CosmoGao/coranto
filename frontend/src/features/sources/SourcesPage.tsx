import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowUp, ArrowUpDown, ChevronDown, ChevronLeft, ChevronRight,
  Download, Ellipsis, FolderOpen, History, Link2, Pencil, Plus, Radio, RefreshCw,
  ScanEye, SlidersHorizontal, Sparkles, Trash2, Upload,
} from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { packsKey } from "../../api/sharing";
import {
  formatTime, groupQuery, isScraperSource, sourceNames, sourcesKey, type Page, type Source,
} from "../../api/sources";
import { ActionMenu, type ActionMenuItemEntry } from "../../components/ui/ActionMenu";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Input, Select } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton, Table } from "../../components/ui/Surfaces";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/Tabs";
import { PermissionPage } from "../WorkspacePages";
import { SpecVersionsDrawer } from "../scraper/SpecVersionsDrawer";
import { DriftRepairDrawer } from "./DriftRepairDrawer";
import { ArticleDrawer, GroupDialog, OpmlDialog, SubscriptionDialog } from "./SourceDialogs";
import { DriftAlertBadge, hasDriftDetails, SOURCE_HEALTH, SourceHealthBadge } from "./SourceHealthBadge";
import { SourcePacksPanel } from "./SourcePacksPanel";
import { WechatImportDialog } from "./WechatImportDialog";

const DEFAULT_FILTERS = { q: "", group: "all", kind: "all", health: "all", driftOnly: false };
const SIZES = [20, 50, 100].map((size) => ({ value: String(size), label: size + " 条" }));
type Sort = "created_desc" | "name_asc" | "name_desc";
type Overlay =
  | { mode: "import" | "export" | "groups" | "wechat" }
  | { mode: "preview" | "subscribe" | "leave" | "versions"; source: Source };

function sourceLabel(source: Source) {
  return source.subscription.custom_title || source.title;
}

function SourceKind({ source }: { source: Source }) {
  const name = sourceNames[source.source_type];
  return source.source_type === "ai_sandbox"
    ? <Badge tone="info"><ScanEye aria-hidden="true" />{name}</Badge>
    : name;
}

function SourceRowActions({
  source,
  user,
  fetching,
  error,
  onFetchNow,
  onOpenOverlay,
  onOpenDrift,
}: {
  source: Source;
  user: User;
  fetching: boolean;
  error?: string;
  onFetchNow: (source: Source) => void;
  onOpenOverlay: (trigger: HTMLElement | null, next: Overlay) => void;
  onOpenDrift: (trigger: HTMLElement | null, sourceId: string) => void;
}) {
  const moreRef = useRef<HTMLButtonElement>(null);
  const name = sourceLabel(source);
  const singleImport = source.config_json.mode === "single_import";
  const hasDrift = hasDriftDetails(source.health_status, source.active_alert);
  const canEdit = !singleImport && (source.visibility === "private" || user.role === "admin");
  const hasVersions = isScraperSource(source.source_type);

  const menuItems: ActionMenuItemEntry[] = [];
  if (!singleImport && hasDrift) {
    menuItems.push({
      key: "fetch",
      label: fetching ? "正在提交…" : "立即抓取",
      icon: <RefreshCw aria-hidden="true" />,
      disabled: source.health_status === "paused" || fetching,
      "aria-label": fetching ? "正在提交…" : "立即抓取 " + name,
      onSelect: () => onFetchNow(source),
    });
  }
  if (canEdit) {
    menuItems.push({
      key: "edit",
      label: "编辑",
      icon: <Pencil aria-hidden="true" />,
      to: "/sources/" + source.id + "/edit",
      "aria-label": "编辑 " + name,
    });
  }
  if (hasVersions) {
    menuItems.push({
      key: "versions",
      label: "版本历史",
      icon: <History aria-hidden="true" />,
      "aria-label": "版本历史 " + name,
      onSelect: () => onOpenOverlay(moreRef.current, { mode: "versions", source }),
    });
  }
  menuItems.push({
    key: "subscribe",
    label: "订阅设置",
    icon: <SlidersHorizontal aria-hidden="true" />,
    "aria-label": "订阅设置 " + name,
    onSelect: () => onOpenOverlay(moreRef.current, { mode: "subscribe", source }),
  });
  menuItems.push({ type: "separator", key: "sep-danger" });
  menuItems.push({
    key: "leave",
    label: "取消订阅",
    icon: <Trash2 aria-hidden="true" />,
    tone: "danger",
    "aria-label": "取消订阅 " + name,
    onSelect: () => onOpenOverlay(moreRef.current, { mode: "leave", source }),
  });

  return (
    <div className="source-row-actions">
      <div className="source-actions">
        {hasDrift && (
          <Button
            variant="ghost"
            size="compact"
            aria-label={"诊断与修复 " + name}
            onClick={(event) => onOpenDrift(event.currentTarget, source.id)}
          >
            诊断与修复
          </Button>
        )}
        <Button
          variant="ghost"
          size="compact"
          aria-label={"查看原文 " + name}
          onClick={(event) => onOpenOverlay(event.currentTarget, { mode: "preview", source })}
        >
          查看原文
        </Button>
        {!singleImport && !hasDrift && (
          <Button
            variant="ghost"
            size="compact"
            disabled={source.health_status === "paused"}
            loading={fetching}
            loadingLabel="正在提交…"
            aria-label={"立即抓取 " + name}
            onClick={() => onFetchNow(source)}
          >
            立即抓取
          </Button>
        )}
        <ActionMenu
          label={name + " 更多操作"}
          triggerRef={moreRef}
          trigger={
            <Button
              variant="ghost"
              size="compact"
              iconOnly
              aria-label={"更多操作 " + name}
            >
              <Ellipsis aria-hidden="true" />
            </Button>
          }
          items={menuItems}
        />
      </div>
      {error && <p className="source-error" role="alert">{error}</p>}
    </div>
  );
}

export function SourcesPage({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "packs" ? "packs" : "subscriptions";
  return <section className="sources-page">
    <header className="page-header">
      <div><h1>信息源</h1><p>管理订阅、查看采集状态和入库原文。</p></div>
    </header>
    <Tabs value={tab} activationMode="manual" onValueChange={(value) => {
      const next = new URLSearchParams(params);
      if (value === "packs") { next.set("tab", "packs"); next.delete("drift"); }
      else next.delete("tab");
      setParams(next);
    }}>
      <TabsList aria-label="信息源管理">
        <TabsTrigger value="subscriptions">我的订阅</TabsTrigger>
        <TabsTrigger value="packs">团队共享源包</TabsTrigger>
      </TabsList>
      <TabsContent value="subscriptions" forceMount>
        <MySubscriptions user={user} activeTab={tab === "subscriptions"} />
      </TabsContent>
      <TabsContent value="packs">
        <SourcePacksPanel user={user} />
      </TabsContent>
    </Tabs>
  </section>;
}

function MySubscriptions({ user, activeTab }: { user: User; activeTab: boolean }) {
  const cache = useQueryClient();
  const notify = useToast();
  const groups = useQuery({ ...groupQuery(user.id), enabled: activeTab });
  const [searchParams, setSearchParams] = useSearchParams();
  const driftId = searchParams.get("drift");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [sort, setSort] = useState<Sort>("created_desc");
  const [draft, setDraft] = useState(DEFAULT_FILTERS);
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [overlay, setOverlay] = useState<Overlay>();
  const [active, setActive] = useState<ReadonlySet<string>>(new Set());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState("");
  const opener = useRef<HTMLElement>(null);
  const moreActionsRef = useRef<HTMLButtonElement>(null);
  const newAction = useRef<HTMLAnchorElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const key = sourcesKey(user.id);

  const list = useQuery({
    queryKey: [...key, "list", page, size, sort, filters],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ page: String(page), page_size: String(size), sort });
      if (filters.q) params.set("q", filters.q);
      if (filters.group !== "all") params.set("group_id", filters.group);
      if (filters.kind !== "all") params.set("source_type", filters.kind);
      if (filters.health !== "all") params.set("health_status", filters.health);
      if (filters.driftOnly) params.set("drift_only", "true");
      return api<Page<Source>>("/sources?" + params, { signal });
    },
    refetchInterval: 5000,
    enabled: activeTab,
    placeholderData: keepPreviousData,
    retry: false,
  });

  function apply(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...draft, q: draft.q.trim() });
    setPage(1);
  }
  function reset() {
    setDraft(DEFAULT_FILTERS);
    setFilters(DEFAULT_FILTERS);
    setPage(1);
  }
  function openFrom(trigger: HTMLElement | null, next: Overlay) {
    opener.current = trigger;
    setOverlay(next);
    setRemoveError("");
  }
  function close() { setOverlay(undefined); }
  function showDrift(sourceId: string | null) {
    const params = new URLSearchParams(searchParams);
    if (sourceId) params.set("drift", sourceId);
    else params.delete("drift");
    setSearchParams(params, { replace: true });
  }
  function openDrift(trigger: HTMLElement | null, sourceId: string) {
    opener.current = trigger;
    showDrift(sourceId);
  }
  function focusOnClose() { return opener.current?.isConnected ? opener.current : newAction.current; }
  function refresh() { void cache.invalidateQueries({ queryKey: key }); }

  async function fetchNow(source: Source) {
    setErrors((old) => ({ ...old, [source.id]: "" }));
    setActive((old) => new Set(old).add(source.id));
    try {
      const job = await api<{ coalesced: boolean }>("/sources/" + source.id + "/fetch", { method: "POST" });
      notify(job.coalesced ? "最近一分钟已提交采集" : "采集请求已提交", "info");
      refresh();
    } catch (error) {
      setErrors((old) => ({ ...old, [source.id]: errorMessage(error) }));
    } finally {
      setActive((old) => {
        const next = new Set(old);
        next.delete(source.id);
        return next;
      });
    }
  }

  async function unsubscribe() {
    if (overlay?.mode !== "leave" || removing) return;
    setRemoving(true);
    try {
      await api("/subscriptions/" + overlay.source.subscription.id, { method: "DELETE" });
      cache.removeQueries({ queryKey: ["clusters", user.id] });
      cache.removeQueries({ queryKey: ["reader", user.id] });
      cache.removeQueries({ queryKey: ["wall", user.id] });
      void cache.invalidateQueries({ queryKey: ["basket", user.id] });
      void cache.invalidateQueries({ queryKey: packsKey(user.id) });
      opener.current = null;
      close();
      notify("已取消订阅");
      if (page > 1 && list.data?.items.length === 1) setPage(page - 1);
      refresh();
    } catch (error) {
      setRemoveError(errorMessage(error));
    } finally {
      setRemoving(false);
    }
  }

  function groupName(source: Source) {
    return groups.data?.find((item) => source.subscription.group_id === item.id)?.name
      ?? (source.subscription.group_id && !groups.data ? "—" : "未分组");
  }

  const denied = list.error instanceof ApiError ? list.error.status : null;
  if (denied === 401 || denied === 403) return <PermissionPage sessionExpired={denied === 401} />;
  const filtered = Object.entries(filters).some(([name, value]) => value !== DEFAULT_FILTERS[name as keyof typeof filters]);
  const SortIcon = sort === "name_asc" ? ArrowUp : sort === "name_desc" ? ArrowDown : ArrowUpDown;
  const displayed = list.data?.items ?? [];
  const groupOptions = [
    { value: "all", label: "全部分组" },
    ...(groups.data ?? []).map((group) => ({ value: group.id, label: group.name })),
  ];
  if (draft.group !== "all" && !groupOptions.some(({ value }) => value === draft.group)) {
    groupOptions.push({ value: draft.group, label: "分组已移除" });
  }

  const topMoreItems: ActionMenuItemEntry[] = [
    {
      key: "groups",
      label: "订阅分组",
      icon: <FolderOpen aria-hidden="true" />,
      onSelect: () => openFrom(moreActionsRef.current, { mode: "groups" }),
    },
    {
      key: "wechat",
      label: "导入公众号文章",
      icon: <Link2 aria-hidden="true" />,
      onSelect: () => openFrom(moreActionsRef.current, { mode: "wechat" }),
    },
    {
      key: "import",
      label: "OPML 导入",
      icon: <Upload aria-hidden="true" />,
      onSelect: () => openFrom(moreActionsRef.current, { mode: "import" }),
    },
    {
      key: "export",
      label: "OPML 导出",
      icon: <Download aria-hidden="true" />,
      onSelect: () => openFrom(moreActionsRef.current, { mode: "export" }),
    },
  ];

  return (
    <div className="source-panel">
      <div className="source-panel-bar">
        <h2>订阅列表</h2>
        <div className="source-actions">
          <ActionMenu
            label="更多操作"
            triggerRef={moreActionsRef}
            trigger={
              <Button variant="secondary">
                更多操作<ChevronDown aria-hidden="true" />
              </Button>
            }
            items={topMoreItems}
          />
          <Link to="/sources/studio" className="button" data-variant="secondary">
            <Sparkles aria-hidden="true" />AI 抓取器工作室
          </Link>
          <Link to="/sources/new" ref={newAction} className="button" data-variant="primary">
            <Plus aria-hidden="true" />新增信息源
          </Link>
        </div>
      </div>
      <Card className="source-list">
        <form className="source-filters" role="search" aria-label="筛选信息源" onSubmit={apply}>
          <Input aria-label="搜索信息源" placeholder="搜索名称或 Feed 地址" maxLength={255}
            value={draft.q} onChange={(event) => setDraft({ ...draft, q: event.target.value })} />
          <Select aria-label="按分组筛选" value={draft.group} options={groupOptions}
            onValueChange={(group) => setDraft({ ...draft, group })} />
          <Select aria-label="按类型筛选" value={draft.kind}
            options={[{ value: "all", label: "全部类型" }, ...Object.entries(sourceNames).map(([value, label]) => ({ value, label }))]}
            onValueChange={(kind) => setDraft({ ...draft, kind })} />
          <Select aria-label="按健康状态筛选" value={draft.health}
            options={[{ value: "all", label: "全部健康状态" }, ...Object.entries(SOURCE_HEALTH).map(([value, { label }]) => ({ value, label }))]}
            onValueChange={(health) => setDraft({ ...draft, health })} />
          <Checkbox className="source-drift-filter" label="仅看漂移告警" checked={draft.driftOnly}
            onCheckedChange={(value) => setDraft({ ...draft, driftOnly: value === true })} />
          <div className="source-actions">
            <Button variant="secondary" type="submit">应用</Button>
            <Button variant="ghost" onClick={reset}>重置</Button>
          </div>
        </form>
        {groups.isError && <div className="list-error" role="status">
          <span>无法更新分组。</span><Button variant="secondary" onClick={() => void groups.refetch()}>重试分组</Button>
        </div>}
        {list.isPending && <Skeleton variant="table" rows={5} label="正在读取信息源…" />}
        {list.isError && (
          <div className="list-error" role="status">
            <span>{list.data ? "刷新失败，当前显示上一次结果。" : errorMessage(list.error)}</span>
            <Button variant="secondary" onClick={() => void list.refetch()}>重试列表</Button>
          </div>
        )}
        {list.data && displayed.length === 0 && (
          <EmptyState icon={Radio} heading="h3" title={filtered ? "没有符合筛选条件的订阅" : "此页暂无信息源"}
            description={filtered ? "调整名称、分组或状态后再搜索。" : "通过新增信息源或导入 OPML 建立订阅。"}
            action={filtered ? <Button variant="secondary" onClick={reset}>清除筛选</Button> : undefined} />
        )}
        {displayed.length > 0 && <>
          <div className="desktop-source-list">
            <Table label="信息源列表" caption="订阅信息源和最近采集状态">
              <thead><tr>
                <th scope="col" aria-sort={sort === "name_asc" ? "ascending" : sort === "name_desc" ? "descending" : "none"}>
                  <Button variant="ghost" size="compact" className="sort-name"
                    onClick={() => { setSort(sort === "name_asc" ? "name_desc" : "name_asc"); setPage(1); }}>
                    信息源<SortIcon aria-hidden="true" />
                  </Button>
                </th>
                <th scope="col">分组</th>
                <th scope="col">健康状态</th>
                <th scope="col" className="source-last-fetched">最近采集</th>
                <th scope="col" className="number source-count">入库 / 未读</th>
                <th scope="col">操作</th>
              </tr></thead>
              <tbody>{displayed.map((source) => (
                <tr key={source.id}>
                  <td><strong>{sourceLabel(source)}</strong>
                    <p className="muted"><SourceKind source={source} /> · <span className="source-visibility">
                      {source.visibility === "private" ? "私有" : "公开"}
                    </span></p>
                  </td>
                  <td>{groupName(source)}</td>
                  <td>
                    <div className="source-health-labels">
                      <SourceHealthBadge status={source.health_status} />
                      {source.active_alert && <DriftAlertBadge alert={source.active_alert} />}
                    </div>
                    {source.last_error_summary && <p className="source-error">{source.last_error_summary}</p>}
                  </td>
                  <td className="source-last-fetched">{source.last_fetched_at ? formatTime(source.last_fetched_at) : "待首次采集"}</td>
                  <td className="number source-count">{source.article_count} / {source.unread_count}</td>
                  <td>
                    <SourceRowActions
                      source={source}
                      user={user}
                      fetching={active.has(source.id)}
                      error={errors[source.id]}
                      onFetchNow={(item) => void fetchNow(item)}
                      onOpenOverlay={openFrom}
                      onOpenDrift={openDrift}
                    />
                  </td>
                </tr>
              ))}</tbody>
            </Table>
          </div>
          <ul className="mobile-source-list" aria-label="信息源列表">
            {displayed.map((source) => <li key={source.id}>
              <div className="source-card-heading">
                <h3>{sourceLabel(source)}</h3><SourceHealthBadge status={source.health_status} />
              </div>
              {source.active_alert && <DriftAlertBadge alert={source.active_alert} />}
              <p className="muted"><SourceKind source={source} /> · {source.visibility === "private" ? "私有" : "公开"} · {groupName(source)}</p>
              <dl className="source-card-data">
                <div><dt>最近采集</dt><dd className="number">{source.last_fetched_at ? formatTime(source.last_fetched_at) : "待首次采集"}</dd></div>
                <div><dt>入库 / 未读</dt><dd className="number">{source.article_count} / {source.unread_count}</dd></div>
              </dl>
              {source.last_error_summary && <p className="source-error">{source.last_error_summary}</p>}
              <SourceRowActions
                source={source}
                user={user}
                fetching={active.has(source.id)}
                error={errors[source.id]}
                onFetchNow={(item) => void fetchNow(item)}
                onOpenOverlay={openFrom}
                onOpenDrift={openDrift}
              />
            </li>)}
          </ul>
        </>}
        {list.data && <div className="user-footer">
          <p className="number" role="status">
            共 {list.data.total} 条订阅{list.isFetching && list.isPlaceholderData && " · 正在更新…"}
          </p>
          <nav className="pagination" aria-label="信息源分页">
            <div className="page-size">
              <Select aria-label="每页条数" value={String(size)} options={SIZES}
                onValueChange={(value) => { setSize(Number(value)); setPage(1); }} />
            </div>
            <div className="page-buttons">
              <Button iconOnly variant="secondary" aria-label="上一页" disabled={page === 1 || list.isPlaceholderData}
                onClick={() => setPage(page - 1)}><ChevronLeft aria-hidden="true" /></Button>
              <span className="number">第 {list.data.page} 页</span>
              <Button iconOnly variant="secondary" aria-label="下一页" disabled={!list.data.has_next || list.isPlaceholderData}
                onClick={() => setPage(page + 1)}><ChevronRight aria-hidden="true" /></Button>
            </div>
          </nav>
        </div>}
      </Card>
      <WechatImportDialog
        userId={user.id}
        open={overlay?.mode === "wechat"}
        onOpenChange={(next) => { if (!next && overlay?.mode === "wechat") close(); }}
        focusOnClose={focusOnClose}
      />
      {(overlay?.mode === "import" || overlay?.mode === "export") && <OpmlDialog mode={overlay.mode}
        close={close} focusOnClose={focusOnClose} imported={() => { setPage(1); refresh(); }} />}
      {overlay?.mode === "groups" && <GroupDialog userId={user.id} close={close} focusOnClose={focusOnClose} />}
      {overlay?.mode === "preview" && <ArticleDrawer source={overlay.source} userId={user.id} close={close} focusOnClose={focusOnClose} />}
      {driftId && <DriftRepairDrawer key={driftId} sourceId={driftId} userId={user.id}
        close={() => showDrift(null)} focusOnClose={focusOnClose} />}
      {overlay?.mode === "versions" && <SpecVersionsDrawer sourceId={overlay.source.id} name={sourceLabel(overlay.source)}
        userId={user.id} healthStatus={overlay.source.health_status}
        canRollback={overlay.source.visibility === "private" || user.role === "admin"} close={close} focusOnClose={focusOnClose} />}
      {overlay?.mode === "subscribe" && <SubscriptionDialog canEditMode={overlay.source.visibility === "private" || user.role === "admin"} source={overlay.source} groups={groups.data ?? []}
        close={close} focusOnClose={focusOnClose} saved={() => { close(); refresh(); notify("订阅设置已保存"); }} />}
      {overlay?.mode === "leave" && <Dialog open focusOnClose={focusOnClose} focusOnOpen={() => cancel.current}
        title="取消订阅？" description={"取消订阅「" + sourceLabel(overlay.source) + "」后，该来源的文章将从你的列表移除。"}
        onOpenChange={(open) => { if (!open && !removing) close(); }}>
        {removeError && <div className="overlay-body"><FormError message={removeError} /></div>}
        <div className="form-actions">
          <Button ref={cancel} variant="secondary" disabled={removing} onClick={close}>保留订阅</Button>
          <Button variant="danger" loading={removing} loadingLabel="正在取消…" onClick={() => void unsubscribe()}>取消订阅</Button>
        </div>
      </Dialog>}
    </div>
  );
}
