import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { User } from "../src/api/accounts";
import type { ArticleDetail } from "../src/api/reader";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { ReaderArticleDetail } from "../src/features/reader/ArticleDetails";
import { ReaderPage } from "../src/features/reader/ReaderPage";
import { BasketProvider } from "../src/features/reports/Basket";

const NOW = "2026-12-15T06:00:00Z";
const ARTICLE_1 = "019abc10-0000-7000-8000-000000000001";
const ARTICLE_2 = "019abc10-0000-7000-8000-000000000002";
const ARTICLE_3 = "019abc10-0000-7000-8000-000000000003";
const SOURCE_1 = "019abc10-0000-7000-8000-000000000011";
const GROUP_1 = "019abc10-0000-7000-8000-000000000021";
const TAG_1 = "019abc10-0000-7000-8000-000000000031";

const USER: User = {
  id: "019abc10-0000-7000-8000-000000000099",
  email: "reader@example.test",
  username: "reader-unit",
  display_name: "阅读器单测用户",
  role: "admin",
  is_active: true,
  has_local_password: true,
  daily_token_quota: 50000,
  used_today: 1200,
  preferred_lang: "zh-CN",
  theme_preference: "light",
  tag_auto_create_mode: "match_only",
  created_at: NOW,
  updated_at: NOW,
  last_login_at: NOW,
};

