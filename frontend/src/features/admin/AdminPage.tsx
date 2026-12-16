import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, CircleCheck, CircleMinus,
  CircleAlert, Plus, Search, UsersRound,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent, type MouseEvent } from "react";
import { useSearchParams } from "react-router";
import { adminKey, roleLabels, sessionKey, type User, type UserPage } from "../../api/accounts";
import { quotaTimezoneKey, type QuotaTimezoneView } from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Input, Select } from "../../components/ui/Fields";
import { Badge, Card, EmptyState, Skeleton, Table } from "../../components/ui/Surfaces";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/Tabs";
import { PermissionPage } from "../WorkspacePages";
import { LLMProviders } from "./LLMProviders";
import { LLMUsage } from "./LLMUsage";
import { OAuthProviders } from "./OAuthProviders";
import { QuotaTimezoneCard } from "./QuotaTimezoneCard";
import { SearchProviders } from "./SearchProviders";
import { SharedQuotaCard } from "./SharedQuotaCard";
import { UserEditor } from "./UserEditor";
import { WechatBridges } from "./WechatBridges";

type Sort = "created_desc" | "name_asc" | "name_desc";
const emptyFilters = { q: "", role: "all", status: "all" };
const roles = [
  { value: "all", label: "全部角色" },
  { value: "admin", label: "管理员" },
  { value: "member", label: "成员" },
];
const statuses = [
  { value: "all", label: "全部状态" },
  { value: "true", label: "已启用" },
  { value: "false", label: "已停用" },
];
const pageSizes = [20, 50, 100].map((size) => ({ value: String(size), label: `${size} 条` }));
const number = new Intl.NumberFormat("zh-CN");
const lastSeen = new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short", hour12: false });

function Status({ active }: { active: boolean }) {
  return active
    ? <Badge tone="success"><CircleCheck aria-hidden="true" />已启用</Badge>
    : <Badge><CircleMinus aria-hidden="true" />已停用</Badge>;
}

function Usage({ user }: { user: User }) {
  return (
    <span className="number usage">
      {number.format(user.used_today)}
      <span className="muted"> / {user.daily_token_quota ? number.format(user.daily_token_quota) : "不限"}</span>
    </span>
  );
}

function AccountName({ user }: { user: User }) {
  return (
    <div className="user-name">
      <strong>{user.display_name}</strong>
      <span><span className="muted">@</span>{user.username}</span>
    </div>
  );
}

const TABS = [
  { value: "users", label: "用户与日配额" },
  { value: "search-providers", label: "Search Provider 配置" },
  { value: "llm-providers", label: "LLM Provider 配置" },
  { value: "llm-usage", label: "Token 用量审计" },
  { value: "wechat-bridges", label: "公众号桥接配置" },
  { value: "oauth-providers", label: "单点登录配置" },
] as const;

type AdminTab = (typeof TABS)[number]["value"];

