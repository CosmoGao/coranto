import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, CircleCheck, CircleMinus,
  CircleAlert, Plus, Search, UsersRound,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type MouseEvent } from "react";
import { useSearchParams } from "react-router";
import { adminKey, roleLabels, sessionKey, type User, type UserPage } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Input, Select } from "../../components/ui/Fields";
import { Badge, Card, EmptyState, Skeleton, Table } from "../../components/ui/Surfaces";
import { PermissionPage } from "../WorkspacePages";
import { LLMProviders } from "./LLMProviders";
import { LLMUsage } from "./LLMUsage";
import { OAuthProviders } from "./OAuthProviders";
import { SearchProviders } from "./SearchProviders";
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

export function AdminPage({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const selected = Math.max(0, TABS.findIndex(({ value }) => value === params.get("tab")));
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  function select(index: number) {
    setParams(index ? { tab: TABS[index].value } : {}, { replace: true });
  }
  function keyOnTab(event: KeyboardEvent, index: number) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? 0 : event.key === "End" ? TABS.length - 1
      : (index + (event.key === "ArrowLeft" ? -1 : 1) + TABS.length) % TABS.length;
    tabs.current[next]?.focus();
    select(next);
  }
  return (
    <div className="admin-sections">
      <div className="admin-tabs" role="tablist" aria-label="系统管理">
        {TABS.map(({ value, label }, index) => (
          <Button key={value} ref={(element) => { tabs.current[index] = element; }} variant="ghost"
            role="tab" id={"admin-tab-" + value} aria-controls={"admin-panel-" + value}
            aria-selected={selected === index} tabIndex={selected === index ? 0 : -1}
            onClick={() => select(index)} onKeyDown={(event) => keyOnTab(event, index)}>{label}</Button>
        ))}
      </div>
      <div role="tabpanel" id="admin-panel-users" aria-labelledby="admin-tab-users" hidden={selected !== 0}>
        {selected === 0 && <UsersPage user={user} />}
      </div>
      <div role="tabpanel" id="admin-panel-search-providers" aria-labelledby="admin-tab-search-providers" hidden={selected !== 1}>
        {selected === 1 && <SearchProviders userId={user.id} />}
      </div>
      <div role="tabpanel" id="admin-panel-llm-providers" aria-labelledby="admin-tab-llm-providers" hidden={selected !== 2}>
        {selected === 2 && <LLMProviders userId={user.id} />}
      </div>
      <div role="tabpanel" id="admin-panel-llm-usage" aria-labelledby="admin-tab-llm-usage" hidden={selected !== 3}>
        {selected === 3 && <LLMUsage userId={user.id} />}
      </div>
      <div role="tabpanel" id="admin-panel-wechat-bridges" aria-labelledby="admin-tab-wechat-bridges" hidden={selected !== 4}>
        {selected === 4 && <WechatBridges userId={user.id} />}
      </div>
      <div role="tabpanel" id="admin-panel-oauth-providers" aria-labelledby="admin-tab-oauth-providers" hidden={selected !== 5}>
        {selected === 5 && <OAuthProviders userId={user.id} />}
      </div>
    </div>
  );
}

function UsersPage({ user }: { user: User }) {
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
          <h1 id="users-title">用户与日配额</h1>
          <p>管理账号、角色和每日 Token 配额。</p>
        </div>
        <Button ref={addButton} onClick={(event) => open(event)}><Plus aria-hidden="true" />新建用户</Button>
      </header>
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
        {list.isPending && <Skeleton label="正在加载用户…" />}
        {list.isError && !list.data && (
          <EmptyState icon={CircleAlert} title="无法加载用户" description={errorMessage(list.error)}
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
              <EmptyState icon={UsersRound} title={filtered ? "没有匹配的用户" : "本页暂无用户"}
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
                          <td className="login-date">{account.last_login_at ? lastSeen.format(new Date(account.last_login_at)) : "未登录"}</td>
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
      {editor && <UserEditor user={editor.user} close={() => setEditor(null)} saved={saved}
        focusOnClose={() => opener.current?.isConnected ? opener.current : addButton.current} />}
    </section>
  );
}
