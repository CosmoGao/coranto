import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { User } from "../src/api/accounts";
import type { PackDetail, SourcePack } from "../src/api/sharing";
import type { Source } from "../src/api/sources";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { SourcesPage } from "../src/features/sources/SourcesPage";

const FIXED_TIME = "2026-12-14T14:18:00Z";

const adminUser: User = {
  id: "u-admin",
  email: "admin@example.test",
  username: "admin",
  display_name: "值班编辑",
  role: "admin",
  is_active: true,
  has_local_password: true,
  daily_token_quota: 200_000,
  used_today: 0,
  theme_preference: "system",
  preferred_lang: "zh-CN",
  tag_auto_create_mode: "match_only",
  created_at: FIXED_TIME,
  updated_at: FIXED_TIME,
  last_login_at: null,
};

const regularSource: Source = {
  id: "src-regular",
  source_type: "rss",
  visibility: "shared",
  title: "硅光研究周刊",
  feed_url: "https://example.test/feed.xml",
  site_url: "https://example.test",
  config_json: {},
  fetch_interval_minutes: 30,
  health_status: "healthy",
  credential_configured: false,
  credential_updated_at: null,
  consecutive_empty_runs: 0,
  drift_state: "none",
  last_parse_rate: 1,
  active_alert: null,
  auto_enrich_mode: "inherit",
  effective_auto_enrich: true,
  last_fetched_at: FIXED_TIME,
  last_success_at: FIXED_TIME,
  last_error_summary: null,
  article_count: 18,
  unread_count: 5,
  subscription: {
    id: "sub-regular",
    source_id: "src-regular",
    group_id: "grp-1",
    custom_title: null,
    auto_translate_full: false,
    is_muted: false,
  },
};

const driftScraperSource: Source = {
  ...regularSource,
  id: "src-drift",
  source_type: "ai_declarative",
  title: "行业公告抓取源",
  feed_url: null,
  health_status: "degraded",
  drift_state: "alerting",
  active_alert: {
    id: "alert-1",
    status: "open",
    signal_type: "parse_rate_drop",
    severity: "warning",
  },
  subscription: {
    id: "sub-drift",
    source_id: "src-drift",
    group_id: null,
    custom_title: null,
    auto_translate_full: false,
    is_muted: false,
  },
};

const singleImportSource: Source = {
  ...regularSource,
  id: "src-wechat",
  source_type: "wechat_bridge",
  visibility: "private",
  title: "微信公众号单篇导入",
  feed_url: null,
  config_json: { mode: "single_import" },
  subscription: {
    id: "sub-wechat",
    source_id: "src-wechat",
    group_id: null,
    custom_title: null,
    auto_translate_full: false,
    is_muted: false,
  },
};

const packSummary: SourcePack = {
  id: "pack-1",
  slug: "semiconductor-pack",
  name: "半导体情报包",
  description: "精选芯片与晶圆厂公开动态。",
  category: "半导体",
  is_official: true,
  created_by_user_id: adminUser.id,
  owner_display_name: adminUser.display_name,
  can_edit: true,
  source_count: 1,
  created_at: FIXED_TIME,
  updated_at: FIXED_TIME,
};

const packDetail: PackDetail = {
  ...packSummary,
  items: [
    {
      id: regularSource.id,
      title: regularSource.title,
      source_type: regularSource.source_type,
      site_url: regularSource.site_url,
      feed_url: regularSource.feed_url,
      health_status: regularSource.health_status,
      note: "每周一更新",
      already_subscribed: true,
    },
  ],
};

function stubSourcesFetch() {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
    const url = String(input);
    if (url.includes("/subscription-groups")) {
      return Promise.resolve(Response.json([{ id: "grp-1", name: "研究组", sort_order: 0 }]));
    }
    if (url.includes("/source-packs/pack-1")) {
      return Promise.resolve(Response.json(packDetail));
    }
    if (url.includes("/source-packs")) {
      return Promise.resolve(Response.json({ items: [packSummary], total: 1, page: 1, page_size: 20, has_next: false }));
    }
    if (url.includes("/extractor-specs")) {
      return Promise.resolve(Response.json([]));
    }
    if (url.includes("/sources?")) {
      return Promise.resolve(Response.json({
        items: [regularSource, driftScraperSource, singleImportSource],
        total: 3,
        page: 1,
        page_size: 20,
        has_next: false,
      }));
    }
    return Promise.resolve(Response.json({}));
  }));
}

function LocationEcho() {
  const loc = useLocation();
  return <output data-testid="location">{loc.pathname + loc.search}</output>;
}