function makeArticles(): Record<string, ArticleDetail> {
  return {
    [ARTICLE_1]: {
      id: ARTICLE_1,
      source_id: SOURCE_1,
      source_title: "前沿半导体与 AI 观察",
      title: "Next-Gen Photonic Interconnects Reach Lab Milestone",
      title_translated: "下一代光互连芯片达成实验室里程碑",
      one_liner: "新型硅光互连将机架内通信能耗降低四成。",
      importance_score: 5,
      published_at: NOW,
      fetched_at: NOW,
      tags: [{ id: TAG_1, name: "硬件", origin: "manual" }],
      state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      cluster: { id: "019abc10-0000-7000-8000-000000000041", source_count: 3, article_count: 3, collapsed_duplicates: 0 },
      enrichment_summary: { status: "completed", billed_scope: "system_shared", failure_version: null, can_retry: false },
      can_generate_enrichment: false,
      author: "林清",
      language: "en",
      original_url: "https://example.test/photonics",
      content_markdown: "## 核心突破\n\n第一段正文记录了最新的硅光封装测量结果。",
      enrichment: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
        title_translated: "下一代光互连芯片达成实验室里程碑",
        one_liner: "新型硅光互连将机架内通信能耗降低四成。",
        importance_score: 5,
        target_lang: "zh-CN",
        key_points: ["封装带宽密度提升至 4 Tbps/mm。", "预计 2027 年进入试产验证。"],
        suggested_tags: ["硅光", "硬件"],
        error_message: null,
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "completed",
        target_lang: "zh-CN",
        segments_json: [
          { index: 0, original_md: "Photonic links cut power draw.", translated_md: "光互连显著降低功耗。" },
        ],
        translated_markdown: "光互连显著降低功耗。",
        completed_parts: 1,
        error_code: null,
        error_message: null,
      },
    },
    [ARTICLE_2]: {
      id: ARTICLE_2,
      source_id: SOURCE_1,
      source_title: "前沿半导体与 AI 观察",
      title: "Regional Grid Telemetry Review",
      title_translated: "区域电网遥测复核报告",
      one_liner: "高峰负荷期间各节点保持稳定。",
      importance_score: 4,
      published_at: NOW,
      fetched_at: NOW,
      tags: [],
      state: { is_read: true, is_starred: true, read_at: NOW, starred_at: NOW, note: null },
      enrichment_summary: {
        status: "failed",
        billed_scope: "user",
        retry_billed_scope: "system_shared",
        failure_version: "ver-2",
        can_retry: true,
      },
      can_generate_enrichment: false,
      author: null,
      language: "en",
      original_url: "https://example.test/grid",
      content_markdown: "正文内容。",
      enrichment: {
        status: "failed",
        billed_scope: "user",
        retry_billed_scope: "system_shared",
        failure_version: "ver-2",
        can_retry: true,
        title_translated: null,
        one_liner: null,
        importance_score: 4,
        target_lang: "zh-CN",
        key_points: [],
        suggested_tags: [],
        error_message: "上游模型响应超时。",
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "not_requested",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
    [ARTICLE_3]: {
      id: ARTICLE_3,
      source_id: SOURCE_1,
      source_title: "前沿半导体与 AI 观察",
      title: "按需摘要样本文章",
      title_translated: null,
      one_liner: null,
      importance_score: null,
      published_at: NOW,
      fetched_at: NOW,
      tags: [],
      state: { is_read: true, is_starred: false, read_at: NOW, starred_at: null, note: null },
      can_generate_enrichment: true,
      author: null,
      language: "zh-CN",
      original_url: "https://example.test/on-demand",
      content_markdown: "待生成摘要的正文。",
      enrichment: null,
      translation: {
        status: "already_target_language",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
  };
}

function mockMatchMedia(desktop: boolean) {
  vi.stubGlobal("matchMedia", vi.fn((query: string) => ({
    matches: query === "(min-width: 1200px)" ? desktop : false,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })));
}

function setupFetch(articles: Record<string, ArticleDetail>, queries: string[]) {
  const list = Object.values(articles);
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = new URL(String(input), "http://localhost");
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = init?.method ?? "GET";
    if (path === "/basket") return Promise.resolve(Response.json({ items: [], limit: 200 }));
    if (path === "/subscription-groups") return Promise.resolve(Response.json([{ id: GROUP_1, name: "科技情报", sort_order: 0 }]));
    if (path === "/sources") {
      return Promise.resolve(Response.json({
        items: [{
          id: SOURCE_1,
          title: "前沿半导体与 AI 观察",
          unread_count: 11,
          subscription: { id: "sub-1", group_id: GROUP_1, custom_title: null, auto_translate_full: false, auto_enrich_mode: "inherit" },
        }],
        total: 1,
        page: 1,
        page_size: 100,
        has_next: false,
      }));
    }
    if (path === "/tags") {
      return Promise.resolve(Response.json([
        { id: TAG_1, parent_id: null, name: "硬件", slug: "hardware", color_token: null, sort_order: 0, article_count: 14 },
      ]));
    }
    if (path === "/articles") {
      queries.push(url.search);
      return Promise.resolve(Response.json({ items: list, total: list.length, page: 1, page_size: 20, has_next: false }));
    }
    if (path.startsWith("/articles/") && path.endsWith("/related")) {
      const id = path.split("/")[2];
      const relatedItems = id === ARTICLE_1 ? [articles[ARTICLE_2]] : id === ARTICLE_2 ? [articles[ARTICLE_1]] : [];
      return Promise.resolve(Response.json({ items: relatedItems, embedding_available: true, cluster: null }));
    }
    if (path.startsWith("/articles/") && path.endsWith("/tags") && method === "PUT") {
      const id = path.split("/")[2];
      const adopted = [...articles[id].tags, { id: "tag-new", name: "硅光", origin: "ai" as const }];
      articles[id] = { ...articles[id], tags: adopted };
      return Promise.resolve(Response.json(adopted));
    }
    if (path.startsWith("/articles/")) {
      const id = path.split("/")[2];
      if (articles[id]) return Promise.resolve(Response.json(articles[id]));
    }
    return Promise.resolve(Response.json([]));
  }));
}

