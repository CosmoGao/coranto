import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { SharedQuotaView } from "../src/api/ai";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const THEMES = ["light", "dark"] as const;
type ThemeMode = (typeof THEMES)[number];

const FIXED_CROSS_DAY_UTC = "2026-12-15T18:30:00Z";
const TAG_ID = "019abc70-0000-7000-8000-000000000001";
const ART_1 = "019abc80-0000-7000-8000-000000000001";

const SHARED_QUOTA: SharedQuotaView = {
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

async function saveShot(page: Page, info: TestInfo, name: string) {
  const customDir = process.env.CORANTO_DATE_INPUT_SCREENSHOT_DIR;
  if (customDir) {
    await mkdir(customDir, { recursive: true });
    await page.screenshot({ path: path.join(customDir, `${name}.png`), animations: "disabled" });
    return;
  }
  await page.screenshot({ path: info.outputPath(`${name}.png`), animations: "disabled" });
}

async function mockRoutes(
  page: Page,
  options: { instanceTimeZone?: string; usageDate?: string } = {},
) {
  const instanceTimeZone = options.instanceTimeZone ?? "Asia/Shanghai";
  const usageDate = options.usageDate ?? "2026-12-16";
  const usageUrls: string[] = [];
  const articleUrls: string[] = [];

  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const apiPath = url.pathname.replace(/^\/api\/v1/, "");
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data });

    if (apiPath === "/version") return json({ version: "fixture", commit: "fixture" });
    if (apiPath === "/auth/me") return json(FIXTURE_USER);
    if (apiPath === "/basket") return json({ items: [], limit: 200 });
    if (apiPath === "/processing-queue/summary") {
      return json({ active: 0, pending: 0, processing: 0, failed: 0, total: 0 });
    }
    if (apiPath === "/admin/users") {
      return json({ items: [FIXTURE_USER], total: 1, page: 1, page_size: 100, has_next: false });
    }
    if (apiPath === "/admin/quota-timezone") {
      return json({
        timezone: instanceTimeZone,
        usage_date: usageDate,
        utc_offset: instanceTimeZone === "UTC" ? "+00:00" : "+08:00",
        source: "environment",
        env_default_timezone: "Asia/Shanghai",
        updated_at: null,
        updated_by: null,
      });
    }
    if (apiPath === "/admin/shared-quota") {
      return json({ ...SHARED_QUOTA, timezone: instanceTimeZone, usage_date: usageDate });
    }
    if (apiPath === "/admin/llm-usage") {
      usageUrls.push(url.pathname + url.search);
      return json({
        summary: {
          total_tokens: 18_420,
          prompt_tokens: 12_000,
          completion_tokens: 6_420,
          calls: 8,
          errors: 0,
          quota_blocked: 0,
        },
        groups: [
          {
            day: usageDate,
            billed_scope: "user",
            user_id: FIXTURE_USER.id,
            task_type: "enrich",
            model_tier: "light",
            total_tokens: 18_420,
            prompt_tokens: 12_000,
            completion_tokens: 6_420,
            calls: 8,
            errors: 0,
            quota_blocked: 0,
          },
        ],
        items: [
          {
            id: "usage-1",
            user_id: FIXTURE_USER.id,
            billed_scope: "user",
            task_type: "enrich",
            model_tier: "light",
            model_name: "editorial-light-v2",
            prompt_tokens: 1500,
            completion_tokens: 800,
            total_tokens: 2300,
            status: "ok",
            latency_ms: 420,
            created_at: TIME,
          },
        ],
        timezone: instanceTimeZone,
        usage_date: usageDate,
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      });
    }
    if (apiPath === "/tags") {
      return json([
        { id: TAG_ID, parent_id: null, name: "观测", slug: "obs", color_token: null, sort_order: 1, article_count: 1 },
      ]);
    }
    if (apiPath === "/sources") {
      return json({ items: [FIXTURE_SOURCE], total: 1, page: 1, page_size: 100, has_next: false });
    }
    if (apiPath === "/source-groups") return json([]);
    if (apiPath === "/articles") {
      articleUrls.push(url.pathname + url.search);
      return json({
        items: [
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
            tags: [{ id: TAG_ID, name: "观测", origin: "ai" }],
            state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
          },
        ],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      });
    }
    if (apiPath === "/report-templates") return json([]);
    if (apiPath === "/reports") return json({ items: [], total: 0, page: 1, page_size: 20, has_next: false });
    if (apiPath === "/report-schedules") return json([]);
    if (apiPath === "/notification-channels") return json([]);
    return json([]);
  });

  return { usageUrls, articleUrls };
}

