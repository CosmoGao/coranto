import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Article, ArticleFilters } from "../src/api/reader";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { DateInput, Field } from "../src/components/ui/Fields";
import {
  addDaysClamped,
  addMonthsClamped,
  buildCalendarMonth,
  getTodayIsoDate,
  INVALID_DATE_MESSAGE,
  INVALID_RANGE_MESSAGE,
  ISO_DATE_FORMAT_HINT,
  parseIsoDate,
  validateDateInput,
  validateDateRange,
} from "../src/components/ui/dateValue";
import { LLMUsage } from "../src/features/admin/LLMUsage";
import { ArticleSelection } from "../src/features/reports/ArticleSelection";
import { BasketProvider } from "../src/features/reports/Basket";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
  HTMLElement.prototype.hasPointerCapture = vi.fn(() => false);
  HTMLElement.prototype.setPointerCapture = vi.fn();
  HTMLElement.prototype.releasePointerCapture = vi.fn();
  HTMLElement.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("dateValue 纯公历日期工具", () => {
  it("严格校验合法与非法公历 YYYY-MM-DD（含闰年与 0001–9999 边界）", () => {
    expect(ISO_DATE_FORMAT_HINT).toBe("YYYY-MM-DD");
    expect(parseIsoDate("2026-12-15")).toEqual({ year: 2026, month: 12, day: 15 });
    expect(parseIsoDate("  2024-02-29  ")).toEqual({ year: 2024, month: 2, day: 29 });
    expect(parseIsoDate("2000-02-29")).toEqual({ year: 2000, month: 2, day: 29 });
    expect(parseIsoDate("0001-01-01")).toEqual({ year: 1, month: 1, day: 1 });
    expect(parseIsoDate("0050-03-04")).toEqual({ year: 50, month: 3, day: 4 });
    expect(parseIsoDate("9999-12-31")).toEqual({ year: 9999, month: 12, day: 31 });

    for (const invalid of [
      "",
      "   ",
      "2026-02-30",
      "2026-02-29",
      "1900-02-29",
      "2026-04-31",
      "2026-13-01",
      "2026-00-01",
      "0000-01-01",
      "10000-01-01",
      "2026-1-1",
      "2026/12/15",
      "not-a-date",
    ]) {
      expect(parseIsoDate(invalid), invalid).toBeNull();
    }
  });

  it("按 UTC 与本地模式分别计算今日日期", () => {
    const instant = new Date("2026-12-15T18:30:00Z");
    expect(getTodayIsoDate("utc", instant)).toBe("2026-12-15");
    const expectedLocal = `${String(instant.getFullYear()).padStart(4, "0")}-${String(instant.getMonth() + 1).padStart(2, "0")}-${String(instant.getDate()).padStart(2, "0")}`;
    expect(getTodayIsoDate("local", instant)).toBe(expectedLocal);
  });

  it("生成 6×7 周一至周日月历并规避 0001–0099 两位数年份陷阱与 9999 越界", () => {
    const dec2026 = buildCalendarMonth(2026, 12);
    expect(dec2026).toHaveLength(42);
    expect(dec2026[0]).toMatchObject({ iso: "2026-11-30", inCurrentMonth: false, outOfRange: false });
    expect(dec2026[1]).toMatchObject({ iso: "2026-12-01", inCurrentMonth: true, outOfRange: false });
    expect(dec2026[31]).toMatchObject({ iso: "2026-12-31", inCurrentMonth: true, outOfRange: false });

    const jan0001 = buildCalendarMonth(1, 1);
    expect(jan0001).toHaveLength(42);
    expect(jan0001[0]).toMatchObject({ iso: "0001-01-01", year: 1, month: 1, day: 1, inCurrentMonth: true, outOfRange: false });
    expect(jan0001.every((cell) => cell.year === 1)).toBe(true);

    const mar0050 = buildCalendarMonth(50, 3);
    expect(mar0050.some((cell) => cell.iso === "0050-03-15" && cell.year === 50 && cell.inCurrentMonth)).toBe(true);

    const dec9999 = buildCalendarMonth(9999, 12);
    expect(dec9999).toHaveLength(42);
    expect(dec9999.some((cell) => cell.iso === "9999-12-31" && cell.inCurrentMonth && !cell.outOfRange)).toBe(true);
    const outCells = dec9999.filter((cell) => cell.outOfRange);
    expect(outCells.length).toBeGreaterThan(0);
    expect(outCells.every((cell) => cell.year === 10000 && !cell.inCurrentMonth)).toBe(true);
  });

  it("日期加减与翻月正确钳位在 0001-01-01 ~ 9999-12-31 及目标月天数内", () => {
    expect(addDaysClamped({ year: 1, month: 1, day: 1 }, -1)).toEqual({ year: 1, month: 1, day: 1 });
    expect(addDaysClamped({ year: 9999, month: 12, day: 31 }, 1)).toEqual({ year: 9999, month: 12, day: 31 });
    expect(addMonthsClamped({ year: 2024, month: 1, day: 31 }, 1)).toEqual({ year: 2024, month: 2, day: 29 });
    expect(addMonthsClamped({ year: 2025, month: 1, day: 31 }, 1)).toEqual({ year: 2025, month: 2, day: 28 });
    expect(addMonthsClamped({ year: 2024, month: 2, day: 29 }, 12)).toEqual({ year: 2025, month: 2, day: 28 });
    expect(addMonthsClamped({ year: 1, month: 1, day: 15 }, -1)).toEqual({ year: 1, month: 1, day: 15 });
    expect(addMonthsClamped({ year: 9999, month: 12, day: 15 }, 1)).toEqual({ year: 9999, month: 12, day: 15 });
  });

  it("单字段与起止区间校验遵守优先级与统一文案", () => {
    expect(validateDateInput("")).toBe("");
    expect(validateDateInput("   ")).toBe("");
    expect(validateDateInput("2026-12-15")).toBe("");
    expect(validateDateInput("2026-02-30")).toBe(INVALID_DATE_MESSAGE);

    expect(validateDateRange("", "")).toEqual({ startError: "", endError: "" });
    expect(validateDateRange("2026-12-15", "")).toEqual({ startError: "", endError: "" });
    expect(validateDateRange("", "2026-12-15")).toEqual({ startError: "", endError: "" });
    expect(validateDateRange(" 2026-12-15 ", "2026-12-15")).toEqual({ startError: "", endError: "" });
    expect(validateDateRange("2026-02-30", "2026-13-01")).toEqual({
      startError: INVALID_DATE_MESSAGE,
      endError: INVALID_DATE_MESSAGE,
    });
    expect(validateDateRange("2026-12-20", "2026-12-10")).toEqual({
      startError: "",
      endError: INVALID_RANGE_MESSAGE,
    });
  });
});

