import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { AdminPage } from "../src/features/admin/AdminPage";
import { TagsPage } from "../src/features/tags/TagsPage";
import { FIXTURE_USER, TIME } from "./fixtures/drift";

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function assertNoHeadingLevelSkips(container: HTMLElement) {
  const headings = Array.from(container.querySelectorAll("h1, h2, h3, h4, h5, h6"))
    .map((el) => Number(el.tagName.slice(1)));
  expect(headings.filter((level) => level === 1)).toHaveLength(1);
  for (let index = 1; index < headings.length; index++) {
    expect(headings[index]).toBeLessThanOrEqual(headings[index - 1] + 1);
  }
}

function mockAdminFetch(options: { empty?: boolean } = {}) {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
    const url = String(input);
    if (url.includes("/admin/quota-timezone")) {
      return Promise.resolve(Response.json({
        timezone: "Asia/Shanghai",
        usage_date: "2026-12-16",
        utc_offset: "+08:00",
        source: "environment",
        env_default_timezone: "Asia/Shanghai",
        updated_at: null,
        updated_by: null,
      }));
    }
    if (url.includes("/admin/shared-quota")) {
      return Promise.resolve(Response.json({
        mode: "limited",
        daily_token_quota: 2_000_000,
        used_today: 12_450,
        usage_date: "2026-12-16",
        timezone: "Asia/Shanghai",
        usage_date_utc: "2026-12-15",
        source: "environment",
        env_default_mode: "limited",
        env_default_quota: 2_000_000,
        updated_at: null,
        updated_by: null,
      }));
    }
    if (url.includes("/admin/users")) {
      return Promise.resolve(Response.json({
        items: options.empty ? [] : [FIXTURE_USER],
        total: options.empty ? 0 : 1,
        page: 1,
        page_size: 20,
        has_next: false,
      }));
    }
    if (url.includes("/admin/search-providers")) {
      return Promise.resolve(Response.json(options.empty ? [] : [{
        id: "sp-1",
        provider_type: "searxng",
        name: "内部搜索",
        base_url: "https://search.example.test",
        is_enabled: true,
        is_default: true,
        credential_configured: true,
        credential_updated_at: TIME,
        config_json: {},
      }]));
    }
    if (url.includes("/admin/system-settings")) {
      return Promise.resolve(Response.json({ auto_enrich_enabled: true }));
    }
    if (url.includes("/admin/cli-runner/capabilities")) {
      return Promise.resolve(Response.json({
        enabled: true,
        healthy: true,
        max_concurrency: 2,
        engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
      }));
    }
    if (url.includes("/admin/cli-runner/updates")) {
      return Promise.resolve(Response.json({
        healthy: true,
        engines: [{
          engine: "codex",
          current_version: "1.2.3",
          target_version: "1.2.3",
          update_available: false,
          check_error: null,
          upgrade: { status: "idle" },
        }],
      }));
    }
    if (url.includes("/cli-auth/status")) {
      return Promise.resolve(Response.json({ installed: true, authenticated: true, version: "1.2.3" }));
    }
    if (url.includes("/admin/llm-providers")) {
      return Promise.resolve(Response.json(options.empty ? [] : [{
        id: "llm-1",
        name: "本地订阅",
        provider_type: "cli_native",
        cli_engine: "codex",
        base_url: "",
        light_model: "fast",
        reasoning_model: "deep",
        light_thinking_mode: "default",
        light_reasoning_effort: null,
        reasoning_thinking_mode: "default",
        reasoning_reasoning_effort: null,
        max_context_tokens: 128000,
        is_enabled: true,
        is_default: true,
        credential_configured: true,
        credential_updated_at: TIME,
      }]));
    }
    if (url.includes("/admin/embedding-providers")) {
      return Promise.resolve(Response.json(options.empty ? [] : [{
        id: "emb-1",
        name: "向量服务",
        base_url: "https://embed.example.test/v1",
        embedding_model: "text-embedding-3-small",
        credential_configured: true,
        credential_updated_at: TIME,
        is_enabled: true,
        is_default: true,
        updated_at: TIME,
      }]));
    }
    if (url.includes("/admin/llm-usage")) {
      return Promise.resolve(Response.json({
        summary: { total_tokens: 120, prompt_tokens: 80, completion_tokens: 40, calls: 2, errors: 0, quota_blocked: 0 },
        groups: [],
        items: [],
        timezone: "Asia/Shanghai",
        usage_date: "2026-12-16",
        total: 0,
        page: 1,
        page_size: 20,
        has_next: false,
      }));
    }
    if (url.includes("/admin/wechat-bridges")) {
      return Promise.resolve(Response.json(options.empty ? [] : [{
        id: "wb-1",
        provider_type: "wewe_rss",
        name: "主桥接",
        base_url: "https://bridge.example.test",
        auth_mode: "none",
        auth_header_name: null,
        credential_configured: false,
        credential_updated_at: null,
        is_enabled: true,
        is_default: true,
        config_json: { feed_format: "atom", query_param_name: null },
      }]));
    }
    if (url.includes("/admin/oauth-providers")) {
      return Promise.resolve(Response.json(options.empty ? [] : [{
        id: "oa-1",
        slug: "oidc-main",
        provider_type: "oidc",
        display_name: "团队 OIDC",
        source: "database",
        client_id: "client-1",
        is_enabled: true,
        issuer_url: "https://idp.example.test",
        authorize_url: null,
        token_url: null,
        userinfo_url: null,
        jwks_uri: null,
        redirect_uri: "https://coranto.example.test/callback",
        credential_configured: true,
        credential_updated_at: TIME,
        scopes: "openid email profile",
        auto_register: false,
        default_role: "member",
        allowed_email_domains: [],
        auto_link_by_verified_email: false,
      }]));
    }
    return Promise.resolve(Response.json([]));
  }));
}