function renderSources(initialEntry = "/sources") {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={query}>
      <FeedbackProvider>
        <MemoryRouter initialEntries={[initialEntry]}>
          <Routes>
            <Route
              path="/sources"
              element={(
                <>
                  <SourcesPage user={adminUser} />
                  <LocationEcho />
                </>
              )}
            />
            <Route path="/sources/:id/edit" element={<h1>编辑页</h1>} />
            <Route path="/sources/new" element={<h1>新增页</h1>} />
            <Route path="/sources/studio" element={<h1>工作室页</h1>} />
          </Routes>
        </MemoryRouter>
      </FeedbackProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SourcesPage 信息源管理收口", () => {
  it("呈现三级顶栏动作、公共 Tabs、table 骨架屏与分组危险轻量态", async () => {
    stubSourcesFetch();
    const user = userEvent.setup();
    const { container } = renderSources();

    expect(container.querySelector('.skeleton[data-variant="table"]')).not.toBeNull();
    expect(container.querySelector(".source-tabs")).toBeNull();
    expect(container.querySelector(".source-tab-panel")).toBeNull();
    expect(container.querySelector(".tabs-list")).not.toBeNull();

    await screen.findAllByText("硅光研究周刊");

    const panelBar = container.querySelector<HTMLElement>(".source-panel-bar")!;
    expect(panelBar.querySelectorAll('[data-variant="primary"]')).toHaveLength(1);
    expect(within(panelBar).getByRole("link", { name: "新增信息源" })).toHaveAttribute("data-variant", "primary");
    expect(within(panelBar).getByRole("link", { name: "AI 抓取器工作室" })).toHaveAttribute("data-variant", "secondary");
    const topMore = within(panelBar).getByRole("button", { name: "更多操作" });
    expect(topMore).toHaveAttribute("data-variant", "secondary");

    await user.click(topMore);
    expect(screen.getAllByRole("menuitem").map((el) => el.textContent)).toEqual([
      "订阅分组", "导入公众号文章", "OPML 导入", "OPML 导出",
    ]);
    await user.click(screen.getByRole("menuitem", { name: "订阅分组" }));
    const groupDialog = within(await screen.findByRole("dialog", { name: "订阅分组" }));
    expect(await groupDialog.findByRole("button", { name: "删除分组 研究组" })).toHaveAttribute("data-variant", "danger-ghost");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "订阅分组" })).toBeNull());
    expect(topMore).toHaveFocus();
  });

  it("表格与移动端卡片按源类型收口行操作、保持时间列不折行并正确回焦", async () => {
    stubSourcesFetch();
    const user = userEvent.setup();
    const { container } = renderSources();

    await screen.findAllByText("硅光研究周刊");
    const desktop = container.querySelector<HTMLElement>(".desktop-source-list")!;

    expect(within(desktop).getByRole("columnheader", { name: "最近采集" })).toHaveClass("source-last-fetched");
    expect(desktop.querySelectorAll("td.source-last-fetched")).toHaveLength(3);

    // 常规源：查看原文 + 立即抓取 + ⋯
    const regularRow = within(desktop).getByText("硅光研究周刊").closest("tr")!;
    expect(within(regularRow).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "查看原文 硅光研究周刊",
      "立即抓取 硅光研究周刊",
      "更多操作 硅光研究周刊",
    ]);
    const regularMore = within(regularRow).getByRole("button", { name: "更多操作 硅光研究周刊" });
    await user.click(regularMore);
    expect(screen.getByRole("menuitem", { name: "编辑 硅光研究周刊" })).toHaveAttribute("href", "/sources/src-regular/edit");
    expect(screen.getByRole("menuitem", { name: "取消订阅 硅光研究周刊" })).toHaveAttribute("data-tone", "danger");
    await user.click(screen.getByRole("menuitem", { name: "订阅设置 硅光研究周刊" }));
    expect(await screen.findByRole("dialog", { name: "订阅设置" })).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "订阅设置" })).toBeNull());
    expect(regularMore).toHaveFocus();

    // 漂移异常抓取源：优先直达 诊断与修复 + 查看原文 + ⋯（含立即抓取与版本历史）
    const driftRow = within(desktop).getByText("行业公告抓取源").closest("tr")!;
    expect(within(driftRow).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "诊断与修复 行业公告抓取源",
      "查看原文 行业公告抓取源",
      "更多操作 行业公告抓取源",
    ]);
    const driftMore = within(driftRow).getByRole("button", { name: "更多操作 行业公告抓取源" });
    await user.click(driftMore);
    expect(screen.getByRole("menuitem", { name: "立即抓取 行业公告抓取源" })).toBeVisible();
    expect(screen.getByRole("menuitem", { name: "取消订阅 行业公告抓取源" })).toHaveAttribute("data-tone", "danger");
    await user.click(screen.getByRole("menuitem", { name: "版本历史 行业公告抓取源" }));
    expect(await screen.findByRole("dialog", { name: "抓取规范版本历史" })).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "抓取规范版本历史" })).toBeNull());
    expect(driftMore).toHaveFocus();

    // 公众号单篇导入源：查看原文 + ⋯（仅订阅设置与取消订阅）
    const singleRow = within(desktop).getByText("微信公众号单篇导入").closest("tr")!;
    expect(within(singleRow).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "查看原文 微信公众号单篇导入",
      "更多操作 微信公众号单篇导入",
    ]);
    await user.click(within(singleRow).getByRole("button", { name: "更多操作 微信公众号单篇导入" }));
    expect(screen.getAllByRole("menuitem").map((el) => el.textContent)).toEqual(["订阅设置", "取消订阅"]);
    await user.keyboard("{Escape}");

    // 移动端卡片同步保持相同收口且无蓝色 variant="text"
    const mobile = container.querySelector<HTMLElement>(".mobile-source-list")!;
    expect(mobile.querySelector('[data-variant="text"]')).toBeNull();
    expect(within(mobile).getByRole("button", { name: "更多操作 行业公告抓取源" })).toBeVisible();
  });

  it("团队共享源包 Tab 同步 URL、加载使用 cards 骨架屏且删除源包采用 danger-ghost", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(() => new Promise(() => {})));
    const { container, unmount } = renderSources("/sources?tab=packs");
    expect(container.querySelector('.skeleton[data-variant="cards"]')).not.toBeNull();
    unmount();

    stubSourcesFetch();
    const user = userEvent.setup();
    renderSources("/sources");
    await user.click(screen.getByRole("tab", { name: "团队共享源包" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/sources?tab=packs");
    await user.click(await screen.findByRole("button", { name: "查看源包 半导体情报包" }));
    const packDrawer = within(await screen.findByRole("dialog", { name: "半导体情报包" }));
    expect(await packDrawer.findByRole("button", { name: "删除源包" })).toHaveAttribute("data-variant", "danger-ghost");
  });
});
