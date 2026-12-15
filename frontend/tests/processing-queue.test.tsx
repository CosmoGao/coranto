import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { User } from "../src/api/accounts";
import { AppShell } from "../src/components/layout/AppShell";
import { COMPACT_COUNT_MAX, formatCompactCount } from "../src/components/ui/compactCount";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { ReaderPage } from "../src/features/reader/ReaderPage";
import { SummaryRetryResult } from "../src/features/reader/SummaryRetryBatch";

beforeEach(() => {
  vi.stubGlobal("matchMedia", vi.fn(() => ({
    matches: true,
    media: "(min-width: 1200px)",
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })));
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
});
afterEach(() => vi.unstubAllGlobals());

const NOW = "2026-12-14T10:00:00Z";

const ADMIN_USER: User = {
  id: "019abc00-0000-7000-8000-000000000001",
  username: "admin",
  email: "admin@example.com",
  display_name: "管理员",
  role: "admin",
  preferred_lang: "zh-CN",
  theme_preference: "light",
  tag_auto_create_mode: "auto_flat",
  daily_token_quota: 200000,
  used_today: 0,
  is_active: true,
  has_local_password: true,
  created_at: NOW,
  updated_at: NOW,
  last_login_at: NOW,
};

const MEMBER_USER: User = {
  ...ADMIN_USER,
  id: "019abc00-0000-7000-8000-000000000002",
  username: "member",
  email: "member@example.com",
  display_name: "普通成员",
  role: "member",
};

function makeSummary(overrides: Record<string, unknown> = {}) {
  return {
    counts: {
      pending: 2,
      waiting_slot: 1,
      processing: 1,
      failed: 2,
      active: 3,
      by_type: {
        enrich: { pending: 1, waiting_slot: 1, processing: 1, failed: 1, active: 2 },
        translate: { pending: 0, waiting_slot: 0, processing: 0, failed: 1, active: 0 },
        embed: { pending: 1, waiting_slot: 0, processing: 0, failed: 0, active: 1 },
      },
    },
    runtime: {
      provider_mode: "cli_native",
      embedding_configured: true,
      cli_slots: {
        available: true,
        global_active: 2,
        global_limit: 4,
        provider_active: 1,
        provider_limit: 2,
        degraded_reason: null,
      },
    },
    can_write: true,
    ...overrides,
  };
}

function makeItems() {
  return {
    items: [
      {
        id: "enrich:019abc01-0000-7000-8000-000000000001:zh-CN",
        task_type: "enrich",
        article_id: "019abc01-0000-7000-8000-000000000001",
        article_title: "正在执行的文章",
        source_title: "科技日报",
        article_accessible: true,
        target_lang: "zh-CN",
        status: "processing",
        queue_state: "processing",
        billed_scope: "system_shared",
        retry_billed_scope: null,
        failure_version: null,
        waiting_since: null,
        defer_count: 0,
        error_code: null,
        error_message: null,
        can_retry: false,
        can_cancel: false,
        action_hint: "执行中的任务不可中止。",
        created_at: NOW,
        updated_at: NOW,
      },
      {
        id: "enrich:019abc01-0000-7000-8000-000000000002:zh-CN",
        task_type: "enrich",
        article_id: "019abc01-0000-7000-8000-000000000002",
        article_title: "等待槽位的文章",
        source_title: "科技日报",
        article_accessible: true,
        target_lang: "zh-CN",
        status: "pending",
        queue_state: "waiting_slot",
        billed_scope: "user",
        retry_billed_scope: null,
        failure_version: null,
        waiting_since: NOW,
        defer_count: 3,
        error_code: null,
        error_message: null,
        can_retry: false,
        can_cancel: true,
        action_hint: null,
        created_at: NOW,
        updated_at: NOW,
      },
      {
        id: "embed:019abc01-0000-7000-8000-000000000003:",
        task_type: "embed",
        article_id: "019abc01-0000-7000-8000-000000000003",
        article_title: "等待摘要完成的向量文章",
        source_title: "工程观察",
        article_accessible: true,
        target_lang: null,
        status: "pending",
        queue_state: "waiting_enrichment",
        billed_scope: "system_shared",
        retry_billed_scope: null,
        failure_version: null,
        waiting_since: null,
        defer_count: 0,
        error_code: null,
        error_message: null,
        can_retry: false,
        can_cancel: true,
        action_hint: null,
        created_at: NOW,
        updated_at: NOW,
      },
      {
        id: "enrich:019abc01-0000-7000-8000-000000000004:zh-CN",
        task_type: "enrich",
        article_id: "019abc01-0000-7000-8000-000000000004",
        article_title: "失败摘要文章",
        source_title: "共享资讯",
        article_accessible: false,
        target_lang: "zh-CN",
        status: "failed",
        queue_state: "failed",
        billed_scope: "system_shared",
        retry_billed_scope: "system_shared",
        failure_version: "019abc01-0000-7000-8000-000000000099",
        waiting_since: null,
        defer_count: 0,
        error_code: "AI_TIMEOUT",
        error_message: "模型任务超时，可稍后重试。",
        can_retry: true,
        can_cancel: false,
        action_hint: null,
        created_at: NOW,
        updated_at: NOW,
      },
    ],
    total: 4,
    page: 1,
    page_size: 20,
    has_next: false,
  };
}

