import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { QuotaTimezoneView, SharedQuotaView, UsagePage } from "../src/api/ai";
import { formatTimeInTimeZone } from "../src/api/sources";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { DateInput, Field } from "../src/components/ui/Fields";
import {
  getTodayIsoDateInTimeZone,
  isSameTimeZone,
} from "../src/components/ui/dateValue";
import { AdminPage } from "../src/features/admin/AdminPage";
import { SummaryRetryConfirmation } from "../src/features/reader/SummaryRetryBatch";
import { FIXTURE_USER, TIME } from "./fixtures/drift";

const EARLY_MORNING_BEIJING_UTC = "2026-12-15T18:30:00Z"; // 北京时间 2026-12-16 02:30

const INITIAL_TIMEZONE: QuotaTimezoneView = {
  timezone: "Asia/Shanghai",
  usage_date: "2026-12-16",
  utc_offset: "+08:00",
  source: "environment",
  env_default_timezone: "Asia/Shanghai",
  updated_at: null,
  updated_by: null,
};

const INITIAL_SHARED: SharedQuotaView = {
  mode: "limited",
  daily_token_quota: 2_000_000,
  used_today: 2_300,
  usage_date: "2026-12-16",
  timezone: "Asia/Shanghai",
  usage_date_utc: "2026-12-15",
  source: "environment",
  env_default_mode: "limited",
  env_default_quota: 2_000_000,
  updated_at: null,
  updated_by: null,
};

