import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { QuotaTimezoneView, SharedQuotaView } from "../src/api/ai";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { AdminPage } from "../src/features/admin/AdminPage";
import { FIXTURE_USER, TIME } from "./fixtures/drift";

const ENV_LIMITED: SharedQuotaView = {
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
};

const DEFAULT_TIMEZONE: QuotaTimezoneView = {
  timezone: "Asia/Shanghai",
  usage_date: "2026-12-16",
  utc_offset: "+08:00",
  source: "environment",
  env_default_timezone: "Asia/Shanghai",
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
  vi.unstubAllGlobals();
});

function setupMock(initial: SharedQuotaView = ENV_LIMITED, options: { putError?: Response } = {}) {
  let current: SharedQuotaView = { ...initial };
  const calls: { method: string; url: string; body?: unknown }[] = [];

  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, init) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, url, body });

    if (url.includes("/admin/users")) {
      return Promise.resolve(Response.json({
        items: [FIXTURE_USER],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      }));
    }
    if (url.includes("/admin/quota-timezone")) {
      return Promise.resolve(Response.json(DEFAULT_TIMEZONE));
    }
    if (url.includes("/admin/llm-usage")) {
      return Promise.resolve(Response.json({
        summary: { total_tokens: 12_450, prompt_tokens: 8_000, completion_tokens: 4_450, calls: 6, errors: 0, quota_blocked: 0 },
        groups: [],
        items: [],
        timezone: current.timezone,
        usage_date: current.usage_date,
        total: 0,
        page: 1,
        page_size: 20,
        has_next: false,
      }));
    }
    if (url.includes("/admin/shared-quota")) {
      if (method === "GET") return Promise.resolve(Response.json(current));
      if (method === "PUT") {
        if (options.putError) return Promise.resolve(options.putError.clone());
        const req = body as { mode: SharedQuotaView["mode"]; daily_token_quota: number | null };
        current = {
          ...current,
          mode: req.mode,
          daily_token_quota: req.mode === "disabled" ? 0 : req.mode === "unlimited" ? null : req.daily_token_quota,
          source: "database",
          updated_at: TIME,
          updated_by: {
            id: FIXTURE_USER.id,
            display_name: FIXTURE_USER.display_name,
            username: FIXTURE_USER.username,
          },
        };
        return Promise.resolve(Response.json(current));
      }
      if (method === "DELETE") {
        current = {
          ...current,
          mode: current.env_default_mode,
          daily_token_quota: current.env_default_quota,
          source: "environment",
          updated_at: null,
          updated_by: null,
        };
        return Promise.resolve(Response.json(current));
      }
    }
    return Promise.resolve(Response.json([]));
  }));

  return { calls, getCurrent: () => current };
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

