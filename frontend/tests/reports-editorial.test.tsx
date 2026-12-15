import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Article } from "../src/api/reader";
import type { Report, Template } from "../src/api/reports";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { countAdvancedFilters } from "../src/features/reports/ArticleSelection";
import { BasketProvider } from "../src/features/reports/Basket";
import { ReportDetail } from "../src/features/reports/ReportDetail";
import { ReportsPage } from "../src/features/reports/ReportsPage";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const ART_1 = "019abc80-0000-7000-8000-000000000001";
const ART_2 = "019abc80-0000-7000-8000-000000000002";
const TAG_OBS = "019abc70-0000-7000-8000-000000000001";
const REPORT_ID = "019abc90-0000-7000-8000-000000000010";

const ARTICLES: Article[] = [
  {
    id: ART_1,
    source_id: SOURCE_ID,
    source_title: FIXTURE_SOURCE.title,
    title: "North Harbor Tide Telemetry",
    title_translated: "北岸潮位观测公开",
    one_liner: "观测台公开近 24 小时潮位与航道调度原始记录。",
    importance_score: 5,
    published_at: TIME,
    fetched_at: TIME,
    tags: [{ id: TAG_OBS, name: "观测", origin: "ai" }],
    state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
  },
  {
    id: ART_2,
    source_id: SOURCE_ID,
    source_title: FIXTURE_SOURCE.title,
    title: "城西交通增设夜班",
    title_translated: null,
    one_liner: "城西干线夜间班次加密。",
    importance_score: 3,
    published_at: TIME,
    fetched_at: TIME,
    tags: [],
    state: { is_read: true, is_starred: false, read_at: TIME, starred_at: null, note: null },
  },
];

const TEMPLATE: Template = {
  id: "tpl-1",
  name: "每日情报早报",
  description: "面向值班编辑的精简简报模板。",
  system_prompt: "system",
  user_prompt_template: "user",
  output_structure_hint: null,
  default_language: "zh-CN",
  model_tier: "reasoning",
  is_system: true,
  slug: "daily",
  visibility: "system",
  owner_user_id: null,
  owner_display_name: null,
  can_edit: false,
  forked_from_id: null,
};

const REPORT: Report = {
  id: REPORT_ID,
  title: "港湾证据日报",
  template_id: TEMPLATE.id,
  template_name: TEMPLATE.name,
  template_snapshot: {
    name: TEMPLATE.name,
    description: TEMPLATE.description,
    system_prompt: TEMPLATE.system_prompt,
    user_prompt_template: TEMPLATE.user_prompt_template,
    output_structure_hint: null,
    default_language: "zh-CN",
    model_tier: "reasoning",
  },
  status: "completed",
  generation_attempt: 1,
  synthesis_strategy: "direct",
  article_count: 2,
  created_at: TIME,
  completed_at: TIME,
  trigger_mode: "scheduled",
  extra_instructions: "突出港湾调度变化。",
  filter_snapshot: {},
  content_markdown: "## 核心进展\n\n北岸观测记录已公开[1]，城西夜班同步调整。",
  citations: {
    "1": {
      article_id: ART_1,
      title: "North Harbor Tide Telemetry",
      title_translated: "北岸潮位观测公开",
      source_name: FIXTURE_SOURCE.title,
      original_url: "https://observatory.example.test/tide",
      published_at: TIME,
      one_liner: "观测台公开近 24 小时潮位记录。",
      key_points: [],
    },
  },
  model_used: "gpt-5-editorial",
  prompt_tokens: 3200,
  completion_tokens: 940,
  invalid_citations_stripped: 1,
  error_code: null,
  error_message: null,
};

function jsonResponse(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderWithProviders(ui: ReactNode, initialEntry = "/reports") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <FeedbackProvider>
          <BasketProvider userId={FIXTURE_USER.id}>
            {ui}
          </BasketProvider>
        </FeedbackProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} }));

afterEach(() => {
  vi.restoreAllMocks();
});

describe("countAdvancedFilters 计数逻辑", () => {
  it("忽略关键词 q 并准确统计全部已激活高级条件", () => {
    expect(countAdvancedFilters({})).toBe(0);
    expect(countAdvancedFilters({ q: "潮位" })).toBe(0);
    expect(countAdvancedFilters({
      q: "潮位",
      source_id: [SOURCE_ID],
      tag_ids: [TAG_OBS],
      tag_mode: "and",
      exclude_tag_ids: ["tag-x"],
      date_from: TIME,
      date_field: "fetched_at",
      is_read: false,
      is_starred: true,
      min_importance: 4,
      in_basket: true,
    })).toBe(10);
  });
});