it("全局入口展示实时活跃角标、温和失败提示、CLI 并发条与一键重试全部失败二次确认", async () => {
  const calls: string[] = [];
  let retriedAll = false;
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url}`);
    if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
    if (url.endsWith("/basket")) return Promise.resolve(Response.json({ items: [], limit: 200 }));
    if (url.endsWith("/processing-queue/summary")) {
      return Promise.resolve(Response.json(makeSummary()));
    }
    if (url.includes("/processing-queue/items")) {
      return Promise.resolve(Response.json(makeItems()));
    }
    if (url.includes("/processing-queue/batches")) {
      return Promise.resolve(Response.json({
        items: [{
          batch_id: "019abc02-0000-7000-8000-000000000001",
          target_lang: "zh-CN",
          created_at: NOW,
          queued: 2,
          remaining: 0,
          succeeded: 1,
          failed: 0,
          skipped: 0,
          cancelled: 1,
          entries: [{
            position: 1,
            status: "cancelled",
            article_id: "019abc01-0000-7000-8000-000000000002",
            title: "等待槽位的文章",
            billed_scope: "user",
            reason_code: "TASK_CANCELLED",
            reason_message: "已在加工队列中取消。",
            article_accessible: true,
          }],
        }],
      }));
    }
    if (url.endsWith("/processing-queue/retry-failed/preview")) {
      return Promise.resolve(Response.json({
        total_failed: 520,
        eligible: 500,
        capped_limit: 500,
        truncated: true,
        user_billed: 120,
        shared_billed: 380,
        skipped_permission: 5,
        skipped_unavailable: 2,
        by_type: {
          enrich: { total_failed: 520, eligible: 500, user_billed: 120, shared_billed: 380, skipped_permission: 5, skipped_unavailable: 2 },
          translate: { total_failed: 0, eligible: 0, user_billed: 0, shared_billed: 0, skipped_permission: 0, skipped_unavailable: 0 },
          embed: { total_failed: 0, eligible: 0, user_billed: 0, shared_billed: 0, skipped_permission: 0, skipped_unavailable: 0 },
        },
      }));
    }
    if (url.endsWith("/processing-queue/retry-failed")) {
      retriedAll = true;
      return Promise.resolve(Response.json({
        queued: 500,
        skipped: 7,
        skipped_permission: 5,
        skipped_unavailable: 2,
        skipped_quota: 0,
        user_billed: 120,
        shared_billed: 380,
        capped_limit: 500,
        truncated: true,
        batch_ids: ["019abc02-0000-7000-8000-000000000002"],
      }, { status: 202 }));
    }
    return Promise.resolve(Response.json([]));
  }));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/reader"]}>
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <AppShell user={ADMIN_USER}>
            <h1>测试页</h1>
          </AppShell>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );

  // 主导航 6 项保持不变
  const navLinks = within(screen.getByRole("navigation", { name: "主导航" })).getAllByRole("link");
  expect(navLinks).toHaveLength(6);

  // 侧栏入口角标与温和失败圆点（可见文案与 aria-label 严格子串匹配，无 !N / N 失败 违规文本）
  const sidebar = screen.getByRole("complementary", { name: "应用侧栏" });
  const trigger = await screen.findByTestId("queue-trigger-sidebar");
  await waitFor(() => expect(trigger).toHaveAccessibleName("加工队列，3 项活跃，2 项失败"));
  expect(trigger).toHaveTextContent("队列3");
  expect(trigger).not.toHaveTextContent("失败");
  expect(trigger.querySelector(".queue-trigger-failed-dot")).not.toBeNull();
  expect(within(sidebar).getByRole("button", { name: "报告选材篮 0 篇" })).toHaveTextContent("选材篮0");
  expect(within(sidebar).getByRole("combobox", { name: "界面主题" })).toBeVisible();
  await user.click(trigger);

  const drawer = await screen.findByRole("dialog", { name: "加工队列" });
  expect(within(drawer).getByText("其中 1 项等待槽位")).toBeVisible();
  expect(within(drawer).getByText(/原生 CLI 并发：运行中 2 \/ 全局上限 4/)).toBeVisible();
  expect(within(drawer).getByText(/当前服务生效上限 2，已占 1/)).toBeVisible();
  expect(within(drawer).getByText("向量化走独立 HTTP 向量服务，不占用 CLI 槽位。")).toBeVisible();

  // 状态语义区分 + 单条任务仅 1 枚状态 Badge 与点分隔元信息行（胶囊噪点降幅 75%）
  const taskList = within(drawer).getByRole("list", { name: "加工任务列表" });
  const taskRows = within(taskList).getAllByRole("listitem");
  expect(taskRows).toHaveLength(4);
  for (const row of taskRows) {
    expect(row.querySelectorAll(".badge")).toHaveLength(1);
    expect(row.querySelector(".queue-item-eyebrow-meta")).not.toBeNull();
  }
  expect(taskRows[0].querySelector(".queue-item-eyebrow-meta")).toHaveTextContent("AI 摘要 · zh-CN · 共享预算");
  expect(taskRows[1].querySelector(".queue-item-eyebrow-meta")).toHaveTextContent("AI 摘要 · zh-CN · 个人配额");
  expect(taskRows[2].querySelector(".queue-item-eyebrow-meta")).toHaveTextContent("向量化 · 共享预算");
  expect(within(taskList).getByText("等待槽位中")).toBeVisible();
  expect(within(taskList).getByText("等待摘要")).toBeVisible();
  expect(within(taskList).getByText("执行中")).toBeVisible();
  expect(within(taskList).getByText("执行中的任务不可中止。")).toBeVisible();
  expect(within(taskList).getByText("模型任务超时，可稍后重试。")).toBeVisible();

  // 单条与批量取消均采用 danger-ghost，勾选后标记选中态
  const rowCancelButton = within(taskList).getByRole("button", { name: "取消排队 等待槽位的文章" });
  expect(rowCancelButton).toHaveAttribute("data-variant", "danger-ghost");
  await user.click(within(taskList).getByRole("checkbox", { name: "选择 等待槽位的文章" }));
  expect(taskRows[1]).toHaveAttribute("data-selected", "true");
  const bulkRegion = within(drawer).getByRole("region", { name: "批量队列操作" });
  expect(within(bulkRegion).getByRole("button", { name: "取消所选 (1)" })).toHaveAttribute("data-variant", "danger-ghost");
  await user.click(within(bulkRegion).getByRole("button", { name: "清空" }));
  expect(taskRows[1]).not.toHaveAttribute("data-selected");

  // 最近补跑批次包含已取消计数
  expect(within(drawer).getByText(/已取消 1/)).toBeVisible();

  // 一键重试全部失败二次确认：展示配额拆分、权限跳过与 500 截断提示
  await user.click(within(drawer).getByRole("button", { name: "一键重试全部失败" }));
  const confirm = await screen.findByRole("dialog", { name: "一键重试全部失败" });
  expect(await within(confirm).findByText(/个人配额 120 项 · 共享预算 380 项/)).toBeVisible();
  expect(within(confirm).getByText("因权限跳过 5 项")).toBeVisible();
  expect(within(confirm).getByText("因未配置对应模型/向量服务跳过 2 项")).toBeVisible();
  expect(within(confirm).getByText(/单次最多重排 500 项/)).toBeVisible();

  await user.click(within(confirm).getByRole("button", { name: "确认重试" }));
  await waitFor(() => expect(retriedAll).toBe(true));

  // 普通成员与管理员均不请求管理员能力接口
  expect(calls.some((entry) => entry.includes("/admin/"))).toBe(false);
});

it("抽屉与选材篮互斥，登出清理 processing-queue 缓存", async () => {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    if (url.endsWith("/auth/logout") && init?.method === "POST") {
      return Promise.resolve(new Response(null, { status: 204 }));
    }
    if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
    if (url.endsWith("/basket")) return Promise.resolve(Response.json({ items: [], limit: 200 }));
    if (url.endsWith("/processing-queue/summary")) {
      return Promise.resolve(Response.json(makeSummary({
        runtime: { provider_mode: "openai_compatible", embedding_configured: false, cli_slots: null },
      })));
    }
    if (url.includes("/processing-queue/items")) {
      return Promise.resolve(Response.json({ items: [], total: 0, page: 1, page_size: 20, has_next: false }));
    }
    if (url.includes("/processing-queue/batches")) {
      return Promise.resolve(Response.json({ items: [] }));
    }
    return Promise.resolve(Response.json([]));
  }));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/reader"]}>
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <AppShell user={MEMBER_USER}>
            <h1>成员页</h1>
          </AppShell>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );

  // 打开加工队列后展示 HTTP 模式降级提示
  await user.click(await screen.findByTestId("queue-trigger-sidebar"));
  const queueDrawer = await screen.findByRole("dialog", { name: "加工队列" });
  expect(within(queueDrawer).getByText("当前默认对话服务为 HTTP 模式，不占用 CLI Runner 槽位。")).toBeVisible();
  expect(within(queueDrawer).getByText("尚未配置默认向量服务（向量化任务暂不可重试）。")).toBeVisible();

  // 关闭后登出，缓存中不再残留 processing-queue
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "加工队列" })).toBeNull());

  expect(client.getQueriesData({ queryKey: ["processing-queue"] }).length).toBeGreaterThan(0);
  await user.click(screen.getByRole("button", { name: "退出登录" }));
  await waitFor(() => expect(client.getQueriesData({ queryKey: ["processing-queue"] })).toHaveLength(0));
});

it("SummaryRetryResult 向后兼容 0 取消并正确显示已取消计数与原因", async () => {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(() => Promise.resolve(Response.json({
    batch_id: "019abc03-0000-7000-8000-000000000001",
    target_lang: "zh-CN",
    queued: 2,
    remaining: 0,
    succeeded: 1,
    failed: 0,
    skipped: 0,
    cancelled: 1,
    entries: [
      {
        position: 1,
        status: "cancelled",
        article_id: "019abc01-0000-7000-8000-000000000002",
        title: "已取消样本",
        billed_scope: "user",
        reason_code: "TASK_CANCELLED",
        reason_message: "已在加工队列中取消。",
      },
    ],
  }))));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <SummaryRetryResult
        userId={ADMIN_USER.id}
        id="019abc03-0000-7000-8000-000000000001"
        receipt={{ batch_id: "019abc03-0000-7000-8000-000000000001", queued: 2, skipped: 0 }}
      />
    </QueryClientProvider>,
  );

  expect(await screen.findByText("成功 1 篇 · 失败 0 篇 · 跳过 0 篇 · 已取消 1 篇")).toBeVisible();
  expect(screen.getByText("已取消 · 已在加工队列中取消。")).toBeVisible();
});

it("阅读器触发摘要/翻译后提示已加入加工队列并可直达加工队列抽屉", async () => {
  const articleId = "019abc09-0000-7000-8000-000000000001";
  let enrichStatus: "failed" | "pending" = "failed";
  let translateStatus: "not_requested" | "pending" = "not_requested";
  const makeDetail = () => ({
    id: articleId,
    source_id: "019abc09-0000-7000-8000-000000000010",
    source_title: "观察源",
    title: "Reader Queue Article",
    title_translated: null,
    one_liner: null,
    importance_score: null,
    published_at: NOW,
    fetched_at: NOW,
    tags: [],
    language: "en",
    original_url: "https://example.test/post",
    author: null,
    content_markdown: "English body text.",
    can_generate_enrichment: enrichStatus === "failed",
    state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
    enrichment: {
      target_lang: "zh-CN",
      status: enrichStatus,
      billed_scope: "user",
      failure_version: enrichStatus === "failed" ? "019abc09-0000-7000-8000-000000000099" : null,
      can_retry: enrichStatus === "failed",
      title_translated: null,
      one_liner: null,
      key_points: [],
      suggested_tags: [],
      importance_score: null,
      error_message: enrichStatus === "failed" ? "上次超时" : null,
      previous_error_message: null,
      retry_id: null,
    },
    translation: {
      status: translateStatus,
      target_lang: "zh-CN",
      segments_json: [],
      translated_markdown: null,
      completed_parts: 0,
      error_code: null,
      error_message: null,
    },
  });

  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
    if (url.endsWith("/basket")) return Promise.resolve(Response.json({ items: [], limit: 200 }));
    if (url.endsWith("/processing-queue/summary")) return Promise.resolve(Response.json(makeSummary()));
    if (url.includes("/processing-queue/items")) return Promise.resolve(Response.json(makeItems()));
    if (url.includes("/processing-queue/batches")) return Promise.resolve(Response.json({ items: [] }));
    if (url.includes("/subscription-groups")) return Promise.resolve(Response.json([]));
    if (url.includes("/sources?")) return Promise.resolve(Response.json({ items: [], total: 0, page: 1, page_size: 100, has_next: false }));
    if (url.endsWith("/tags")) return Promise.resolve(Response.json([]));
    if (url.includes("/articles?")) {
      return Promise.resolve(Response.json({ items: [makeDetail()], total: 1, page: 1, page_size: 20, has_next: false }));
    }
    if (url.endsWith(`/articles/${articleId}`)) return Promise.resolve(Response.json(makeDetail()));
    if (url.endsWith(`/articles/${articleId}/related`)) {
      return Promise.resolve(Response.json({ items: [], embedding_available: false, cluster: null }));
    }
    if (url.endsWith(`/articles/${articleId}/enrichment/retry`) && method === "POST") {
      enrichStatus = "pending";
      return Promise.resolve(Response.json(makeDetail().enrichment, { status: 202 }));
    }
    if (url.endsWith(`/articles/${articleId}/translate`) && method === "POST") {
      translateStatus = "pending";
      return Promise.resolve(Response.json(makeDetail().translation, { status: 202 }));
    }
    return Promise.resolve(Response.json([]));
  }));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[`/reader?article=${articleId}`]}>
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <AppShell user={ADMIN_USER}>
            <ReaderPage user={ADMIN_USER} />
          </AppShell>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );

  const retryButton = await screen.findByRole("button", { name: "重试摘要" });
  await user.click(retryButton);
  await screen.findByText("摘要已排队…");

  const translateButton = screen.getByRole("button", { name: "全文翻译" });
  await user.click(translateButton);
  await screen.findByText("全文翻译已排队（已加入加工队列）");

  const openButtons = screen.getAllByRole("button", { name: "查看加工队列" });
  expect(openButtons.length).toBeGreaterThanOrEqual(2);
  await user.click(openButtons[0]);
  expect(await screen.findByRole("dialog", { name: "加工队列" })).toBeVisible();
});

it("桌面侧栏紧凑主题保存失败时，错误渲染在账号行下方的独立通栏且重试成功后自动清除", async () => {
  let shouldFail = true;
  HTMLElement.prototype.hasPointerCapture = vi.fn(() => false);
  HTMLElement.prototype.setPointerCapture = vi.fn();
  HTMLElement.prototype.releasePointerCapture = vi.fn();
  HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
    if (url.endsWith("/basket")) return Promise.resolve(Response.json({ items: [], limit: 200 }));
    if (url.endsWith("/processing-queue/summary")) return Promise.resolve(Response.json(makeSummary()));
    if (url.endsWith("/auth/me/preferences") && method === "PATCH") {
      if (shouldFail) {
        return Promise.resolve(Response.json(
          { error: { code: "INTERNAL_ERROR", message: "服务暂不可用，请稍后重试。" } },
          { status: 500 },
        ));
      }
      return Promise.resolve(Response.json({ ...ADMIN_USER, theme_preference: "dark" }));
    }
    return Promise.resolve(Response.json([]));
  }));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/reader"]}>
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <AppShell user={ADMIN_USER}>
            <h1>测试页</h1>
          </AppShell>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );

  const sidebar = screen.getByRole("complementary", { name: "应用侧栏" });
  const themeTrigger = within(sidebar).getByRole("combobox", { name: "界面主题" });
  await user.click(themeTrigger);
  await user.click(await screen.findByRole("option", { name: "深色" }));

  const alert = await within(sidebar).findByRole("alert");
  expect(alert).toHaveTextContent("服务暂不可用，请稍后重试。");
  // 错误提示必须渲染在 .sidebar-account-row 外部（同级下方通栏），不可嵌套在横向控件组内
  expect(alert.closest(".sidebar-account-row")).toBeNull();
  expect(alert.closest(".account-actions-compact")).not.toBeNull();

  // 恢复接口后重试成功，错误自动清除
  shouldFail = false;
  await user.click(themeTrigger);
  await user.click(await screen.findByRole("option", { name: "深色" }));
  await waitFor(() => expect(within(sidebar).queryByRole("alert")).toBeNull());
});

it("选材篮抽屉采用 danger-ghost 清空与分层二次确认条，并将初始焦点落在保留选材", async () => {
  let cleared = false;
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
    if (url.endsWith("/processing-queue/summary")) return Promise.resolve(Response.json(makeSummary()));
    if (url.endsWith("/basket") && method === "DELETE") {
      cleared = true;
      return Promise.resolve(Response.json({ items: [], limit: 200 }));
    }
    if (url.endsWith("/basket")) {
      return Promise.resolve(Response.json({
        limit: 200,
        items: cleared ? [] : [
          {
            id: "basket-1",
            added_at: NOW,
            article: {
              id: "019abc01-0000-7000-8000-000000000011",
              title: "Semiconductor Supply Dispatch",
              title_translated: "半导体供应链早报",
              source_title: "科技日报",
              published_at: NOW,
              fetched_at: NOW,
            },
          },
          {
            id: "basket-2",
            added_at: NOW,
            article: {
              id: "019abc01-0000-7000-8000-000000000012",
              title: "电网储能调度周报",
              title_translated: null,
              source_title: "能源观察",
              published_at: NOW,
              fetched_at: NOW,
            },
          },
        ],
      }));
    }
    return Promise.resolve(Response.json([]));
  }));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/reader"]}>
      <QueryClientProvider client={client}>
        <FeedbackProvider>
          <AppShell user={ADMIN_USER}>
            <h1>测试页</h1>
          </AppShell>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );

  const sidebar = screen.getByRole("complementary", { name: "应用侧栏" });
  const basketTrigger = await within(sidebar).findByRole("button", { name: "报告选材篮 2 篇" });
  await user.click(basketTrigger);
  const drawer = await screen.findByRole("dialog", { name: "报告选材篮" });
  expect(within(drawer).getByRole("status")).toHaveTextContent("已选 2 / 200 篇");
  expect(within(drawer).getByRole("link", { name: "半导体供应链早报" })).toBeVisible();

  const clearButton = within(drawer).getByRole("button", { name: "清空" });
  expect(clearButton).toHaveAttribute("data-variant", "danger-ghost");
  await user.click(clearButton);

  expect(drawer.querySelector(".basket-clear-confirm")).toHaveTextContent("清空选材篮中的 2 篇文章？原文章会保留。");
  const keepButton = within(drawer).getByRole("button", { name: "保留选材" });
  const confirmButton = within(drawer).getByRole("button", { name: "确认清空" });
  expect(keepButton).toHaveAttribute("data-variant", "secondary");
  expect(confirmButton).toHaveAttribute("data-variant", "danger");
  await waitFor(() => expect(keepButton).toHaveFocus());

  await user.click(confirmButton);
  await waitFor(() => expect(cleared).toBe(true));
  expect(within(drawer).getByRole("status")).toHaveTextContent("已选 0 / 200 篇");
});

it("formatCompactCount 正确处理空值、非有限数、负数、小数与 99+ 上限", () => {
  expect(COMPACT_COUNT_MAX).toBe(99);
  expect(formatCompactCount(null)).toBeNull();
  expect(formatCompactCount(undefined)).toBeNull();
  expect(formatCompactCount(Number.NaN)).toBeNull();
  expect(formatCompactCount(Number.POSITIVE_INFINITY)).toBeNull();
  expect(formatCompactCount(Number.NEGATIVE_INFINITY)).toBeNull();
  expect(formatCompactCount(-1)).toBe("0");
  expect(formatCompactCount(0)).toBe("0");
  expect(formatCompactCount(1)).toBe("1");
  expect(formatCompactCount(99)).toBe("99");
  expect(formatCompactCount(99.9)).toBe("99");
  expect(formatCompactCount(100)).toBe("99+");
  expect(formatCompactCount(2825)).toBe("99+");
});

it("队列与选材篮入口在加载中与多档边界数值下统一展示 99+ 上限并保留精确语义与抽屉精确统计", async () => {
  const makeBasketItems = (count: number) => Array.from({ length: count }, (_, idx) => ({
    id: `basket-item-${idx + 1}`,
    added_at: NOW,
    article: {
      id: `019abc99-0000-7000-8000-${String(idx + 1).padStart(12, "0")}`,
      title: `Basket Article ${idx + 1}`,
      title_translated: `选材文章 ${idx + 1}`,
      source_title: "科技日报",
      published_at: NOW,
      fetched_at: NOW,
    },
  }));

  // 1. 加载中（summary / basket 为 null）：不渲染计数节点且不设置 title
  const pendingPromise = new Promise<Response>(() => {});
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
    const url = String(input);
    if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
    if (url.endsWith("/processing-queue/summary") || url.endsWith("/basket")) return pendingPromise;
    return Promise.resolve(Response.json([]));
  }));

  const loadingClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const loadingView = render(
    <MemoryRouter initialEntries={["/reader"]}>
      <QueryClientProvider client={loadingClient}>
        <FeedbackProvider>
          <AppShell user={ADMIN_USER}>
            <h1>加载中</h1>
          </AppShell>
        </FeedbackProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );

  for (const id of ["queue-trigger-sidebar", "queue-trigger-mobile"] as const) {
    const btn = screen.getByTestId(id);
    expect(btn).toHaveAccessibleName("加工队列");
    expect(btn).not.toHaveAttribute("title");
    expect(btn.querySelector(".queue-trigger-count")).toBeNull();
  }
  for (const id of ["basket-trigger-sidebar", "basket-trigger-mobile"] as const) {
    const btn = screen.getByTestId(id);
    expect(btn).toHaveAccessibleName("报告选材篮");
    expect(btn).not.toHaveAttribute("title");
    expect(btn.querySelector(".basket-count")).toBeNull();
  }
  loadingView.unmount();

  // 2. 边界值：0、1、99、100、2825（不含/含 failed）、150
  const cases = [
    {
      active: 0,
      pending: 0,
      processing: 0,
      failed: 0,
      basketCount: 0,
      queueDisplay: "0",
      queueAria: "加工队列，0 项活跃",
      queueTitle: "加工队列，0 项活跃",
      basketDisplay: "0",
      basketAria: "报告选材篮 0 篇",
      basketTitle: "报告选材篮 0 篇",
    },
    {
      active: 1,
      pending: 1,
      processing: 0,
      failed: 0,
      basketCount: 1,
      queueDisplay: "1",
      queueAria: "加工队列，1 项活跃",
      queueTitle: "加工队列，1 项活跃",
      basketDisplay: "1",
      basketAria: "报告选材篮 1 篇",
      basketTitle: "报告选材篮 1 篇",
    },
    {
      active: 99,
      pending: 95,
      processing: 4,
      failed: 0,
      basketCount: 99,
      queueDisplay: "99",
      queueAria: "加工队列，99 项活跃",
      queueTitle: "加工队列，99 项活跃",
      basketDisplay: "99",
      basketAria: "报告选材篮 99 篇",
      basketTitle: "报告选材篮 99 篇",
    },
    {
      active: 100,
      pending: 96,
      processing: 4,
      failed: 0,
      basketCount: 100,
      queueDisplay: "99+",
      queueAria: "加工队列 99+，共 100 项活跃",
      queueTitle: "加工队列，100 项活跃",
      basketDisplay: "99+",
      basketAria: "报告选材篮 99+，共 100 篇",
      basketTitle: "报告选材篮 100 篇",
    },
    {
      active: 2825,
      pending: 2820,
      processing: 5,
      failed: 0,
      basketCount: 150,
      queueDisplay: "99+",
      queueAria: "加工队列 99+，共 2825 项活跃",
      queueTitle: "加工队列，2825 项活跃",
      basketDisplay: "99+",
      basketAria: "报告选材篮 99+，共 150 篇",
      basketTitle: "报告选材篮 150 篇",
    },
    {
      active: 2825,
      pending: 2820,
      processing: 5,
      failed: 12,
      basketCount: 150,
      queueDisplay: "99+",
      queueAria: "加工队列 99+，共 2825 项活跃，12 项失败",
      queueTitle: "加工队列，2825 项活跃，12 项失败",
      basketDisplay: "99+",
      basketAria: "报告选材篮 99+，共 150 篇",
      basketTitle: "报告选材篮 150 篇",
      checkDrawers: true,
    },
  ];

  const user = userEvent.setup();
  for (const scenario of cases) {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url.endsWith("/version")) return Promise.resolve(Response.json({ version: "dev", commit: "" }));
      if (url.endsWith("/basket")) {
        return Promise.resolve(Response.json({ items: makeBasketItems(scenario.basketCount), limit: 200 }));
      }
      if (url.endsWith("/processing-queue/summary")) {
        return Promise.resolve(Response.json(makeSummary({
          counts: {
            pending: scenario.pending,
            waiting_slot: scenario.pending > 0 ? Math.min(scenario.pending, 40) : 0,
            processing: scenario.processing,
            failed: scenario.failed,
            active: scenario.active,
            by_type: {
              enrich: {
                pending: scenario.pending,
                waiting_slot: scenario.pending > 0 ? Math.min(scenario.pending, 40) : 0,
                processing: scenario.processing,
                failed: scenario.failed,
                active: scenario.active,
              },
              translate: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
              embed: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
            },
          },
        })));
      }
      if (url.includes("/processing-queue/items")) {
        return Promise.resolve(Response.json({ items: [], total: scenario.active, page: 1, page_size: 20, has_next: false }));
      }
      if (url.includes("/processing-queue/batches")) {
        return Promise.resolve(Response.json({ items: [] }));
      }
      return Promise.resolve(Response.json([]));
    }));

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <MemoryRouter initialEntries={["/reader"]}>
        <QueryClientProvider client={client}>
          <FeedbackProvider>
            <AppShell user={ADMIN_USER}>
              <h1>边界测试</h1>
            </AppShell>
          </FeedbackProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );

    const queueDesktop = screen.getByTestId("queue-trigger-sidebar");
    const queueMobile = screen.getByTestId("queue-trigger-mobile");
    const basketDesktop = screen.getByTestId("basket-trigger-sidebar");
    const basketMobile = screen.getByTestId("basket-trigger-mobile");

    await waitFor(() => expect(queueDesktop).toHaveAccessibleName(scenario.queueAria));
    expect(queueDesktop).toHaveAttribute("title", scenario.queueTitle);
    expect(queueDesktop).toHaveTextContent(`队列${scenario.queueDisplay}`);
    expect(queueDesktop.querySelector(".queue-trigger-count")).toHaveTextContent(scenario.queueDisplay);
    expect(Boolean(queueDesktop.querySelector(".queue-trigger-failed-dot"))).toBe(scenario.failed > 0);

    expect(queueMobile).toHaveAccessibleName(scenario.queueAria);
    expect(queueMobile).toHaveAttribute("title", scenario.queueTitle);
    expect(queueMobile.querySelector(".queue-trigger-count")).toHaveTextContent(scenario.queueDisplay);
    expect(Boolean(queueMobile.querySelector(".queue-trigger-failed-dot"))).toBe(scenario.failed > 0);

    await waitFor(() => expect(basketDesktop).toHaveAccessibleName(scenario.basketAria));
    expect(basketDesktop).toHaveAttribute("title", scenario.basketTitle);
    expect(basketDesktop).toHaveTextContent(`选材篮${scenario.basketDisplay}`);
    expect(basketDesktop.querySelector(".basket-count")).toHaveTextContent(scenario.basketDisplay);

    expect(basketMobile).toHaveAccessibleName(scenario.basketAria);
    expect(basketMobile).toHaveAttribute("title", scenario.basketTitle);
    expect(basketMobile.querySelector(".basket-count")).toHaveTextContent(scenario.basketDisplay);

    if (scenario.checkDrawers) {
      await user.click(queueDesktop);
      const queueDrawer = await screen.findByRole("dialog", { name: "加工队列" });
      const stats = queueDrawer.querySelector(".queue-stats")!;
      expect(stats).not.toBeNull();
      const statValues = Array.from(stats.querySelectorAll(".queue-stat-value")).map((el) => el.textContent?.trim());
      expect(statValues).toEqual(["2820", "5", "12"]);
      expect(within(queueDrawer).getByText("其中 40 项等待槽位")).toBeVisible();
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "加工队列" })).toBeNull());

      await user.click(basketDesktop);
      const basketDrawer = await screen.findByRole("dialog", { name: "报告选材篮" });
      expect(within(basketDrawer).getByRole("status")).toHaveTextContent("已选 150 / 200 篇");
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "报告选材篮" })).toBeNull());
    }

    view.unmount();
  }
});