async function assertAxeClean(page: Page, context: string) {
  const wcag = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    wcag.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) })),
    `axe WCAG 2.1 AA 违规 (${context})`,
  ).toEqual([]);

  const strict = await new AxeBuilder({ page })
    .withRules(["label-content-name-mismatch", "color-contrast"])
    .analyze();
  expect(
    strict.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) })),
    `axe label-content-name-mismatch / color-contrast 违规 (${context})`,
  ).toEqual([]);
}

async function assertNoDarkLeak(page: Page, context: string) {
  const leaked = await page.evaluate(() => {
    const isNearWhite = (rgb: string) => {
      const match = /^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/.exec(rgb);
      if (!match) return false;
      const alpha = match[4] === undefined ? 1 : parseFloat(match[4]);
      if (alpha < 0.5) return false;
      return Number(match[1]) > 235 && Number(match[2]) > 235 && Number(match[3]) > 235;
    };
    const nodes = Array.from(
      document.querySelectorAll<HTMLElement>(
        "body, main, .card, .control, .date-input-control, .date-picker-popover, .date-picker-day",
      ),
    );
    return nodes
      .filter((el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0)
      .filter((el) => isNearWhite(getComputedStyle(el).backgroundColor))
      .map((el) => `${el.tagName}.${el.className}`);
  });
  expect(leaked, `${context} 深色模式不得漏白`).toEqual([]);
}

async function assertNoOverflowAndInputsFit(page: Page, context: string) {
  const metrics = await page.evaluate(() => {
    const docOverflow = document.documentElement.scrollWidth - window.innerWidth;
    const main = document.querySelector<HTMLElement>("main");
    const mainOverflow = main ? main.scrollWidth - main.clientWidth : 0;
    const nativeDateCount = document.querySelectorAll('input[type="date"]').length;
    const dateInputs = Array.from(document.querySelectorAll<HTMLInputElement>("input.date-input-control")).map((el) => ({
      placeholder: el.placeholder,
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      height: el.getBoundingClientRect().height,
    }));
    return { docOverflow, mainOverflow, nativeDateCount, dateInputs };
  });
  expect(metrics.nativeDateCount, `${context} 不得存在原生 input[type=date]`).toBe(0);
  expect(metrics.docOverflow, `${context} 文档横向溢出`).toBeLessThanOrEqual(1);
  expect(metrics.mainOverflow, `${context} 主区域横向溢出`).toBeLessThanOrEqual(1);
  expect(metrics.dateInputs.length).toBeGreaterThanOrEqual(2);
  for (const input of metrics.dateInputs) {
    expect(input.placeholder).toBe("YYYY-MM-DD");
    expect(input.scrollWidth, `${context} 日期输入内容被挤压截断`).toBeLessThanOrEqual(input.clientWidth + 1);
  }
}

async function assertPopoverGeometry(page: Page, viewportWidth: number, viewportHeight: number, context: string) {
  const popover = page.locator(".date-picker-popover");
  await expect(popover).toBeVisible();
  const rect = await popover.boundingBox();
  expect(rect, `${context} 日历弹层须可见`).not.toBeNull();
  expect(rect!.x, `${context} 弹层左侧超出视口`).toBeGreaterThanOrEqual(-1);
  expect(rect!.y, `${context} 弹层顶部超出视口`).toBeGreaterThanOrEqual(-1);
  expect(rect!.x + rect!.width, `${context} 弹层右侧超出视口`).toBeLessThanOrEqual(viewportWidth + 1);
  expect(rect!.y + rect!.height, `${context} 弹层底部超出视口`).toBeLessThanOrEqual(viewportHeight + 1);

  const popoverOverflow = await popover.evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(popoverOverflow, `${context} 弹层内部横向溢出`).toBeLessThanOrEqual(1);

  if (viewportWidth < 768) {
    const touchRects = await page.evaluate(() => {
      const trigger = document.querySelector<HTMLElement>('.date-input-trigger[data-state="open"]')!.getBoundingClientRect();
      const navs = Array.from(document.querySelectorAll<HTMLElement>(".date-picker-nav")).map((el) => el.getBoundingClientRect());
      const footers = Array.from(document.querySelectorAll<HTMLElement>(".date-picker-footer .button")).map((el) => el.getBoundingClientRect());
      const input = document.querySelector<HTMLElement>("input.date-input-control")!.getBoundingClientRect();
      return {
        inputHeight: input.height,
        trigger: { width: trigger.width, height: trigger.height },
        navs: navs.map((r) => ({ width: r.width, height: r.height })),
        footers: footers.map((r) => ({ width: r.width, height: r.height })),
      };
    });
    expect(touchRects.inputHeight, `${context} 移动输入框高度`).toBeGreaterThanOrEqual(44);
    expect(touchRects.trigger.width, `${context} 触发按钮宽度`).toBeGreaterThanOrEqual(44);
    expect(touchRects.trigger.height, `${context} 触发按钮高度`).toBeGreaterThanOrEqual(44);
    for (const nav of touchRects.navs) {
      expect(nav.width, `${context} 弹层导航按钮宽度`).toBeGreaterThanOrEqual(44);
      expect(nav.height, `${context} 弹层导航按钮高度`).toBeGreaterThanOrEqual(44);
    }
    for (const footerBtn of touchRects.footers) {
      expect(footerBtn.width, `${context} 弹层底栏按钮宽度`).toBeGreaterThanOrEqual(44);
      expect(footerBtn.height, `${context} 弹层底栏按钮高度`).toBeGreaterThanOrEqual(44);
    }
  }
}

async function openReportsCustomDate(page: Page) {
  await page.goto("/reports");
  await expect(page.getByRole("heading", { level: 2, name: "筛选文章" })).toBeVisible();
  const advancedToggle = page.getByRole("button", { name: /^高级筛选/ });
  if ((await advancedToggle.getAttribute("aria-expanded")) !== "true") {
    await advancedToggle.click();
  }
  await page.getByRole("combobox", { name: "日期范围" }).click();
  await page.getByRole("option", { name: "自定义日期", exact: true }).click();
  await expect(page.getByLabel("开始日期")).toBeVisible();
  await expect(page.getByLabel("结束日期")).toBeVisible();
}

test("1. zh-CN 与 en-US 双 locale 下全站 4 处日期框清零原生 date 且占位统一 YYYY-MM-DD", async ({ browser }) => {
  for (const locale of ["zh-CN", "en-US"] as const) {
    const context = await browser.newContext({
      locale,
      timezoneId: "Asia/Shanghai",
      viewport: { width: 1440, height: 900 },
    });
    try {
      const page = await context.newPage();
      await mockRoutes(page);

      // Token 用量审计
      await page.goto("/admin?tab=llm-usage");
      await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
      await expect(page.locator('input[type="date"]')).toHaveCount(0);
      await expect(page.getByLabel("开始日期")).toHaveAttribute("type", "text");
      await expect(page.getByLabel("开始日期")).toHaveAttribute("placeholder", "YYYY-MM-DD");
      await expect(page.getByLabel("结束日期")).toHaveAttribute("type", "text");
      await expect(page.getByLabel("结束日期")).toHaveAttribute("placeholder", "YYYY-MM-DD");

      // 报告选材自定义日期
      await openReportsCustomDate(page);
      await expect(page.locator('input[type="date"]')).toHaveCount(0);
      await expect(page.getByLabel("开始日期")).toHaveAttribute("type", "text");
      await expect(page.getByLabel("开始日期")).toHaveAttribute("placeholder", "YYYY-MM-DD");
      await expect(page.getByLabel("结束日期")).toHaveAttribute("type", "text");
      await expect(page.getByLabel("结束日期")).toHaveAttribute("placeholder", "YYYY-MM-DD");
    } finally {
      await context.close();
    }
  }
});

test("2. Asia/Shanghai 跨日时钟下区分实例时区今日（UTC 2026-12-15）与本地今日（2026-12-16）", async ({ browser }) => {
  const context = await browser.newContext({
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 1440, height: 900 },
  });
  try {
    const page = await context.newPage();
    await page.clock.install({ time: new Date(FIXED_CROSS_DAY_UTC) });
    await mockRoutes(page, { instanceTimeZone: "UTC", usageDate: "2026-12-15" });

    // LLMUsage: todayTimeZone="UTC" -> 2026-12-15
    await page.goto("/admin?tab=llm-usage");
    await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
    await expect(page.getByText("按实例时区（UTC）查看模型用量与配额拦截，与日配额切日口径一致。")).toBeVisible();
    await page.getByRole("button", { name: "选择开始日期" }).click();
    const zonedDialog = page.getByRole("dialog", { name: "选择开始日期" });
    await expect(zonedDialog).toBeVisible();
    await expect(zonedDialog.locator('button[data-today="true"]')).toHaveAttribute("data-iso", "2026-12-15");
    await expect(zonedDialog.locator('button[data-iso="2026-12-15"]')).toBeFocused();
    await zonedDialog.getByRole("button", { name: "今天", exact: true }).click();
    await expect(page.getByLabel("开始日期")).toHaveValue("2026-12-15");

    // ArticleSelection: todayMode="local" (Asia/Shanghai) -> 2026-12-16
    await openReportsCustomDate(page);
    await page.getByRole("button", { name: "选择开始日期" }).click();
    const localDialog = page.getByRole("dialog", { name: "选择开始日期" });
    await expect(localDialog).toBeVisible();
    await expect(localDialog.locator('button[data-today="true"]')).toHaveAttribute("data-iso", "2026-12-16");
    await expect(localDialog.locator('button[data-iso="2026-12-16"]')).toBeFocused();
    await localDialog.getByRole("button", { name: "今天", exact: true }).click();
    await expect(page.getByLabel("开始日期")).toHaveValue("2026-12-16");
  } finally {
    await context.close();
  }
});