export function AdminPage({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const [focusSharedQuota, setFocusSharedQuota] = useState(false);
  const [focusQuotaTimezone, setFocusQuotaTimezone] = useState(false);
  const requested = params.get("tab");
  const currentTab: AdminTab = TABS.some(({ value }) => value === requested)
    ? (requested as AdminTab)
    : "users";

  const openSharedQuota = useCallback(() => {
    setFocusQuotaTimezone(false);
    setFocusSharedQuota(true);
    setParams({}, { replace: false });
  }, [setParams]);

  const consumeSharedQuotaFocus = useCallback(() => {
    setFocusSharedQuota(false);
  }, []);

  const openQuotaTimezone = useCallback(() => {
    setFocusSharedQuota(false);
    setFocusQuotaTimezone(true);
    setParams({}, { replace: false });
  }, [setParams]);

  const consumeQuotaTimezoneFocus = useCallback(() => {
    setFocusQuotaTimezone(false);
  }, []);

  return (
    <div className="admin-shell">
      <header className="page-header">
        <div>
          <h1>系统管理</h1>
          <p>管理团队账号、搜索与模型服务、用量审计及外部接入。</p>
        </div>
      </header>
      <Tabs
        value={currentTab}
        activationMode="automatic"
        onValueChange={(value) => {
          setFocusSharedQuota(false);
          setFocusQuotaTimezone(false);
          setParams(value === "users" ? {} : { tab: value }, { replace: true });
        }}
      >
        <TabsList aria-label="系统管理">
          {TABS.map(({ value, label }) => (
            <TabsTrigger
              key={value}
              value={value}
              id={`admin-tab-${value}`}
              aria-controls={`admin-panel-${value}`}
            >
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="users" id="admin-panel-users" aria-labelledby="admin-tab-users">
          {currentTab === "users" && (
            <UsersPage
              user={user}
              focusSharedQuota={focusSharedQuota}
              onSharedQuotaFocusConsumed={consumeSharedQuotaFocus}
              focusQuotaTimezone={focusQuotaTimezone}
              onQuotaTimezoneFocusConsumed={consumeQuotaTimezoneFocus}
            />
          )}
        </TabsContent>
        <TabsContent value="search-providers" id="admin-panel-search-providers" aria-labelledby="admin-tab-search-providers">
          {currentTab === "search-providers" && <SearchProviders userId={user.id} />}
        </TabsContent>
        <TabsContent value="llm-providers" id="admin-panel-llm-providers" aria-labelledby="admin-tab-llm-providers">
          {currentTab === "llm-providers" && <LLMProviders userId={user.id} />}
        </TabsContent>
        <TabsContent value="llm-usage" id="admin-panel-llm-usage" aria-labelledby="admin-tab-llm-usage">
          {currentTab === "llm-usage" && (
            <LLMUsage
              userId={user.id}
              onAdjustSharedQuota={openSharedQuota}
              onAdjustQuotaTimezone={openQuotaTimezone}
            />
          )}
        </TabsContent>
        <TabsContent value="wechat-bridges" id="admin-panel-wechat-bridges" aria-labelledby="admin-tab-wechat-bridges">
          {currentTab === "wechat-bridges" && <WechatBridges userId={user.id} />}
        </TabsContent>
        <TabsContent value="oauth-providers" id="admin-panel-oauth-providers" aria-labelledby="admin-tab-oauth-providers">
          {currentTab === "oauth-providers" && <OAuthProviders userId={user.id} />}
        </TabsContent>
      </Tabs>
    </div>
  );
}

function UsersPage({
  user,
  focusSharedQuota,
  onSharedQuotaFocusConsumed,
  focusQuotaTimezone,
  onQuotaTimezoneFocusConsumed,
}: {
  user: User;
  focusSharedQuota: boolean;
  onSharedQuotaFocusConsumed: () => void;
  focusQuotaTimezone: boolean;
  onQuotaTimezoneFocusConsumed: () => void;
}) {
  const queryClient = useQueryClient();
  const notify = useToast();
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [sort, setSort] = useState<Sort>("created_desc");
  const [editor, setEditor] = useState<{ user?: User } | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);

  const quotaTimezone = useQuery({
    queryKey: [...quotaTimezoneKey, user.id],
    queryFn: ({ signal }) => api<QuotaTimezoneView>("/admin/quota-timezone", { signal }),
    retry: false,
  });

  const list = useQuery({
    queryKey: [...adminKey, user.id, filters, page, size, sort],
    queryFn: ({ signal }) => {
      const search = new URLSearchParams({ page: String(page), page_size: String(size), sort });
      if (filters.q) search.set("q", filters.q);
      if (filters.role !== "all") search.set("role", filters.role);
      if (filters.status !== "all") search.set("is_active", filters.status);
      return api<UserPage>(`/admin/users?${search}`, { signal });
    },
    placeholderData: keepPreviousData,
    retry: false,
  });

  function apply(event: FormEvent) {
    event.preventDefault();
    setPage(1);
    setFilters({ ...draft, q: draft.q.trim() });
  }

  function reset() {
    setDraft(emptyFilters);
    setFilters(emptyFilters);
    setPage(1);
  }

  function open(event: MouseEvent<HTMLButtonElement>, account?: User) {
    opener.current = event.currentTarget;
    setEditor({ user: account });
  }

  function saved(account: User) {
    notify(editor?.user ? "用户设置已保存" : "用户已创建");
    setEditor(null);
    void queryClient.invalidateQueries({ queryKey: adminKey });
    if (account.id === user.id) void queryClient.invalidateQueries({ queryKey: sessionKey });
  }

  const denied = list.error instanceof ApiError ? list.error.status : null;
  useEffect(() => {
    if (denied === 401) queryClient.setQueryData(sessionKey, null);
  }, [denied, queryClient]);

  const filtered = !!filters.q || filters.role !== "all" || filters.status !== "all";
  const sortIcon = sort === "name_asc" ? <ArrowUp aria-hidden="true" />
    : sort === "name_desc" ? <ArrowDown aria-hidden="true" /> : <ArrowUpDown aria-hidden="true" />;
  if (denied === 401 || denied === 403) return <PermissionPage sessionExpired={denied === 401} />;

  return (
    <section className="admin-page" aria-labelledby="users-title">
      <header className="page-header">
        <div>
          <h2 id="users-title">用户与日配额</h2>
          <p>管理账号、角色和每日 Token 配额。</p>
        </div>
        <Button ref={addButton} onClick={(event) => open(event)}><Plus aria-hidden="true" />新建用户</Button>
      </header>
      <SharedQuotaCard
        userId={user.id}
        focusOnMount={focusSharedQuota}
        onFocusConsumed={onSharedQuotaFocusConsumed}
      />
      <QuotaTimezoneCard
        userId={user.id}
        focusOnMount={focusQuotaTimezone}
        onFocusConsumed={onQuotaTimezoneFocusConsumed}
      />
      <Card className="account-list">
        <form className="user-filters" role="search" aria-label="筛选用户" onSubmit={apply}>
          <div className="search-control">
            <Search aria-hidden="true" />
            <Input
              aria-label="搜索用户"
              placeholder="搜索名称、用户名或邮箱"
              value={draft.q}
              maxLength={255}
              onChange={(event) => setDraft({ ...draft, q: event.target.value })}
            />
          </div>
          <Select aria-label="按角色筛选" value={draft.role} options={roles}
            onValueChange={(role) => setDraft({ ...draft, role })} />
          <Select aria-label="按状态筛选" value={draft.status} options={statuses}
            onValueChange={(status) => setDraft({ ...draft, status })} />
          <div className="filter-actions">
            <Button type="submit" variant="secondary">应用</Button>
            <Button variant="ghost" onClick={reset}>重置</Button>
          </div>
        </form>
        {list.isPending && <Skeleton label="正在加载用户…" variant="table" />}
        {list.isError && !list.data && (
          <EmptyState heading="h3" icon={CircleAlert} title="无法加载用户" description={errorMessage(list.error)}
            action={<Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>} />
        )}
        {list.data && (
          <>
            {list.isError && (
              <div className="list-error" role="status">
                <span>刷新失败，当前显示上一次结果。</span>
                <Button variant="secondary" onClick={() => void list.refetch()}>重试</Button>
              </div>
            )}
            {list.data.items.length === 0 ? (
              <EmptyState heading="h3" icon={UsersRound} title={filtered ? "没有匹配的用户" : "本页暂无用户"}
                description={filtered ? "可调整名称、角色或状态后再搜索。" : "可返回上一页查看用户。"}
                action={filtered
                  ? <Button variant="secondary" onClick={reset}>清除筛选</Button>
                  : page > 1
                    ? <Button variant="secondary" onClick={() => setPage(page - 1)}>返回上一页</Button>
                    : undefined}
              />
            ) : (
              <>
                <div className="desktop-user-list">
                  <Table label="用户列表" caption="用户账号与日配额">
                    <thead>
                      <tr>
                        <th scope="col" aria-sort={sort === "name_asc" ? "ascending" : sort === "name_desc" ? "descending" : "none"}>
                          <Button variant="ghost" size="compact" className="sort-name"
                            onClick={() => { setSort(sort === "name_asc" ? "name_desc" : "name_asc"); setPage(1); }}>
                            用户{sortIcon}
                          </Button>
                        </th>
                        <th scope="col">邮箱</th>
                        <th scope="col">角色</th>
                        <th scope="col">状态</th>
                        <th scope="col" className="align-end">今日用量 / 日配额</th>
                        <th scope="col">最近登录</th>
                        <th scope="col" className="align-end">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {list.data.items.map((account) => (
                        <tr key={account.id}>
                          <td><AccountName user={account} /></td>
                          <td className="user-email">{account.email}</td>
                          <td className="user-role">{roleLabels[account.role]}</td>
                          <td><Status active={account.is_active} /></td>
                          <td className="align-end"><Usage user={account} /></td>
                          <td className="login-date number">{account.last_login_at ? lastSeen.format(new Date(account.last_login_at)) : "未登录"}</td>
                          <td className="align-end">
                            <Button variant="ghost" size="compact" aria-label={`编辑 ${account.display_name}`}
                              onClick={(event) => open(event, account)}>编辑</Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
                <ul className="mobile-user-list" aria-label="用户列表">
                  {list.data.items.map((account) => (
                    <li key={account.id}>
                      <div className="mobile-user-heading">
                        <div><AccountName user={account} /><p className="user-email">{account.email}</p></div>
                        <Button variant="ghost" aria-label={`编辑 ${account.display_name}`}
                          onClick={(event) => open(event, account)}>编辑</Button>
                      </div>
                      <dl className="mobile-user-data">
                        <div><dt>角色</dt><dd>{roleLabels[account.role]}</dd></div>
                        <div><dt>状态</dt><dd><Status active={account.is_active} /></dd></div>
                        <div className="mobile-user-quota"><dt>今日用量 / 日配额</dt><dd><Usage user={account} /></dd></div>
                      </dl>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <div className="user-footer">
              <p className="number" role="status">
                共 {number.format(list.data.total)} 位用户{list.isFetching && " · 正在更新…"}
              </p>
              <nav className="pagination" aria-label="用户列表分页">
                <div className="page-size">
                  <Select aria-label="每页条数" value={String(size)} options={pageSizes}
                    onValueChange={(value) => { setSize(Number(value)); setPage(1); }} />
                </div>
                <div className="page-buttons">
                  <Button variant="secondary" iconOnly aria-label="上一页"
                    disabled={page === 1 || list.isPlaceholderData} onClick={() => setPage(page - 1)}>
                    <ChevronLeft aria-hidden="true" />
                  </Button>
                  <span className="number">第 {list.data.page} 页</span>
                  <Button variant="secondary" iconOnly aria-label="下一页"
                    disabled={!list.data.has_next || list.isPlaceholderData} onClick={() => setPage(page + 1)}>
                    <ChevronRight aria-hidden="true" />
                  </Button>
                </div>
              </nav>
            </div>
          </>
        )}
      </Card>
      {editor && (
        <UserEditor
          user={editor.user}
          quotaTimezone={quotaTimezone.data?.timezone}
          close={() => setEditor(null)}
          saved={saved}
          focusOnClose={() => opener.current?.isConnected ? opener.current : addButton.current}
        />
      )}
    </section>
  );
}