describe("选材与报告工作台（/reports）重塑", () => {
  function mockWorkbenchFetch(basketIdsRef: { current: string[] }, requestedUrls?: string[]) {
    return vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, "http://localhost");
      const path = url.pathname.replace(/^\/api\/v1/, "");
      const method = init?.method ?? "GET";
      requestedUrls?.push(path + url.search);

      if (path === "/basket" && method === "GET") {
        return Promise.resolve(jsonResponse({
          limit: 100,
          items: basketIdsRef.current.map((id, i) => ({ id: "b-" + i, article: ARTICLES.find((a) => a.id === id)!, added_at: TIME })),
        }));
      }
      if (path.startsWith("/basket/items/") && method === "DELETE") {
        const removeId = path.slice("/basket/items/".length);
        basketIdsRef.current = basketIdsRef.current.filter((id) => id !== removeId);
        return Promise.resolve(jsonResponse({
          limit: 100,
          items: basketIdsRef.current.map((id, i) => ({ id: "b-" + i, article: ARTICLES.find((a) => a.id === id)!, added_at: TIME })),
        }));
      }
      if (path === "/tags") {
        return Promise.resolve(jsonResponse([
          { id: TAG_OBS, parent_id: null, name: "观测", slug: "obs", color_token: null, sort_order: 1, article_count: 1 },
        ]));
      }
      if (path === "/sources") {
        return Promise.resolve(jsonResponse({ items: [FIXTURE_SOURCE], total: 1, page: 1, page_size: 100, has_next: false }));
      }
      if (path === "/articles") {
        const minImportance = url.searchParams.get("min_importance");
        const isRead = url.searchParams.get("is_read");
        const items = ARTICLES.filter((item) => {
          if (minImportance && (item.importance_score ?? 0) < Number(minImportance)) return false;
          if (isRead === "false" && item.state.is_read) return false;
          return true;
        });
        return Promise.resolve(jsonResponse({ items, total: items.length, page: 1, page_size: 20, has_next: false }));
      }
      if (path === "/report-templates") return Promise.resolve(jsonResponse([TEMPLATE]));
      if (path === "/reports") return Promise.resolve(jsonResponse({ items: [], total: 0, page: 1, page_size: 20, has_next: false }));
      return Promise.resolve(jsonResponse({}));
    });
  }

  it("接入公共 Tabs 原语并支持手动激活键盘导航", async () => {
    const user = userEvent.setup();
    mockWorkbenchFetch({ current: [ART_1] });
    const { container } = renderWithProviders(<ReportsPage user={FIXTURE_USER} />);

    expect(container.querySelector(".tabs-list")).not.toBeNull();
    expect(screen.getAllByRole("tab")).toHaveLength(5);
    const generateTab = screen.getByRole("tab", { name: "筛选与生成" });
    const templatesTab = screen.getByRole("tab", { name: "提示词模板" });
    generateTab.focus();
    await user.keyboard("{ArrowRight}");
    expect(templatesTab).toHaveFocus();
    expect(generateTab).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Enter}");
    expect(templatesTab).toHaveAttribute("aria-selected", "true");
  });

  it("默认收起高级筛选，快捷筛选同步计数，展开后保留完整高级筛选与重置", async () => {
    const user = userEvent.setup();
    const requestedUrls: string[] = [];
    mockWorkbenchFetch({ current: [ART_1] }, requestedUrls);
    renderWithProviders(<ReportsPage user={FIXTURE_USER} />);

    await screen.findByRole("link", { name: "北岸潮位观测公开" });
    const advancedBtn = screen.getByRole("button", { name: /^高级筛选/ });
    expect(advancedBtn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "应用筛选" })).toBeNull();

    // 快捷筛选区域具备合规 group 语义，快捷筛选芯片即时同步计数
    expect(screen.getByRole("group", { name: "快捷筛选" })).toBeVisible();
    const highImp = screen.getByRole("button", { name: "高重要度 ≥4" });
    await user.click(highImp);
    expect(highImp).toHaveAttribute("aria-pressed", "true");
    expect(advancedBtn).toHaveTextContent("高级筛选 (1)");
    await waitFor(() => {
      expect(requestedUrls.some((entry) => entry.includes("min_importance=4"))).toBe(true);
    });

    await user.click(advancedBtn);
    expect(advancedBtn).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "应用筛选" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "重置筛选" }));
    expect(advancedBtn).toHaveTextContent("高级筛选");
  });

  it("右侧选材摘要条替代原生 details，支持展开查看与移出选材", async () => {
    const user = userEvent.setup();
    mockWorkbenchFetch({ current: [ART_1] });
    const { container } = renderWithProviders(<ReportsPage user={FIXTURE_USER} />);

    await screen.findByText("选材篮 · 1 篇");
    expect(container.querySelector("#report-generator details")).toBeNull();
    const basketBar = container.querySelector(".report-basket-bar") as HTMLElement;
    await user.click(within(basketBar).getByRole("button", { name: "查看选材" }));
    expect(within(basketBar).getByRole("button", { name: "收起" })).toHaveAttribute("aria-expanded", "true");
    await user.click(within(basketBar).getByRole("button", { name: "移出选材篮 北岸潮位观测公开" }));
    await waitFor(() => {
      expect(basketBar).toHaveTextContent("选材篮 · 0 篇");
    });
  });
});