test("3. 键盘导航、回焦、一键清除与两处页面非法日期/逆序校验闭环", async ({ page }) => {
  await page.clock.install({ time: new Date(FIXED_CROSS_DAY_UTC) });
  const { usageUrls, articleUrls } = await mockRoutes(page);

  await page.goto("/admin?tab=llm-usage");
  await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
  await expect.poll(() => usageUrls.length).toBeGreaterThanOrEqual(1);
  const initialUsageCalls = usageUrls.length;

  const startInput = page.getByLabel("开始日期");
  const endInput = page.getByLabel("结束日期");
  const startTrigger = page.getByRole("button", { name: "选择开始日期" });

  // 非法日期清单在失焦与提交时阻断请求、保留输入并聚焦首个错误字段
  for (const invalid of ["2026-02-30", "2026-13-01", "0000-01-01", "10000-01-01", "not-a-date"]) {
    await startInput.fill(invalid);
    await startInput.blur();
    await expect(page.getByText("请输入有效日期，格式为 YYYY-MM-DD。")).toBeVisible();
    await expect(startInput).toHaveAttribute("aria-invalid", "true");
    await page.getByRole("button", { name: "应用", exact: true }).click();
    expect(usageUrls.length).toBe(initialUsageCalls);
    await expect(startInput).toHaveValue(invalid);
    await expect(startInput).toBeFocused();
  }

  // 非法草稿打开日历可直接一键清除
  await startTrigger.click();
  const clearDialog = page.getByRole("dialog", { name: "选择开始日期" });
  await clearDialog.getByRole("button", { name: "清除", exact: true }).click();
  await expect(startInput).toHaveValue("");
  await expect(page.getByText("请输入有效日期，格式为 YYYY-MM-DD。")).toHaveCount(0);

  // 键盘完整操作：ArrowDown 打开 -> 方向键 / Home / End / PageDown / Shift+PageDown -> Escape 回焦 -> Space 确认
  await startTrigger.focus();
  await page.keyboard.press("ArrowDown");
  const kbDialog = page.getByRole("dialog", { name: "选择开始日期" });
  await expect(kbDialog).toBeVisible();
  await expect(kbDialog.locator('button[data-iso="2026-12-16"]')).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(kbDialog.locator('button[data-iso="2026-12-17"]')).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(kbDialog.locator('button[data-iso="2026-12-10"]')).toBeFocused();
  await page.keyboard.press("Home");
  await expect(kbDialog.locator('button[data-iso="2026-12-07"]')).toBeFocused();
  await page.keyboard.press("End");
  await expect(kbDialog.locator('button[data-iso="2026-12-13"]')).toBeFocused();
  await page.keyboard.press("PageDown");
  await expect(kbDialog.getByText("2027 年 1 月")).toBeVisible();
  await expect(kbDialog.locator('button[data-iso="2027-01-13"]')).toBeFocused();
  await page.keyboard.press("Shift+PageUp");
  await expect(kbDialog.getByText("2026 年 1 月")).toBeVisible();
  await expect(kbDialog.locator('button[data-iso="2026-01-13"]')).toBeFocused();

  // 顶栏切月保持焦点在切月按钮上
  const nextMonthBtn = kbDialog.getByRole("button", { name: "下个月" });
  await nextMonthBtn.click();
  await expect(kbDialog.getByText("2026 年 2 月")).toBeVisible();
  await expect(nextMonthBtn).toBeFocused();

  // Escape 关闭不改值并回焦触发按钮
  await page.keyboard.press("Escape");
  await expect(kbDialog).toHaveCount(0);
  await expect(startInput).toHaveValue("");
  await expect(startTrigger).toBeFocused();

  // 重新打开并按 Space 选中
  await page.keyboard.press("Enter");
  await expect(kbDialog).toBeVisible();
  await page.keyboard.press("ArrowLeft");
  await expect(kbDialog.locator('button[data-iso="2026-12-15"]')).toBeFocused();
  await page.keyboard.press("Space");
  await expect(kbDialog).toHaveCount(0);
  await expect(startInput).toHaveValue("2026-12-15");
  await expect(startTrigger).toBeFocused();

  // 区间逆序：统一报错文案并聚焦结束日期
  await endInput.fill("2026-12-10");
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect(page.getByText("开始日期须早于或等于结束日期。")).toBeVisible();
  await expect(endInput).toHaveAttribute("aria-invalid", "true");
  await expect(endInput).toBeFocused();
  expect(usageUrls.length).toBe(initialUsageCalls);

  // 合法查询提交，验证 date_from / date_to 契约
  await endInput.fill("2026-12-16");
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect.poll(() =>
    usageUrls.some((entry) => entry.includes("date_from=2026-12-15") && entry.includes("date_to=2026-12-16")),
  ).toBe(true);

  // 报告选材同样验证非法日期、起止逆序与合法提交契约
  await openReportsCustomDate(page);
  const beforeArticleCalls = articleUrls.length;
  await page.getByLabel("开始日期").fill("2026-02-30");
  await page.getByRole("button", { name: "应用筛选", exact: true }).click();
  await expect(page.getByText("请输入有效日期，格式为 YYYY-MM-DD。")).toBeVisible();
  await expect(page.getByLabel("开始日期")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByLabel("开始日期")).toBeFocused();
  expect(articleUrls.length).toBe(beforeArticleCalls);

  await page.getByLabel("开始日期").fill("2026-12-15");
  await page.getByLabel("结束日期").fill("2026-12-10");
  await page.getByRole("button", { name: "应用筛选", exact: true }).click();
  await expect(page.getByText("开始日期须早于或等于结束日期。")).toBeVisible();
  await expect(page.getByLabel("结束日期")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByLabel("结束日期")).toBeFocused();
  expect(articleUrls.length).toBe(beforeArticleCalls);

  await page.getByLabel("结束日期").fill("2026-12-16");
  await page.getByRole("button", { name: "应用筛选", exact: true }).click();
  await expect.poll(() => articleUrls.length).toBeGreaterThan(beforeArticleCalls);
  const latestArticleUrl = articleUrls[articleUrls.length - 1];
  expect(latestArticleUrl).toContain("date_from=");
  expect(latestArticleUrl).toContain("date_to=");
});