describe("共享加工日配额卡片与审计联动", () => {
  it("展示环境变量默认态、实时拦截 0 与非法输入，并支持保存限额、不限、暂停确认与恢复默认", async () => {
    const { calls } = setupMock(ENV_LIMITED);
    const user = userEvent.setup();
    mountAdmin("/admin");

    const heading = await screen.findByRole("heading", { level: 3, name: "共享加工日配额" });
    expect(heading).toBeVisible();
    const card = heading.closest(".shared-quota-card") as HTMLElement;
    expect(await within(card).findByText("12,450 / 2,000,000 Token")).toHaveClass("number");
    expect(within(card).getByText("环境变量默认")).toBeVisible();
    expect(within(card).getByText(/按当前实例时区（Asia\/Shanghai）每日 00:00 重置/)).toBeVisible();
    expect(within(card).queryByRole("button", { name: "恢复环境变量默认" })).toBeNull();

    // 实时拦截 0、负数、小数、超大数与空输入，且不发 PUT 请求
    const input = screen.getByRole("textbox", { name: /每日共享加工上限/ });
    for (const [bad, pattern] of [
      ["0", /禁止输入 0；如需不限或暂停请切换上方模式/],
      ["-100", /不支持负数、小数或非数字字符/],
      ["12.5", /不支持负数、小数或非数字字符/],
      ["9007199254740992", /9007199254740991/],
    ] as const) {
      await user.clear(input);
      await user.type(input, bad);
      expect(screen.getByText(pattern)).toBeVisible();
    }
    await user.click(screen.getByRole("button", { name: "保存配置" }));
    expect(calls.filter((call) => call.method === "PUT")).toHaveLength(0);

    // 输入合法正整数并保存
    await user.clear(input);
    await user.type(input, "500000");
    await user.click(screen.getByRole("button", { name: "保存配置" }));
    expect(await within(card).findByText("12,450 / 500,000 Token")).toBeVisible();
    expect(within(card).getByText("页面自定义")).toBeVisible();
    expect(within(card).getByText(/值班编辑（@fixture-editor）/)).toBeVisible();
    expect(calls.find((call) => call.method === "PUT")?.body).toEqual({
      mode: "limited",
      daily_token_quota: 500_000,
    });

    // 切换单选至不限模式不自动保存，显式点击保存后生效
    await user.click(screen.getByRole("radio", { name: /不限/ }));
    expect(calls.filter((call) => call.method === "PUT")).toHaveLength(1);
    expect(screen.getByText(/原生 CLI 每日调用次数上限/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "保存配置" }));
    expect(await screen.findByText("12,450 / 不限")).toBeVisible();
    expect(calls.filter((call) => call.method === "PUT")[1]?.body).toEqual({
      mode: "unlimited",
      daily_token_quota: null,
    });

    // 从非暂停切至暂停：先弹确认框并默认聚焦「继续调整」，取消不发请求，确认后生效
    await user.click(screen.getByRole("radio", { name: /暂停共享加工/ }));
    const saveButton = screen.getByRole("button", { name: "保存配置" });
    await user.click(saveButton);
    const pauseDialog = await screen.findByRole("dialog", { name: "确认暂停共享加工？" });
    const keepAdjusting = within(pauseDialog).getByRole("button", { name: "继续调整" });
    expect(keepAdjusting).toHaveFocus();
    await user.click(keepAdjusting);
    expect(screen.queryByRole("dialog", { name: "确认暂停共享加工？" })).toBeNull();
    expect(saveButton).toHaveFocus();
    expect(calls.filter((call) => call.method === "PUT")).toHaveLength(2);

    await user.click(saveButton);
    const pauseDialog2 = await screen.findByRole("dialog", { name: "确认暂停共享加工？" });
    await user.click(within(pauseDialog2).getByRole("button", { name: "确认暂停" }));
    expect(await screen.findByText("12,450 / 已暂停（0）")).toBeVisible();
    expect(calls.filter((call) => call.method === "PUT")[2]?.body).toEqual({
      mode: "disabled",
      daily_token_quota: 0,
    });

    // 恢复环境变量默认：danger-ghost 按钮、确认框明示目标值并默认聚焦「取消」，确认后回焦卡片内按钮
    const resetButton = screen.getByRole("button", { name: "恢复环境变量默认" });
    expect(resetButton).toHaveAttribute("data-variant", "danger-ghost");
    await user.click(resetButton);
    const resetDialog = await screen.findByRole("dialog", { name: "恢复环境变量默认？" });
    expect(within(resetDialog).getByText(/2,000,000 Token/)).toBeVisible();
    const cancelReset = within(resetDialog).getByRole("button", { name: "取消" });
    expect(cancelReset).toHaveFocus();
    await user.click(cancelReset);
    expect(resetButton).toHaveFocus();
    expect(calls.filter((call) => call.method === "DELETE")).toHaveLength(0);

    await user.click(resetButton);
    const resetDialog2 = await screen.findByRole("dialog", { name: "恢复环境变量默认？" });
    await user.click(within(resetDialog2).getByRole("button", { name: "确认恢复默认" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "恢复环境变量默认" })).toBeNull());
    expect(screen.getByText("12,450 / 2,000,000 Token")).toBeVisible();
    expect(screen.getByRole("button", { name: "保存配置" })).toHaveFocus();
  });

  it("操作人账号已删除时优雅显示「已删除账号」并正确显示接近上限与已用尽徽标", async () => {
    setupMock({
      ...ENV_LIMITED,
      source: "database",
      daily_token_quota: 100_000,
      used_today: 85_000,
      updated_at: TIME,
      updated_by: null,
    });
    mountAdmin("/admin");
    expect(await screen.findByText("接近上限")).toBeVisible();
    expect(screen.getByText(/已删除账号/)).toBeVisible();
  });

  it("保存返回服务端 422 字段错误时回显表单与字段错误", async () => {
    setupMock(ENV_LIMITED, {
      putError: Response.json(
        {
          error: {
            code: "VALIDATION_ERROR",
            message: "请检查输入后重试。",
            details: { fields: { daily_token_quota: "服务端校验失败提示" } },
          },
        },
        { status: 422 },
      ),
    });
    const user = userEvent.setup();
    mountAdmin("/admin");
    expect(await screen.findByRole("heading", { level: 3, name: "共享加工日配额" })).toBeVisible();
    await user.click(await screen.findByRole("button", { name: "保存配置" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("请检查输入后重试。");
    expect(screen.getByText("服务端校验失败提示")).toBeVisible();
  });

  it("Token 用量审计筛选共享加工时展示轻量只读条并可一键跳转聚焦共享配额标题", async () => {
    setupMock({
      ...ENV_LIMITED,
      source: "database",
      daily_token_quota: 100_000,
      used_today: 100_000,
      updated_at: TIME,
      updated_by: {
        id: FIXTURE_USER.id,
        display_name: FIXTURE_USER.display_name,
        username: FIXTURE_USER.username,
      },
    });
    const user = userEvent.setup();
    const { router } = mountAdmin("/admin?tab=llm-usage");

    expect(await screen.findByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
    // 默认「全部归属」时不渲染共享配额提示条
    expect(screen.queryByRole("region", { name: "当前共享加工日配额" })).toBeNull();

    // 筛选「共享加工」并应用
    await user.click(screen.getByRole("combobox", { name: "计费归属" }));
    await user.click(await screen.findByRole("option", { name: "共享加工" }));
    await user.click(screen.getByRole("button", { name: "应用" }));

    const bar = await screen.findByRole("region", { name: "当前共享加工日配额" });
    expect(within(bar).getByText("已用尽")).toBeVisible();
    expect(within(bar).getByText("100,000 / 100,000 Token")).toBeVisible();
    expect(within(bar).getByText(/页面自定义/)).toBeVisible();
    // 审计页仅只读，不放编辑表单
    expect(within(bar).queryByRole("radio")).toBeNull();

    // 点击「调整共享配额」跳转回用户与日配额并聚焦 #shared-quota-title
    await user.click(within(bar).getByRole("button", { name: "调整共享配额" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    const title = await screen.findByRole("heading", { level: 3, name: "共享加工日配额" });
    expect(title).toHaveFocus();
  });
});