describe("报告详情（/reports/:id）出版物排版", () => {
  it("正文绝对置顶、生成详情默认折叠可展开、参考文献先于推送历史，并保留引用弹窗交互", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, "http://localhost");
      const path = url.pathname.replace(/^\/api\/v1/, "");
      if (path === "/reports/" + REPORT_ID) return Promise.resolve(jsonResponse(REPORT));
      if (path === `/reports/${REPORT_ID}/deliveries`) {
        return Promise.resolve(jsonResponse({ items: [], total: 0, page: 1, page_size: 20, has_next: false }));
      }
      if (path === "/basket") return Promise.resolve(jsonResponse({ limit: 100, items: [] }));
      return Promise.resolve(jsonResponse({}));
    });

    const { container } = renderWithProviders(
      <Routes><Route path="/reports/:id" element={<ReportDetail user={FIXTURE_USER} />} /></Routes>,
      `/reports/${REPORT_ID}`,
    );

    await screen.findByRole("heading", { name: "港湾证据日报", level: 1 });

    // 单行紧凑副标含核心阅读信息
    const byline = container.querySelector(".report-byline") as HTMLElement;
    expect(byline).toHaveTextContent("已完成");
    expect(byline).toHaveTextContent("定时简报");
    expect(byline).toHaveTextContent("每日情报早报");
    expect(byline).toHaveTextContent("2 篇素材");

    // 运维元数据默认折叠在「生成详情」内
    const detailsToggle = screen.getByRole("button", { name: "生成详情" });
    expect(detailsToggle).toHaveAttribute("aria-expanded", "false");
    expect(detailsToggle).toHaveAttribute("aria-controls", "report-generation-details");
    const detailsSection = container.querySelector("#report-generation-details") as HTMLElement;
    expect(detailsSection).toHaveAttribute("hidden");
    expect(screen.queryByText("gpt-5-editorial")).toBeNull();

    // 正文 → 参考文献 → 推送历史 的 DOM 置顶顺序
    const reading = container.querySelector(".report-reading") as HTMLElement;
    const references = container.querySelector(".report-references-card") as HTMLElement;
    const deliveriesHeading = screen.getByRole("heading", { name: "推送历史", level: 2 });
    expect(reading.compareDocumentPosition(references) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(references.compareDocumentPosition(deliveriesHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // 展开「生成详情」展示运维元数据
    await user.click(detailsToggle);
    expect(detailsToggle).toHaveAttribute("aria-expanded", "true");
    expect(detailsSection).not.toHaveAttribute("hidden");
    expect(within(detailsSection).getByText("gpt-5-editorial")).toBeVisible();
    expect(within(detailsSection).getByText("3,200 / 940")).toBeVisible();

    // 行内引用 [1] 点击打开弹窗、Escape 关闭并回焦
    const citation = screen.getByRole("button", { name: "查看引用 [1]" });
    await user.click(citation);
    expect(await screen.findByRole("dialog", { name: "引用 [1]" })).toBeVisible();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "引用 [1]" })).toBeNull();
    expect(citation).toHaveFocus();
  });

  it("失败报告异常提示直接暴露在报头下方而非折叠区", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, "http://localhost");
      const path = url.pathname.replace(/^\/api\/v1/, "");
      if (path === "/reports/" + REPORT_ID) {
        return Promise.resolve(jsonResponse({
          ...REPORT,
          status: "failed",
          content_markdown: "",
          error_code: "LLM_TIMEOUT",
          error_message: "上游模型超时，请重试生成。",
        }));
      }
      if (path === "/basket") return Promise.resolve(jsonResponse({ limit: 100, items: [] }));
      return Promise.resolve(jsonResponse({}));
    });

    renderWithProviders(
      <Routes><Route path="/reports/:id" element={<ReportDetail user={FIXTURE_USER} />} /></Routes>,
      `/reports/${REPORT_ID}`,
    );

    await screen.findByRole("heading", { name: "港湾证据日报", level: 1 });
    expect(screen.getByRole("button", { name: "生成详情" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("上游模型超时，请重试生成。")).toBeVisible();
  });
});