test("4. 浅/深双主题、多视口（1440/1024/390/320）与 WCAG 2.1 AA 全绿及对照截图", async ({ page }, info) => {
  await page.clock.install({ time: new Date(FIXED_CROSS_DAY_UTC) });
  await mockRoutes(page);
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  for (const [width, height] of [[1440, 900], [1024, 768], [390, 844], [320, 720]] as const) {
    await page.setViewportSize({ width, height });

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });

      // Token 用量审计：空态 + 日历展开态
      await page.goto("/admin?tab=llm-usage");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
      await assertNoOverflowAndInputsFit(page, `llm-usage-${width}-${theme}-empty`);
      if (theme === "dark") await assertNoDarkLeak(page, `llm-usage-${width}-dark-empty`);
      if (width === 1440 || width === 390 || width === 320) {
        await assertAxeClean(page, `llm-usage-${width}-${theme}-empty`);
      }
      if (width === 1440) {
        await saveShot(page, info, `date-input-llm-usage-empty-${theme}-1440`);
      }

      await page.getByRole("button", { name: "选择开始日期" }).click();
      await assertPopoverGeometry(page, width, height, `llm-usage-${width}-${theme}-open`);
      if (theme === "dark") await assertNoDarkLeak(page, `llm-usage-${width}-dark-open`);
      if (width === 1440 || width === 390 || width === 320) {
        await assertAxeClean(page, `llm-usage-${width}-${theme}-open`);
      }
      if (width === 1440) {
        await saveShot(page, info, `date-input-llm-usage-open-${theme}-1440`);
      }
      await page.keyboard.press("Escape");

      // 报告选材自定义日期：空态 + 日历展开态
      await openReportsCustomDate(page);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await assertNoOverflowAndInputsFit(page, `reports-custom-${width}-${theme}-empty`);
      if (theme === "dark") await assertNoDarkLeak(page, `reports-custom-${width}-dark-empty`);
      if (width === 1440 || width === 390 || width === 320) {
        await assertAxeClean(page, `reports-custom-${width}-${theme}-empty`);
      }
      if (width === 1440) {
        await saveShot(page, info, `date-input-reports-custom-empty-${theme}-1440`);
      }

      await page.getByRole("button", { name: "选择开始日期" }).click();
      await assertPopoverGeometry(page, width, height, `reports-custom-${width}-${theme}-open`);
      if (theme === "dark") await assertNoDarkLeak(page, `reports-custom-${width}-dark-open`);
      if (width === 1440 || width === 390 || width === 320) {
        await assertAxeClean(page, `reports-custom-${width}-${theme}-open`);
      }
      if (width === 1440) {
        await saveShot(page, info, `date-input-reports-custom-open-${theme}-1440`);
      }
      await page.keyboard.press("Escape");
    }
  }

  expect(pageErrors).toEqual([]);
});