beforeEach(() => {
  HTMLElement.prototype.hasPointerCapture = vi.fn(() => false);
  HTMLElement.prototype.setPointerCapture = vi.fn();
  HTMLElement.prototype.releasePointerCapture = vi.fn();
  HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("时区日期与时间格式化工具", () => {
  it("按指定 IANA 时区计算今日日期并处理别名比较与格式化", () => {
    const instant = new Date(EARLY_MORNING_BEIJING_UTC);
    expect(getTodayIsoDateInTimeZone("Asia/Shanghai", instant)).toBe("2026-12-16");
    expect(getTodayIsoDateInTimeZone("UTC", instant)).toBe("2026-12-15");
    expect(getTodayIsoDateInTimeZone("America/New_York", instant)).toBe("2026-12-15");
    expect(getTodayIsoDateInTimeZone("Invalid/Zone", instant)).toBeNull();
    expect(getTodayIsoDateInTimeZone("   ", instant)).toBeNull();

    expect(isSameTimeZone("Asia/Shanghai", "Asia/Shanghai")).toBe(true);
    expect(isSameTimeZone("UTC", "Etc/UTC")).toBe(true);
    expect(isSameTimeZone("Asia/Shanghai", "UTC")).toBe(false);
    expect(isSameTimeZone("America/New_York", "Asia/Shanghai")).toBe(false);
    expect(isSameTimeZone(null, "Asia/Shanghai")).toBe(false);

    expect(formatTimeInTimeZone(null, "Asia/Shanghai")).toBe("—");
    expect(formatTimeInTimeZone(EARLY_MORNING_BEIJING_UTC, "Asia/Shanghai")).toContain("2026/12/16");
    expect(formatTimeInTimeZone(EARLY_MORNING_BEIJING_UTC, "Asia/Shanghai")).toContain("02:30");
    expect(formatTimeInTimeZone(EARLY_MORNING_BEIJING_UTC, "UTC")).toContain("2026/12/15");
    expect(formatTimeInTimeZone(EARLY_MORNING_BEIJING_UTC, "UTC")).toContain("18:30");
  });

  it("DateInput 遵循 today > todayTimeZone > todayFallback > todayMode 优先级且传入 todayTimeZone 时标签为「今天」", async () => {
    const user = userEvent.setup();
    function Harness({
      today,
      todayTimeZone,
      todayFallback,
    }: {
      today?: string;
      todayTimeZone?: string;
      todayFallback?: string;
    }) {
      const [val, setVal] = useState("");
      return (
        <Field label="开始日期">
          {(props) => (
            <DateInput
              {...props}
              today={today}
              todayMode="utc"
              todayTimeZone={todayTimeZone}
              todayFallback={todayFallback}
              calendarLabel="开始日期"
              value={val}
              onValueChange={setVal}
            />
          )}
        </Field>
      );
    }

    // 非法 todayTimeZone 时优雅回退至 todayFallback，且底栏仍为「今天」
    render(<Harness todayTimeZone="Invalid/Zone" todayFallback="2026-12-16" />);
    await user.click(screen.getByRole("button", { name: "选择开始日期" }));
    const dialog = screen.getByRole("dialog", { name: "选择开始日期" });
    const todayBtn = dialog.querySelector<HTMLButtonElement>('button[data-today="true"]')!;
    expect(todayBtn).toHaveAttribute("data-iso", "2026-12-16");
    expect(todayBtn).toHaveAccessibleName("2026年12月16日，今天");
    await user.click(within(dialog).getByRole("button", { name: "今天" }));
    expect(screen.getByLabelText("开始日期")).toHaveValue("2026-12-16");
  });
});

function setupAdminMock(options: {
  initialTz?: QuotaTimezoneView;
  putError?: Response;
} = {}) {
  let currentTz: QuotaTimezoneView = { ...(options.initialTz ?? INITIAL_TIMEZONE) };
  const calls: { method: string; url: string; body?: unknown }[] = [];

  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, url, body });

    if (url.includes("/admin/quota-timezone")) {
      if (method === "GET") return Promise.resolve(Response.json(currentTz));
      if (method === "PUT") {
        if (options.putError) return Promise.resolve(options.putError.clone());
        const req = body as { timezone: string };
        const offsetMap: Record<string, string> = {
          "Asia/Shanghai": "+08:00",
          UTC: "+00:00",
          "Asia/Tokyo": "+09:00",
          "America/New_York": "-05:00",
        };
        currentTz = {
          ...currentTz,
          timezone: req.timezone,
          utc_offset: offsetMap[req.timezone] ?? "+00:00",
          usage_date: req.timezone === "Asia/Shanghai" || req.timezone === "Asia/Tokyo" ? "2026-12-16" : "2026-12-15",
          source: "database",
          updated_at: TIME,
          updated_by: {
            id: FIXTURE_USER.id,
            display_name: FIXTURE_USER.display_name,
            username: FIXTURE_USER.username,
          },
        };
        return Promise.resolve(Response.json(currentTz));
      }
      if (method === "DELETE") {
        currentTz = {
          ...currentTz,
          timezone: currentTz.env_default_timezone,
          utc_offset: "+08:00",
          usage_date: "2026-12-16",
          source: "environment",
          updated_at: null,
          updated_by: null,
        };
        return Promise.resolve(Response.json(currentTz));
      }
    }
    if (url.includes("/admin/shared-quota")) {
      return Promise.resolve(Response.json({
        ...INITIAL_SHARED,
        timezone: currentTz.timezone,
        usage_date: currentTz.usage_date,
      }));
    }
    if (url.includes("/admin/users")) {
      return Promise.resolve(Response.json({
        items: [FIXTURE_USER],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      }));
    }
    if (url.includes("/admin/llm-usage")) {
      const page: UsagePage = {
        timezone: currentTz.timezone,
        usage_date: currentTz.usage_date,
        summary: { total_tokens: 2300, prompt_tokens: 1500, completion_tokens: 800, calls: 1, errors: 0, quota_blocked: 0 },
        groups: [
          {
            day: currentTz.usage_date,
            billed_scope: "system_shared",
            user_id: null,
            task_type: "enrich",
            model_tier: "light",
            prompt_tokens: 1500,
            completion_tokens: 800,
            total_tokens: 2300,
            calls: 1,
            errors: 0,
            quota_blocked: 0,
          },
        ],
        items: [
          {
            id: "usage-1",
            provider_id: null,
            embedding_provider_id: null,
            user_id: null,
            billed_scope: "system_shared",
            task_type: "enrich",
            model_tier: "light",
            model_name: "fixture-light",
            source_id: null,
            prompt_tokens: 1500,
            completion_tokens: 800,
            total_tokens: 2300,
            status: "ok",
            latency_ms: 210,
            created_at: EARLY_MORNING_BEIJING_UTC,
          },
        ],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      };
      return Promise.resolve(Response.json(page));
    }
    return Promise.resolve(Response.json([]));
  }));

  return { calls };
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