function ControlledDateInput({
  initial = "",
  label = "开始日期",
  todayMode = "local",
  today = "2026-12-15",
  onBlur,
}: {
  initial?: string;
  label?: string;
  todayMode?: "local" | "utc";
  today?: string;
  onBlur?: () => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <div>
      <Field label={label}>
        {(props) => (
          <DateInput
            {...props}
            todayMode={todayMode}
            today={today}
            calendarLabel={label}
            value={value}
            onValueChange={setValue}
            onBlur={onBlur}
          />
        )}
      </Field>
      <button type="button">外部焦点</button>
    </div>
  );
}

describe("DateInput 共享受控组件", () => {
  it("渲染原生文本输入框、无 type=date、无 label 碰撞、并支持日历点选/快捷选/清除", async () => {
    const user = userEvent.setup();
    const onBlur = vi.fn();
    const { container } = render(<ControlledDateInput label="开始日期（UTC）" todayMode="utc" today="2026-12-15" onBlur={onBlur} />);

    expect(container.querySelector('input[type="date"]')).toBeNull();
    const input = screen.getByLabelText("开始日期（UTC）");
    expect(input).toHaveAttribute("type", "text");
    expect(input).toHaveAttribute("placeholder", "YYYY-MM-DD");
    expect(input).toHaveAttribute("maxlength", "32");

    // 输入非法草稿后点击自身日历触发按钮，不触发外部失焦校验
    await user.type(input, "2026-02-30");
    const trigger = screen.getByRole("button", { name: "选择开始日期（UTC）" });
    await user.click(trigger);
    expect(onBlur).not.toHaveBeenCalled();

    const dialog = screen.getByRole("dialog", { name: "选择开始日期（UTC）" });
    expect(dialog).toBeVisible();
    expect(within(dialog).getByText("2026 年 12 月")).toBeVisible();

    // 非法草稿打开时仍可一键清除，且默认聚焦 today（2026-12-15）
    const todayBtn = dialog.querySelector<HTMLButtonElement>('button[data-iso="2026-12-15"]')!;
    expect(todayBtn).toHaveFocus();
    expect(todayBtn).toHaveAttribute("aria-current", "date");
    expect(todayBtn).not.toHaveAttribute("aria-label");
    expect(todayBtn).toHaveAccessibleName("2026年12月15日，UTC 今天");

    const clearBtn = within(dialog).getByRole("button", { name: "清除" });
    expect(clearBtn).toBeEnabled();
    await user.click(clearBtn);
    expect(input).toHaveValue("");
    expect(screen.queryByRole("dialog")).toBeNull();

    // 空态重新打开：「清除」禁用；点击「今天（UTC）」选中 2026-12-15
    await user.click(trigger);
    const reopened = screen.getByRole("dialog", { name: "选择开始日期（UTC）" });
    expect(within(reopened).getByRole("button", { name: "清除" })).toBeDisabled();
    await user.click(within(reopened).getByRole("button", { name: "今天（UTC）" }));
    expect(input).toHaveValue("2026-12-15");
  });

  it("支持顶栏翻月/翻年不抢焦点、边界禁用、网格完整键盘导航与 Escape 回焦", async () => {
    const user = userEvent.setup();
    render(<ControlledDateInput initial="2026-12-15" today="2026-12-15" />);
    const trigger = screen.getByRole("button", { name: "选择开始日期" });

    // ArrowDown 在触发按钮上可打开弹层并聚焦当前选中日期
    trigger.focus();
    await user.keyboard("{ArrowDown}");
    const dialog = screen.getByRole("dialog", { name: "选择开始日期" });
    const dec15 = dialog.querySelector<HTMLButtonElement>('button[data-iso="2026-12-15"]')!;
    expect(dec15).toHaveFocus();
    expect(dec15).toHaveAttribute("aria-pressed", "true");
    expect(dec15.closest("td")).toHaveAttribute("aria-selected", "true");

    // 网格方向键 / Home / End / PageDown / Shift+PageDown 导航
    await user.keyboard("{ArrowRight}");
    expect(dialog.querySelector('button[data-iso="2026-12-16"]')).toHaveFocus();
    await user.keyboard("{Home}");
    expect(dialog.querySelector('button[data-iso="2026-12-14"]')).toHaveFocus();
    await user.keyboard("{End}");
    expect(dialog.querySelector('button[data-iso="2026-12-20"]')).toHaveFocus();
    await user.keyboard("{PageDown}");
    expect(within(dialog).getByText("2027 年 1 月")).toBeVisible();
    expect(dialog.querySelector('button[data-iso="2027-01-20"]')).toHaveFocus();
    await user.keyboard("{Shift>}{PageDown}{/Shift}");
    expect(within(dialog).getByText("2028 年 1 月")).toBeVisible();
    expect(dialog.querySelector('button[data-iso="2028-01-20"]')).toHaveFocus();

    // 顶栏点击切月/切年按钮保持焦点在按钮上，不拉入网格
    const prevMonth = within(dialog).getByRole("button", { name: "上个月" });
    await user.click(prevMonth);
    expect(within(dialog).getByText("2027 年 12 月")).toBeVisible();
    expect(prevMonth).toHaveFocus();

    // Escape 关闭弹层不改值并回焦触发按钮
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText("开始日期")).toHaveValue("2026-12-15");
    expect(trigger).toHaveFocus();

    // 重新打开并用方向键 + Enter 确认日期
    await user.keyboard("{Enter}");
    const dialog2 = screen.getByRole("dialog", { name: "选择开始日期" });
    expect(dialog2.querySelector('button[data-iso="2026-12-15"]')).toHaveFocus();
    await user.keyboard("{ArrowDown}{Enter}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText("开始日期")).toHaveValue("2026-12-22");
    expect(trigger).toHaveFocus();
  });

  it("在 0001-01 与 9999-12 边界禁用越界翻页按钮与 10000 年邻格", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<ControlledDateInput initial="0001-01-01" today="2026-12-15" />);
    await user.click(screen.getByRole("button", { name: "选择开始日期" }));
    const minDialog = screen.getByRole("dialog", { name: "选择开始日期" });
    expect(within(minDialog).getByText("1 年 1 月")).toBeVisible();
    expect(within(minDialog).getByRole("button", { name: "上一年" })).toBeDisabled();
    expect(within(minDialog).getByRole("button", { name: "上个月" })).toBeDisabled();
    await user.keyboard("{Escape}");

    rerender(<ControlledDateInput key="max" initial="9999-12-31" today="2026-12-15" />);
    await user.click(screen.getByRole("button", { name: "选择开始日期" }));
    const maxDialog = screen.getByRole("dialog", { name: "选择开始日期" });
    expect(within(maxDialog).getByText("9999 年 12 月")).toBeVisible();
    expect(within(maxDialog).getByRole("button", { name: "下个月" })).toBeDisabled();
    expect(within(maxDialog).getByRole("button", { name: "下一年" })).toBeDisabled();
    expect(maxDialog.querySelector('button[data-iso="10000-01-01"]')).toBeDisabled();
  });
});