test("5. 200% 缩放（640×450, dpr=2）× 浅深双主题零挤压零溢出", async ({ browser }, info) => {
  const context = await browser.newContext({
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 640, height: 450 },
    deviceScaleFactor: 2,
  });
  try {
    const page = await context.newPage();
    await page.clock.install({ time: new Date(FIXED_CROSS_DAY_UTC) });
    await mockRoutes(page);

    for (const theme of THEMES as readonly ThemeMode[]) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });

      await page.goto("/admin?tab=llm-usage");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
      await assertNoOverflowAndInputsFit(page, `zoom200-llm-usage-${theme}`);
      await page.getByRole("button", { name: "选择开始日期" }).click();
      await assertPopoverGeometry(page, 640, 450, `zoom200-llm-usage-open-${theme}`);
      await saveShot(page, info, `date-input-zoom200-llm-usage-${theme}`);
      await page.keyboard.press("Escape");

      await openReportsCustomDate(page);
      await assertNoOverflowAndInputsFit(page, `zoom200-reports-custom-${theme}`);
      await page.getByRole("button", { name: "选择开始日期" }).click();
      await assertPopoverGeometry(page, 640, 450, `zoom200-reports-custom-open-${theme}`);
      await page.keyboard.press("Escape");
    }
  } finally {
    await context.close();
  }
});