describe("配额与审计时区卡片、审计页对齐与全站文案统一", () => {
  it("快捷选择不自动保存、手动保存、恢复默认时区二次确认回焦，且用户编辑器动态展示实例时区", async () => {
    const { calls } = setupAdminMock();
    const user = userEvent.setup();
    mountAdmin("/admin");

    const heading = await screen.findByRole("heading", { level: 3, name: "配额与审计时区" });
    const card = heading.closest(".quota-timezone-card") as HTMLElement;
    expect(await within(card).findByText("环境变量默认")).toBeVisible();
    expect(within(card).getByText("2026-12-16")).toBeVisible();
    expect(within(card).queryByRole("button", { name: "恢复默认时区" })).toBeNull();

    // 点击快捷项仅填充草稿、不自动保存
    const tokyoPreset = within(card).getByRole("button", { name: /Asia\/Tokyo/ });
    await user.click(tokyoPreset);
    expect(tokyoPreset).toHaveAttribute("aria-pressed", "true");
    expect(within(card).getByLabelText(/IANA 时区名称/)).toHaveValue("Asia/Tokyo");
    expect(calls.filter((c) => c.url.includes("/quota-timezone") && c.method === "PUT")).toHaveLength(0);

    // 点击「保存时区」后落库并刷新来源与操作人
    const saveButton = within(card).getByRole("button", { name: "保存时区" });
    await user.click(saveButton);
    expect(await within(card).findByText("页面自定义")).toBeVisible();
    expect(within(card).getByText(/值班编辑（@fixture-editor）/)).toBeVisible();
    expect(calls.find((c) => c.url.includes("/quota-timezone") && c.method === "PUT")?.body).toEqual({
      timezone: "Asia/Tokyo",
    });

    // 打开编辑用户抽屉，日配额帮助文案动态展示当前实例时区（Asia/Tokyo），无硬编码 UTC
    await user.click(screen.getAllByRole("button", { name: /编辑 值班编辑/ })[0]);
    const drawer = await screen.findByRole("dialog", { name: "编辑用户" });
    expect(within(drawer).getByText("按当前实例时区（Asia/Tokyo）自然日计算。0 表示不限。")).toBeVisible();
    await user.click(within(drawer).getByRole("button", { name: "取消" }));

    // 恢复默认时区：danger-ghost 按钮 + 二次确认，取消回焦重置按钮，确认回焦保存时区按钮
    const resetButton = within(card).getByRole("button", { name: "恢复默认时区" });
    expect(resetButton).toHaveAttribute("data-variant", "danger-ghost");
    await user.click(resetButton);
    const resetDialog = await screen.findByRole("dialog", { name: "恢复环境变量默认时区？" });
    const cancelBtn = within(resetDialog).getByRole("button", { name: "取消" });
    expect(cancelBtn).toHaveFocus();
    expect(within(resetDialog).getByText(/Asia\/Shanghai/)).toBeVisible();
    await user.click(cancelBtn);
    expect(resetButton).toHaveFocus();
    expect(calls.filter((c) => c.url.includes("/quota-timezone") && c.method === "DELETE")).toHaveLength(0);

    await user.click(resetButton);
    const resetDialog2 = await screen.findByRole("dialog", { name: "恢复环境变量默认时区？" });
    await user.click(within(resetDialog2).getByRole("button", { name: "确认恢复默认时区" }));
    await waitFor(() => expect(within(card).queryByRole("button", { name: "恢复默认时区" })).toBeNull());
    expect(saveButton).toHaveFocus();
  });

  it("操作人已删除回退「已删除账号」，服务端 422 非法时区正确回显字段错误", async () => {
    setupAdminMock({
      initialTz: {
        ...INITIAL_TIMEZONE,
        timezone: "America/New_York",
        utc_offset: "-05:00",
        usage_date: "2026-12-15",
        source: "database",
        updated_at: TIME,
        updated_by: null,
      },
      putError: Response.json(
        {
          error: {
            code: "VALIDATION_ERROR",
            message: "请输入标准 IANA 地理时区名称或 UTC。",
            details: { fields: { timezone: "不支持纯偏移或时区缩写。" } },
          },
        },
        { status: 422 },
      ),
    });
    const user = userEvent.setup();
    mountAdmin("/admin");

    const heading = await screen.findByRole("heading", { level: 3, name: "配额与审计时区" });
    const card = heading.closest(".quota-timezone-card") as HTMLElement;
    expect(await within(card).findByText(/已删除账号/)).toBeVisible();

    const input = within(card).getByLabelText(/IANA 时区名称/);
    await user.clear(input);
    await user.type(input, "UTC+8");
    await user.click(within(card).getByRole("button", { name: "保存时区" }));

    expect(await within(card).findByRole("alert")).toHaveTextContent("请输入标准 IANA 地理时区名称或 UTC。");
    expect(within(card).getByText("不支持纯偏移或时区缩写。")).toBeVisible();
    expect(input).toHaveAttribute("aria-invalid", "true");
  });

  it("审计页按实例时区渲染明细时间与表头，支持「调整统计时区」跳转回焦，补跑弹窗无硬编码 UTC", async () => {
    setupAdminMock();
    const user = userEvent.setup();
    const { router } = mountAdmin("/admin?tab=llm-usage");

    expect(await screen.findByText(/按实例时区（Asia\/Shanghai）查看模型用量与配额拦截/)).toBeVisible();
    expect(screen.getByRole("columnheader", { name: "时间（Asia/Shanghai）" })).toBeVisible();
    const timeEl = document.querySelector("td.usage-time time")!;
    expect(timeEl).toHaveAttribute("datetime", EARLY_MORNING_BEIJING_UTC);
    expect(timeEl.textContent).toContain("2026/12/16");
    expect(timeEl.textContent).toContain("02:30");

    // 筛选共享加工后验证新文案不含硬编码 UTC
    await user.click(screen.getByRole("combobox", { name: "计费归属" }));
    await user.click(await screen.findByRole("option", { name: "共享加工" }));
    await user.click(screen.getByRole("button", { name: "应用" }));
    const bar = await screen.findByRole("region", { name: "当前共享加工日配额" });
    expect(bar).toHaveTextContent("今日共享已用（2026-12-16 · Asia/Shanghai）");

    // 点击「调整统计时区」跳转回「用户与日配额」并聚焦 #quota-timezone-title
    await user.click(screen.getByRole("button", { name: "调整统计时区" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    const title = await screen.findByRole("heading", { level: 3, name: "配额与审计时区" });
    expect(title).toHaveFocus();

    // 补跑弹窗使用中性「实例当日配额」而非 UTC
    const retryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={retryClient}>
        <SummaryRetryConfirmation
          selection={[{ article_id: "art-1", failure_version: "v1", billed_scope: "user" }]}
          close={() => {}}
          submitted={() => {}}
          focusOnClose={() => null}
        />
      </QueryClientProvider>,
    );
    expect(screen.getByText(/按实际执行时的实例当日配额核算/)).toBeVisible();
  });
});