function renderReader(initialUrl = `/reader?article=${ARTICLE_1}`) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={[initialUrl]}>
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <BasketProvider userId={USER.id}>
            <ReaderPage user={USER} />
          </BasketProvider>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  Element.prototype.scrollTo = vi.fn();
  HTMLElement.prototype.scrollTo = vi.fn();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ReaderPage Editorial Gazette 重塑", () => {
  it("桌面端移除常驻第二侧栏，提供范围切换、Popover 筛选与双语沉浸切换", async () => {
    mockMatchMedia(true);
    const queries: string[] = [];
    const articles = makeArticles();
    setupFetch(articles, queries);
    const user = userEvent.setup();

    const { container } = renderReader(`/reader?article=${ARTICLE_1}`);

    // 无常驻 .reader-sidebar
    expect(container.querySelector(".reader-sidebar")).toBeNull();
    // 桌面渲染快捷键块
    expect(container.querySelector(".reader-shortcuts")).not.toBeNull();

    // 列表高重要度徽标（5/5 朱砂 emphasis，4/5 琥珀 warning）与未读圆点语义
    const listRegion = await screen.findByRole("region", { name: "文章列表" });
    await within(listRegion).findByText("重要度 5/5");
    expect(within(listRegion).getByText("重要度 5/5")).toHaveAttribute("data-tone", "emphasis");
    expect(within(listRegion).getByText("重要度 4/5")).toHaveAttribute("data-tone", "warning");
    expect(listRegion.querySelector(".reader-unread-dot")).not.toBeNull();

    // 范围切换栏：全部 / 未读 / 收藏
    const scopeGroup = within(listRegion).getByRole("group", { name: "文章范围" });
    const allBtn = within(scopeGroup).getByRole("button", { name: "全部" });
    const unreadBtn = within(scopeGroup).getByRole("button", { name: "未读" });
    const starredBtn = within(scopeGroup).getByRole("button", { name: "收藏" });
    expect(allBtn).toHaveAttribute("aria-pressed", "true");

    await user.click(unreadBtn);
    await waitFor(() => expect(unreadBtn).toHaveAttribute("aria-pressed", "true"));
    expect(allBtn).toHaveAttribute("aria-pressed", "false");
    expect(queries.at(-1)).toContain("is_read=false");

    await user.click(starredBtn);
    await waitFor(() => expect(starredBtn).toHaveAttribute("aria-pressed", "true"));
    expect(unreadBtn).toHaveAttribute("aria-pressed", "false");
    expect(queries.at(-1)).toContain("is_starred=true");

    // 桌面 Popover 筛选整合：仅看摘要失败、合并近似重复、来源未读计数与激活徽标
    const filterBtn = within(listRegion).getByRole("button", { name: "来源与标签" });
    await user.click(filterBtn);
    const popover = await screen.findByRole("dialog", { name: "来源与标签" });
    expect(within(popover).getByText("11")).toHaveClass("reader-count");
    expect(within(popover).getByRole("checkbox", { name: "仅看摘要失败" })).toBeVisible();
    expect(within(popover).getByRole("checkbox", { name: "合并近似重复" })).toBeVisible();
    await user.click(within(popover).getByRole("checkbox", { name: "仅看摘要失败" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "来源与标签" })).toBeNull());
    expect(within(listRegion).getByRole("button", { name: /来源与标签/ })).toHaveAttribute("data-active", "true");
    expect(queries.at(-1)).toContain("enrichment_status=failed");

    // 详情区：AI 情报提要无首行「计费归属：共享预算」，保留轻量底角脚注与建议芯片采纳
    const detail = screen.getByRole("region", { name: "文章详情" });
    const summary = await within(detail).findByRole("region", { name: "AI 情报提要" });
    expect(within(summary).queryByText(/计费归属：/)).toBeNull();
    expect(summary.querySelector(".reader-summary-billing")).toHaveTextContent("共享预算");

    const adoptBtn = within(detail).getByRole("button", { name: "采纳 硅光" });
    expect(adoptBtn).toHaveClass("reader-suggestion-chip");
    await user.click(adoptBtn);
    await within(detail).findByText("硅光");

    // 双语对照沉浸模式：开启、收起列表、切回原文自动退出
    expect(within(detail).queryByRole("button", { name: "沉浸阅读" })).toBeNull();
    await user.click(within(detail).getByRole("button", { name: "双语对照" }));
    const immersiveBtn = within(detail).getByRole("button", { name: "沉浸阅读" });
    await user.click(immersiveBtn);
    expect(container.querySelector(".reader-grid")).toHaveAttribute("data-immersive", "true");
    expect(within(detail).getByRole("button", { name: "展开列表" })).toHaveAttribute("aria-pressed", "true");

    // 切出双语模式自动退出沉浸态
    await user.click(within(detail).getByRole("button", { name: "原文" }));
    expect(container.querySelector(".reader-grid")).not.toHaveAttribute("data-immersive");
  });

  it("保留按需生成个人配额提示与重试共享预算提示", async () => {
    mockMatchMedia(true);
    setupFetch(makeArticles(), []);

    const { unmount } = renderReader(`/reader?article=${ARTICLE_2}`);
    const summary2 = await screen.findByRole("region", { name: "AI 情报提要" });
    expect(within(summary2).getByText("重试摘要将使用共享预算。")).toBeVisible();
    expect(within(summary2).getByRole("button", { name: "重试摘要" })).toBeVisible();
    expect(summary2.querySelector(".reader-summary-billing")).toHaveTextContent("个人配额");
    unmount();

    renderReader(`/reader?article=${ARTICLE_3}`);
    const summary3 = await screen.findByRole("region", { name: "AI 情报提要" });
    expect(within(summary3).getByText("按需生成一次摘要将使用你的个人 Token 配额。")).toBeVisible();
    expect(within(summary3).getByRole("button", { name: "生成 AI 摘要" })).toBeVisible();
  });

  it("移动端不渲染桌面快捷键块并保留筛选与来源左侧抽屉", async () => {
    mockMatchMedia(false);
    setupFetch(makeArticles(), []);
    const user = userEvent.setup();

    const { container } = renderReader("/reader");
    expect(container.querySelector(".reader-shortcuts")).toBeNull();

    const trigger = await screen.findByRole("button", { name: "筛选与来源" });
    await user.click(trigger);
    const drawer = await screen.findByRole("dialog", { name: "筛选与来源" });
    expect(within(drawer).getByText("前沿半导体与 AI 观察")).toBeVisible();
    expect(within(drawer).getByRole("checkbox", { name: "合并近似重复" })).toBeVisible();
  });

  it("双语沉浸态经关联报道跳转他篇再返回原文章时自动退出沉浸且保留逃生按钮兜底", async () => {
    mockMatchMedia(true);
    const articles = makeArticles();
    setupFetch(articles, []);
    const user = userEvent.setup();

    const { container, unmount } = renderReader(`/reader?article=${ARTICLE_1}`);
    const detail = screen.getByRole("region", { name: "文章详情" });
    await within(detail).findByRole("heading", { name: "下一代光互连芯片达成实验室里程碑" });

    // 进入文章 1 双语对照沉浸阅读
    await user.click(within(detail).getByRole("button", { name: "双语对照" }));
    await user.click(within(detail).getByRole("button", { name: "沉浸阅读" }));
    expect(container.querySelector(".reader-grid")).toHaveAttribute("data-immersive", "true");

    // 经关联报道跳转文章 2：自动退出沉浸态
    const relatedA = within(detail).getByRole("region", { name: "关联事件与多源报道" });
    await user.click(await within(relatedA).findByRole("link", { name: "区域电网遥测复核报告" }));
    await within(detail).findByRole("heading", { name: "区域电网遥测复核报告" });
    expect(container.querySelector(".reader-grid")).not.toHaveAttribute("data-immersive");

    // 再经关联报道返回文章 1：仍保持非沉浸态，不会困死在隐藏列表的原文视图
    const relatedB = within(detail).getByRole("region", { name: "关联事件与多源报道" });
    await user.click(await within(relatedB).findByRole("link", { name: "下一代光互连芯片达成实验室里程碑" }));
    await within(detail).findByRole("heading", { name: "下一代光互连芯片达成实验室里程碑" });
    expect(container.querySelector(".reader-grid")).not.toHaveAttribute("data-immersive");
    unmount();

    // 兜底验证：即使处于原文模式但 immersive=true，工具条依然保留「展开列表」退出入口
    const onImmersiveChange = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <FeedbackProvider>
            <BasketProvider userId={USER.id}>
              <ReaderArticleDetail
                user={USER}
                article={articles[ARTICLE_1]}
                updatingState={false}
                canImmersive
                immersive
                onImmersiveChange={onImmersiveChange}
                onState={vi.fn()}
                onEditTags={vi.fn()}
                onTags={vi.fn()}
                onTranslation={vi.fn()}
                onRelated={vi.fn()}
              />
            </BasketProvider>
          </FeedbackProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );
    const exitBtn = screen.getByRole("button", { name: "展开列表" });
    expect(exitBtn).toBeVisible();
    await user.click(exitBtn);
    expect(onImmersiveChange).toHaveBeenCalledWith(false);
  });
});