test("6. prefers-reduced-motion 与 forced-colors 模式样式门禁", async ({ page }) => {
  await page.clock.install({ time: new Date(FIXED_CROSS_DAY_UTC) });
  await mockRoutes(page);

  await page.emulateMedia({ reducedMotion: "reduce", forcedColors: "active" });
  await page.goto("/admin?tab=llm-usage");
  await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();

  await page.getByLabel("开始日期").fill("2026-12-10");
  await page.getByRole("button", { name: "选择开始日期" }).click();
  const popover = page.locator(".date-picker-popover");
  await expect(popover).toBeVisible();

  // reduced-motion 禁用弹层动画与控件过渡
  await expect(popover).toHaveCSS("animation-name", "none");
  await expect(page.locator(".date-input-trigger").first()).toHaveCSS("transition-duration", "0s");
  await expect(page.locator(".date-picker-nav").first()).toHaveCSS("transition-duration", "0s");
  await expect(page.locator(".date-picker-day").first()).toHaveCSS("transition-duration", "0s");

  // forced-colors 保留清晰边框、今日下划线与选中轮廓
  await expect(popover).toHaveCSS("border-top-style", "solid");
  await expect(popover).toHaveCSS("border-top-width", "1px");
  const todayCell = popover.locator('button[data-today="true"]');
  await expect(todayCell).toHaveCSS("border-top-style", "solid");
  await expect(todayCell).toHaveCSS("text-decoration-line", /underline/);
  const selectedCell = popover.locator('button[data-selected="true"]');
  await expect(selectedCell).toHaveCSS("border-top-style", "solid");
  await expect(selectedCell).toHaveCSS("outline-style", "solid");
});

test("7. zh-CN 浏览器只读核查 ReportSchedules（定时简报运行时间）默认态无异常", async ({ page }, info) => {
  await mockRoutes(page);
  await page.goto("/reports?tab=schedules");
  await expect(page.getByRole("heading", { level: 2, name: "定时简报" })).toBeVisible();

  await page.getByRole("button", { name: "新建计划" }).click();
  const drawer = page.getByRole("dialog", { name: "新建简报计划" });
  await expect(drawer).toBeVisible();

  const timeInput = drawer.getByLabel("运行时间");
  await expect(timeInput).toHaveAttribute("type", "time");
  await expect(timeInput).toHaveAttribute("required", "");
  await expect(timeInput).toHaveValue("08:30");
  await expect(page.locator('input[type="date"]')).toHaveCount(0);

  // 切至周报验证默认时间 09:00
  await drawer.getByRole("combobox", { name: "运行频率" }).click();
  await page.getByRole("option", { name: "周报", exact: true }).click();
  await expect(timeInput).toHaveValue("09:00");

  await assertAxeClean(page, "report-schedules-time-readonly");
  await saveShot(page, info, "date-input-report-schedules-time-zh-CN");
});