function renderWithQuery(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <FeedbackProvider>{ui}</FeedbackProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("LLMUsage 日期输入集成与校验", () => {
  it("清零 type=date、失焦/提交严格拦截非法日期与逆序、统一报错文案并保持查询契约", async () => {
    const user = userEvent.setup();
    const usageRequests: string[] = [];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url.includes("/admin/users")) {
        return Promise.resolve(Response.json({ items: [FIXTURE_USER], total: 1, page: 1, page_size: 100, has_next: false }));
      }
      if (url.includes("/admin/llm-usage")) {
        usageRequests.push(url);
        return Promise.resolve(Response.json({
          summary: { total_tokens: 100, prompt_tokens: 60, completion_tokens: 40, calls: 1, errors: 0, quota_blocked: 0 },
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
      return Promise.resolve(Response.json([]));
    }));

    const { container } = renderWithQuery(<LLMUsage userId={FIXTURE_USER.id} />);
    await waitFor(() => expect(usageRequests).toHaveLength(1));

    expect(container.querySelector('input[type="date"]')).toBeNull();
    const startInput = screen.getByLabelText("开始日期");
    const endInput = screen.getByLabelText("结束日期");
    expect(startInput).toHaveAttribute("placeholder", "YYYY-MM-DD");
    expect(endInput).toHaveAttribute("placeholder", "YYYY-MM-DD");

    // 1. 双字段非法提交：阻断请求、保留输入、聚焦首个错误字段（开始日期）
    await user.type(startInput, "2026-02-30");
    await user.type(endInput, "10000-01-01");
    await user.click(screen.getByRole("button", { name: "应用" }));
    expect(usageRequests).toHaveLength(1);
    expect(screen.getAllByText(INVALID_DATE_MESSAGE)).toHaveLength(2);
    expect(startInput).toHaveAttribute("aria-invalid", "true");
    expect(endInput).toHaveAttribute("aria-invalid", "true");
    expect(startInput).toHaveValue("2026-02-30");
    expect(endInput).toHaveValue("10000-01-01");
    expect(startInput).toHaveFocus();

    // 2. 点击「重置」跳过失焦报错并清空值与错误
    await user.click(screen.getByRole("button", { name: "重置" }));
    expect(startInput).toHaveValue("");
    expect(endInput).toHaveValue("");
    expect(screen.queryByText(INVALID_DATE_MESSAGE)).toBeNull();

    // 3. 起止逆序：统一文案「开始日期须早于或等于结束日期。」并聚焦结束日期
    await user.type(startInput, " 2026-12-20 ");
    await user.click(endInput);
    expect(startInput).toHaveValue("2026-12-20");
    await user.type(endInput, "2026-12-10");
    await user.click(screen.getByRole("button", { name: "应用" }));
    expect(screen.getByText(INVALID_RANGE_MESSAGE)).toBeVisible();
    expect(endInput).toHaveAttribute("aria-invalid", "true");
    expect(endInput).toHaveFocus();

    // 4. 修正结束日期清除区间报错，提交发送 YYYY-MM-DD 参数
    await user.clear(endInput);
    expect(screen.queryByText(INVALID_RANGE_MESSAGE)).toBeNull();
    await user.type(endInput, "2026-12-22");
    await user.click(screen.getByRole("button", { name: "应用" }));
    await waitFor(() => {
      expect(usageRequests.some((url) => url.includes("date_from=2026-12-20") && url.includes("date_to=2026-12-22"))).toBe(true);
    });
  });
});

describe("ArticleSelection 自定义日期集成与校验", () => {
  const sampleArticle: Article = {
    id: "019abc80-0000-7000-8000-000000000001",
    source_id: SOURCE_ID,
    source_title: FIXTURE_SOURCE.title,
    title: "Sample",
    title_translated: "样例文章",
    one_liner: "摘要",
    importance_score: 4,
    published_at: TIME,
    fetched_at: TIME,
    tags: [],
    state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
  };

  function SelectionHarness({ onApply }: { onApply: (filters: ArticleFilters) => void }) {
    const [filters, setFilters] = useState<ArticleFilters>({});
    return (
      <BasketProvider userId={FIXTURE_USER.id}>
        <ArticleSelection
          user={FIXTURE_USER}
          filters={filters}
          setFilters={(next) => {
            onApply(next);
            setFilters(next);
          }}
        />
      </BasketProvider>
    );
  }

  function mockSelectionFetch() {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url.includes("/basket")) return Promise.resolve(Response.json({ items: [], limit: 200 }));
      if (url.includes("/tags")) return Promise.resolve(Response.json([]));
      if (url.includes("/sources")) {
        return Promise.resolve(Response.json({ items: [FIXTURE_SOURCE], total: 1, page: 1, page_size: 100, has_next: false }));
      }
      if (url.includes("/articles")) {
        return Promise.resolve(Response.json({ items: [sampleArticle], total: 1, page: 1, page_size: 20, has_next: false }));
      }
      return Promise.resolve(Response.json({}));
    }));
  }

  it("自定义日期清零 type=date、校验非法日期与首错聚焦、并在合法提交时保留本地边界 ISO 契约", async () => {
    const user = userEvent.setup();
    const applied: ArticleFilters[] = [];
    mockSelectionFetch();

    const { container } = renderWithQuery(<SelectionHarness onApply={(next) => applied.push(next)} />);
    await screen.findByRole("link", { name: "样例文章" });

    // 展开高级筛选并切换到自定义日期
    await user.click(screen.getByRole("button", { name: /^高级筛选/ }));
    await user.click(screen.getByRole("combobox", { name: "日期范围" }));
    await user.click(screen.getByRole("option", { name: "自定义日期" }));

    expect(container.querySelector('input[type="date"]')).toBeNull();
    const startInput = screen.getByLabelText("开始日期");
    const endInput = screen.getByLabelText("结束日期");
    expect(startInput).toHaveAttribute("placeholder", "YYYY-MM-DD");
    expect(endInput).toHaveAttribute("placeholder", "YYYY-MM-DD");

    // 失焦校验非法日期
    await user.click(startInput);
    await user.paste("not-a-date");
    await user.click(endInput);
    expect(screen.getByText(INVALID_DATE_MESSAGE)).toBeVisible();
    expect(startInput).toHaveAttribute("aria-invalid", "true");

    // 提交时阻止请求并聚焦首个错误字段
    await user.click(screen.getByRole("button", { name: "应用筛选" }));
    expect(applied).toHaveLength(0);
    expect(startInput).toHaveFocus();

    // 修正后合法提交，验证按本地边界转 ISO 时间戳
    await user.clear(startInput);
    await user.paste("2026-12-10");
    await user.click(endInput);
    await user.paste("2026-12-12");
    await user.click(screen.getByRole("button", { name: "应用筛选" }));
    expect(applied).toHaveLength(1);
    const expectedStart = new Date("2026-12-10T00:00:00");
    expectedStart.setHours(0, 0, 0, 0);
    const expectedEnd = new Date("2026-12-12T00:00:00");
    expectedEnd.setHours(23, 59, 59, 999);
    expect(applied[0].date_from).toBe(expectedStart.toISOString());
    expect(applied[0].date_to).toBe(expectedEnd.toISOString().replace(/\.999Z$/, ".999999Z"));
  });

  it("高级筛选折叠态下遇到非法自定义日期自动展开并聚焦首个错误字段，切离自定义日期后清空错误", async () => {
    const user = userEvent.setup();
    const applied: ArticleFilters[] = [];
    mockSelectionFetch();

    renderWithQuery(<SelectionHarness onApply={(next) => applied.push(next)} />);
    await screen.findByRole("link", { name: "样例文章" });

    await user.click(screen.getByRole("button", { name: /^高级筛选/ }));
    await user.click(screen.getByRole("combobox", { name: "日期范围" }));
    await user.click(screen.getByRole("option", { name: "自定义日期" }));

    const startInput = screen.getByLabelText("开始日期");
    await user.click(startInput);
    await user.paste("0000-01-01");
    await user.click(screen.getByRole("button", { name: /^高级筛选/ }));
    expect(screen.getByRole("button", { name: /^高级筛选/ })).toHaveAttribute("aria-expanded", "false");

    await user.click(screen.getByRole("button", { name: "高重要度 ≥4" }));
    expect(applied).toHaveLength(0);
    expect(screen.getByRole("button", { name: /^高级筛选/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(INVALID_DATE_MESSAGE)).toBeVisible();
    await waitFor(() => expect(screen.getByLabelText("开始日期")).toHaveFocus());

    // 切离「自定义日期」同步清空错误态
    await user.click(screen.getByRole("combobox", { name: "日期范围" }));
    await user.click(screen.getByRole("option", { name: "不限日期" }));
    expect(screen.queryByText(INVALID_DATE_MESSAGE)).toBeNull();
  });
});