function mountAdmin(initialPath = "/admin") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/admin", element: <AdminPage user={FIXTURE_USER} /> }], {
    initialEntries: [initialPath],
  });
  const rendered = render(
    <QueryClientProvider client={client}>
      <FeedbackProvider>
        <RouterProvider router={router} />
      </FeedbackProvider>
    </QueryClientProvider>,
  );
  return { ...rendered, router };
}

describe("系统管理台与标签管理二期收口", () => {
  it("系统管理页采用公共 Tabs、唯一 H1 位于 Tab 上方、支持方向键自动切换且 6 子面板标题层级无跳级", async () => {
    mockAdminFetch();
    const user = userEvent.setup();
    const { container, router } = mountAdmin("/admin");

    // 唯一 H1 在 Tab 列表之前
    const pageH1 = screen.getByRole("heading", { level: 1, name: "系统管理" });
    const tablist = screen.getByRole("tablist", { name: "系统管理" });
    expect(tablist).toHaveClass("tabs-list");
    expect(container.querySelector(".admin-tabs")).toBeNull();
    expect(container.querySelector(".admin-sections")).toBeNull();
    expect(pageH1.compareDocumentPosition(tablist) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // Tab 1: 用户与日配额
    expect(await screen.findByRole("heading", { level: 2, name: "用户与日配额" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "共享加工日配额" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "配额与审计时区" })).toBeVisible();
    assertNoHeadingLevelSkips(container);

    // 方向键 automatic 激活：ArrowRight 直接切换至 Search Provider 并同步 URL
    await user.click(screen.getByRole("tab", { name: "用户与日配额" }));
    await user.keyboard("{ArrowRight}");
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Search Provider 配置" })).toHaveFocus();
      expect(screen.getByRole("tab", { name: "Search Provider 配置" })).toHaveAttribute("aria-selected", "true");
    });
    expect(router.state.location.search).toBe("?tab=search-providers");
    expect(await screen.findByRole("heading", { level: 2, name: "Search Provider 配置" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "内部搜索" })).toBeVisible();
    expect(screen.getByRole("button", { name: "删除 内部搜索" })).toHaveAttribute("data-variant", "danger-ghost");
    assertNoHeadingLevelSkips(container);

    // Tab 3: LLM Provider 配置（检查 H2/H3 层级与 3 处 danger-ghost）
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(router.state.location.search).toBe("?tab=llm-providers"));
    expect(await screen.findByRole("heading", { level: 2, name: "LLM Provider 配置" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 3, name: "AI 摘要策略" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "原生 CLI 运行环境" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 3, name: "对话与推理模型服务" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 3, name: "向量模型服务（可选）" })).toBeVisible();
    expect(await screen.findByRole("button", { name: "删除 本地订阅" })).toHaveAttribute("data-variant", "danger-ghost");
    expect(await screen.findByRole("button", { name: "注销凭据" })).toHaveAttribute("data-variant", "danger-ghost");
    expect(await screen.findByRole("button", { name: "删除向量服务 向量服务" })).toHaveAttribute("data-variant", "danger-ghost");
    assertNoHeadingLevelSkips(container);

    // Tab 4: Token 用量审计
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(router.state.location.search).toBe("?tab=llm-usage"));
    expect(await screen.findByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "暂无匹配的用量记录" })).toBeVisible();
    assertNoHeadingLevelSkips(container);

    // Tab 5: 公众号桥接配置
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(router.state.location.search).toBe("?tab=wechat-bridges"));
    expect(await screen.findByRole("heading", { level: 2, name: "公众号桥接配置" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "主桥接" })).toBeVisible();
    expect(screen.getByRole("button", { name: "删除 主桥接" })).toHaveAttribute("data-variant", "danger-ghost");
    assertNoHeadingLevelSkips(container);

    // Tab 6: 单点登录配置（也验证 End/Home 循环与直接切换）
    await user.keyboard("{End}");
    await waitFor(() => expect(router.state.location.search).toBe("?tab=oauth-providers"));
    expect(await screen.findByRole("heading", { level: 2, name: "单点登录配置" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 3, name: "团队 OIDC" })).toBeVisible();
    expect(screen.getByRole("button", { name: "删除 团队 OIDC" })).toHaveAttribute("data-variant", "danger-ghost");
    assertNoHeadingLevelSkips(container);

    // Home 回到首个 Tab
    await user.keyboard("{Home}");
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(screen.getByRole("tab", { name: "用户与日配额" })).toHaveAttribute("aria-selected", "true");
  });

  it("LLM 与向量服务空态使用 H4 保持标题层级严格连续无跳级", async () => {
    mockAdminFetch({ empty: true });
    const { container } = mountAdmin("/admin?tab=llm-providers");

    expect(await screen.findByRole("heading", { level: 4, name: "暂无对话模型服务" })).toBeVisible();
    expect(await screen.findByRole("heading", { level: 4, name: "尚未配置向量服务" })).toBeVisible();
    assertNoHeadingLevelSkips(container);
  });

  it("标签管理页补齐副标、数量对齐且删除按钮使用 danger-ghost 语义", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(() => Promise.resolve(Response.json([
      { id: "t1", name: "半导体", parent_id: null, article_count: 12 },
      { id: "t2", name: "硅光互连", parent_id: "t1", article_count: 4 },
    ]))));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <TagsPage user={FIXTURE_USER} />
        </FeedbackProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByRole("heading", { level: 1, name: "标签管理" })).toBeVisible();
    expect(screen.getByText(/个人标签树/)).toBeVisible();
    const deleteParent = await screen.findByRole("button", { name: "删除 半导体" });
    const deleteChild = screen.getByRole("button", { name: "删除 硅光互连" });
    expect(deleteParent).toHaveAttribute("data-variant", "danger-ghost");
    expect(deleteChild).toHaveAttribute("data-variant", "danger-ghost");
    expect(screen.getByText("12 篇")).toHaveClass("number");
    assertNoHeadingLevelSkips(container);
  });
});
