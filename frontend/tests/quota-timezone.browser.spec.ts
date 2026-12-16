import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { QuotaTimezoneView, SharedQuotaView } from "../src/api/ai";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const EARLY_MORNING_BEIJING_UTC = "2026-12-15T18:30:00Z"; // 北京时间 2026-12-16 02:30
const THEMES = ["light", "dark"] as const;

const OFFSET_BY_TZ: Record<string, string> = {
  "Asia/Shanghai": "+08:00",
  UTC: "+00:00",
  "Asia/Tokyo": "+09:00",
  "Asia/Singapore": "+08:00",
  "America/New_York": "-05:00",
  "America/Los_Angeles": "-08:00",
  "Europe/London": "+00:00",
};

const DATE_AT_FIXED_INSTANT: Record<string, string> = {
  "Asia/Shanghai": "2026-12-16",
  UTC: "2026-12-15",
  "Asia/Tokyo": "2026-12-16",
  "Asia/Singapore": "2026-12-16",
  "America/New_York": "2026-12-15",
  "America/Los_Angeles": "2026-12-15",
  "Europe/London": "2026-12-15",
};

async function saveShot(page: Page, info: TestInfo, name: string) {
  const customDir = process.env.CORANTO_QUOTA_TIMEZONE_SCREENSHOT_DIR;
  if (customDir) {
    await mkdir(customDir, { recursive: true });
    await page.screenshot({ path: path.join(customDir, `${name}.png`), animations: "disabled" });
    return;
  }
  await page.screenshot({ path: info.outputPath(`${name}.png`), animations: "disabled" });
}

async function setupRoutes(page: Page, initialTimezone = "Asia/Shanghai") {
  let tzState: QuotaTimezoneView = {
    timezone: initialTimezone,
    usage_date: DATE_AT_FIXED_INSTANT[initialTimezone] ?? "2026-12-16",
    utc_offset: OFFSET_BY_TZ[initialTimezone] ?? "+08:00",
    source: "environment",
    env_default_timezone: "Asia/Shanghai",
    updated_at: null,
    updated_by: null,
  };
  let putCount = 0;
  let deleteCount = 0;

  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const apiPath = url.pathname.replace(/^\/api\/v1/, "");
    const method = request.method();
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data });

    if (apiPath === "/version") return json({ version: "fixture", commit: "fixture" });
    if (apiPath === "/auth/me") return json(FIXTURE_USER);
    if (apiPath === "/basket") return json({ items: [], limit: 200 });
    if (apiPath === "/processing-queue/summary") {
      return json({ active: 0, pending: 0, processing: 0, failed: 0, total: 0 });
    }
    if (apiPath === "/admin/users") {
      return json({ items: [FIXTURE_USER], total: 1, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/admin/quota-timezone") {
      if (method === "GET") return json(tzState);
      if (method === "PUT") {
        putCount++;
        const body = request.postDataJSON() as { timezone: string };
        if (!OFFSET_BY_TZ[body.timezone]) {
          return json(
            {
              error: {
                code: "VALIDATION_ERROR",
                message: "请输入标准 IANA 地理时区名称或 UTC（例如 Asia/Shanghai、UTC、America/New_York），不支持纯偏移、POSIX 反向偏移或歧义缩写。",
                details: {
                  fields: {
                    timezone: "不支持纯偏移或歧义缩写，请填写标准 IANA 时区名称。",
                  },
                },
              },
            },
            422,
          );
        }
        tzState = {
          ...tzState,
          timezone: body.timezone,
          utc_offset: OFFSET_BY_TZ[body.timezone],
          usage_date: DATE_AT_FIXED_INSTANT[body.timezone],
          source: "database",
          updated_at: TIME,
          updated_by: {
            id: FIXTURE_USER.id,
            display_name: FIXTURE_USER.display_name,
            username: FIXTURE_USER.username,
          },
        };
        return json(tzState);
      }
      if (method === "DELETE") {
        deleteCount++;
        tzState = {
          ...tzState,
          timezone: tzState.env_default_timezone,
          utc_offset: OFFSET_BY_TZ[tzState.env_default_timezone] ?? "+08:00",
          usage_date: DATE_AT_FIXED_INSTANT[tzState.env_default_timezone] ?? "2026-12-16",
          source: "environment",
          updated_at: null,
          updated_by: null,
        };
        return json(tzState);
      }
    }
    if (apiPath === "/admin/shared-quota") {
      const view: SharedQuotaView = {
        mode: "limited",
        daily_token_quota: 2_000_000,
        used_today: 12_450,
        usage_date: tzState.usage_date,
        timezone: tzState.timezone,
        usage_date_utc: "2026-12-15",
        source: "environment",
        env_default_mode: "limited",
        env_default_quota: 2_000_000,
        updated_at: null,
        updated_by: null,
      };
      return json(view);
    }
    if (apiPath === "/admin/llm-usage") {
      return json({
        timezone: tzState.timezone,
        usage_date: tzState.usage_date,
        summary: {
          total_tokens: 12_450,
          prompt_tokens: 8_000,
          completion_tokens: 4_450,
          calls: 2,
          errors: 0,
          quota_blocked: 0,
        },
        groups: [
          {
            day: tzState.usage_date,
            billed_scope: "system_shared",
            user_id: null,
            task_type: "enrich",
            model_tier: "light",
            prompt_tokens: 8_000,
            completion_tokens: 4_450,
            total_tokens: 12_450,
            calls: 2,
            errors: 0,
            quota_blocked: 0,
          },
        ],
        items: [
          {
            id: "usage-early-morning",
            provider_id: null,
            embedding_provider_id: null,
            user_id: null,
            billed_scope: "system_shared",
            task_type: "enrich",
            model_tier: "light",
            model_name: "editorial-light-v2",
            source_id: SOURCE_ID,
            prompt_tokens: 8_000,
            completion_tokens: 4_450,
            total_tokens: 12_450,
            status: "ok",
            latency_ms: 360,
            created_at: EARLY_MORNING_BEIJING_UTC,
          },
        ],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      });
    }
    if (apiPath === "/tags") return json([]);
    if (apiPath === "/sources") {
      return json({ items: [FIXTURE_SOURCE], total: 1, page: 1, page_size: 100, has_next: false });
    }
    if (apiPath === "/source-groups") return json([]);
    if (apiPath === "/articles") {
      return json({ items: [], total: 0, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/report-templates") return json([]);
    if (apiPath === "/reports") return json({ items: [], total: 0, page: 1, page_size: 20, has_next: false });
    return json([]);
  });

  return { getCounts: () => ({ putCount, deleteCount }) };
}

async function assertAxeClean(page: Page, context: string) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) })),
    `axe WCAG 2.1 AA 违规 (${context})`,
  ).toEqual([]);
}

async function assertHeadingHierarchy(page: Page) {
  const levels = await page.evaluate(() =>
    Array.from(document.querySelectorAll("h1, h2, h3, h4, h5, h6"))
      .filter((el) => (el as HTMLElement).offsetParent !== null)
      .map((el) => Number(el.tagName.slice(1))),
  );
  expect(levels.filter((level) => level === 1)).toHaveLength(1);
  for (let i = 1; i < levels.length; i++) {
    expect(levels[i]).toBeLessThanOrEqual(levels[i - 1] + 1);
  }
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
        "body, main, .card, .quota-timezone-card, .quota-timezone-preset, .usage-timezone-notice",
      ),
    );
    return nodes
      .filter((el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0)
      .filter((el) => isNearWhite(getComputedStyle(el).backgroundColor))
      .map((el) => `${el.tagName}.${el.className}`);
  });
  expect(leaked, `${context} 深色模式不得漏白`).toEqual([]);
}

test("1. 同向时区（浏览器 Asia/Shanghai + 实例 Asia/Shanghai）审计四处口径 100% 对齐且无跨时区提示", async ({ browser }) => {
  const context = await browser.newContext({
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce",
  });
  try {
    const page = await context.newPage();
    await page.clock.install({ time: new Date(EARLY_MORNING_BEIJING_UTC) });
    await setupRoutes(page, "Asia/Shanghai");

    await page.goto("/admin?tab=llm-usage");
    await expect(page.getByText("按实例时区（Asia/Shanghai）查看模型用量与配额拦截，与日配额切日口径一致。")).toBeVisible();
    await expect(page.locator(".usage-timezone-notice")).toHaveCount(0);

    // 1) 日期筛选器与日历「今天」均为 2026-12-16
    await page.getByRole("button", { name: "选择开始日期" }).click();
    const dialog = page.getByRole("dialog", { name: "选择开始日期" });
    await expect(dialog.locator('button[data-today="true"]')).toHaveAttribute("data-iso", "2026-12-16");
    await dialog.getByRole("button", { name: "今天", exact: true }).click();
    await expect(page.getByLabel("开始日期")).toHaveValue("2026-12-16");

    // 2) 共享加工配额条显示 2026-12-16 · Asia/Shanghai
    await page.getByRole("combobox", { name: "计费归属" }).click();
    await page.getByRole("option", { name: "共享加工" }).click();
    await page.getByRole("button", { name: "应用" }).click();
    const sharedBar = page.getByRole("region", { name: "当前共享加工日配额" });
    await expect(sharedBar).toContainText("今日共享已用（2026-12-16 · Asia/Shanghai）");

    // 3) 按日汇总日期列为 2026-12-16
    await page.locator(".usage-groups summary").click();
    await expect(page.locator(".usage-groups tbody td").first()).toHaveText("2026-12-16");

    // 4) 明细表头与时间列按 Asia/Shanghai 渲染为 2026/12/16 02:30
    await expect(page.getByRole("columnheader", { name: "时间（Asia/Shanghai）" })).toBeVisible();
    const detailTime = page.locator("td.usage-time time").first();
    await expect(detailTime).toHaveAttribute("datetime", EARLY_MORNING_BEIJING_UTC);
    await expect(detailTime).toContainText("2026/12/16");
    await expect(detailTime).toContainText("02:30");

    await assertAxeClean(page, "same-timezone-llm-usage");
  } finally {
    await context.close();
  }
});

for (const browserTz of ["UTC", "America/New_York"] as const) {
  test(`2. 跨时区场景（浏览器 ${browserTz} + 实例 Asia/Shanghai）四处 100% 对齐且显示跨时区提示`, async ({ browser }) => {
    const context = await browser.newContext({
      locale: "zh-CN",
      timezoneId: browserTz,
      viewport: { width: 1440, height: 900 },
      reducedMotion: "reduce",
    });
    try {
      const page = await context.newPage();
      await page.clock.install({ time: new Date(EARLY_MORNING_BEIJING_UTC) });
      await setupRoutes(page, "Asia/Shanghai");

      await page.goto("/admin?tab=llm-usage");
      const notice = page.locator(".usage-timezone-notice");
      await expect(notice).toBeVisible();
      await expect(notice).toContainText("Asia/Shanghai");
      await expect(notice).toContainText(browserTz);

      // 浏览器仍为 2026-12-15，但审计日历「今天」按实例时区 Asia/Shanghai 指向 2026-12-16
      await page.getByRole("button", { name: "选择开始日期" }).click();
      const dialog = page.getByRole("dialog", { name: "选择开始日期" });
      await expect(dialog.locator('button[data-today="true"]')).toHaveAttribute("data-iso", "2026-12-16");
      await page.keyboard.press("Escape");

      // 明细列也统一按 Asia/Shanghai 渲染为 2026/12/16 02:30，不与筛选器割裂
      await expect(page.getByRole("columnheader", { name: "时间（Asia/Shanghai）" })).toBeVisible();
      const detailTime = page.locator("td.usage-time time").first();
      await expect(detailTime).toContainText("2026/12/16");
      await expect(detailTime).toContainText("02:30");

      // 报告选材自定义日期仍保持浏览器本地时区（2026-12-15），零回归
      await page.goto("/reports");
      await page.getByRole("button", { name: /^高级筛选/ }).click();
      await page.getByRole("combobox", { name: "日期范围" }).click();
      await page.getByRole("option", { name: "自定义日期", exact: true }).click();
      await page.getByRole("button", { name: "选择开始日期" }).click();
      const reportDialog = page.getByRole("dialog", { name: "选择开始日期" });
      await expect(reportDialog.locator('button[data-today="true"]')).toHaveAttribute("data-iso", "2026-12-15");
      await page.keyboard.press("Escape");

      await assertAxeClean(page, `cross-timezone-${browserTz}`);
    } finally {
      await context.close();
    }
  });
}

test("3. 审计页快捷跳转回焦、快捷选择/手填保存、非法 422 校验、恢复默认时区二次确认回焦", async ({ browser }) => {
  const context = await browser.newContext({
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce",
  });
  try {
    const page = await context.newPage();
    await page.clock.install({ time: new Date(EARLY_MORNING_BEIJING_UTC) });
    const { getCounts } = await setupRoutes(page, "Asia/Shanghai");

    // 从审计页点击「调整统计时区」跳转回用户与日配额并聚焦 #quota-timezone-title
    await page.goto("/admin?tab=llm-usage");
    await page.getByRole("button", { name: "调整统计时区" }).click();
    const tzHeading = page.getByRole("heading", { level: 3, name: "配额与审计时区" });
    await expect(tzHeading).toBeVisible();
    await expect(tzHeading).toBeFocused();
    await expect(page.getByRole("tab")).toHaveCount(6);
    await assertHeadingHierarchy(page);

    const card = page.locator(".quota-timezone-card");
    const tzInput = card.getByLabel(/IANA 时区名称/);
    const saveBtn = card.getByRole("button", { name: "保存时区" });

    // 点击快捷项仅填充草稿，不发 PUT
    const nyPreset = card.getByRole("button", { name: /America\/New_York/ });
    await nyPreset.click();
    await expect(nyPreset).toHaveAttribute("aria-pressed", "true");
    await expect(tzInput).toHaveValue("America/New_York");
    expect(getCounts().putCount).toBe(0);

    // 手填非法时区 -> 提交返回 422 并展示表单与字段错误
    await tzInput.fill("UTC+8");
    await saveBtn.click();
    await expect(card.getByRole("alert")).toContainText("标准 IANA 地理时区名称");
    await expect(card.getByText("不支持纯偏移或歧义缩写，请填写标准 IANA 时区名称。")).toBeVisible();
    await expect(tzInput).toHaveAttribute("aria-invalid", "true");

    // 改为合法 IANA（UTC）保存
    await tzInput.fill("UTC");
    await saveBtn.click();
    await expect(card.locator(".quota-timezone-current")).toHaveText("UTC");
    await expect(card.getByText("页面自定义")).toBeVisible();
    await expect(card.getByText("2026-12-15")).toBeVisible();

    // 恢复默认时区：Escape 回焦重置按钮；确认后移除按钮并安全回焦「保存时区」
    const resetBtn = card.getByRole("button", { name: "恢复默认时区" });
    await expect(resetBtn).toBeVisible();
    await resetBtn.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "恢复环境变量默认时区？" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button", { name: "取消" })).toBeFocused();
    await assertAxeClean(page, "quota-timezone-reset-dialog");

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(resetBtn).toBeFocused();
    expect(getCounts().deleteCount).toBe(0);

    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    await expect(dialog.getByRole("button", { name: "确认恢复默认时区" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(resetBtn).toHaveCount(0);
    await expect(saveBtn).toBeFocused();
    await expect(card.locator(".quota-timezone-current")).toHaveText("Asia/Shanghai");
    expect(getCounts().deleteCount).toBe(1);
  } finally {
    await context.close();
  }
});

test("4. 多视口（1440/1024/390/320）× 浅深双主题、200% 缩放、reduced-motion 与 forced-colors 门禁及对照截图", async ({ browser }, info) => {
  const pageErrors: string[] = [];

  for (const [width, height] of [[1440, 900], [1024, 768], [390, 844], [320, 720]] as const) {
    const context = await browser.newContext({
      locale: "zh-CN",
      timezoneId: "UTC",
      viewport: { width, height },
    });
    try {
      const page = await context.newPage();
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.clock.install({ time: new Date(EARLY_MORNING_BEIJING_UTC) });
      await setupRoutes(page, "Asia/Shanghai");

      for (const theme of THEMES) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });

        // 1) 系统管理 -> 用户与日配额（含配额与审计时区卡片）
        await page.goto("/admin");
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expect(page.getByRole("heading", { level: 3, name: "配额与审计时区" })).toBeVisible();
        await assertHeadingHierarchy(page);

        const adminOverflow = await page.evaluate(() =>
          Math.max(
            document.documentElement.scrollWidth - window.innerWidth,
            (document.querySelector("main")?.scrollWidth ?? 0) - (document.querySelector("main")?.clientWidth ?? 0),
          ),
        );
        expect(adminOverflow, `admin-${width}-${theme} 横向溢出`).toBeLessThanOrEqual(1);
        if (theme === "dark") await assertNoDarkLeak(page, `admin-${width}-dark`);
        if (width < 768) {
          expect((await page.locator(".quota-timezone-preset").first().boundingBox())!.height).toBeGreaterThanOrEqual(44);
          expect((await page.getByRole("button", { name: "保存时区" }).boundingBox())!.height).toBeGreaterThanOrEqual(44);
        }
        await assertAxeClean(page, `admin-quota-tz-${width}-${theme}`);
        if (width === 1440 || width === 390) {
          await page.locator(".quota-timezone-card").scrollIntoViewIfNeeded();
          await saveShot(page, info, `quota-timezone-admin-${width}-${theme}`);
        }

        // 2) Token 用量审计（含跨时区提示与实例时区时间列）
        await page.goto("/admin?tab=llm-usage");
        await expect(page.locator(".usage-timezone-notice")).toBeVisible();
        const usageOverflow = await page.evaluate(() =>
          Math.max(
            document.documentElement.scrollWidth - window.innerWidth,
            (document.querySelector("main")?.scrollWidth ?? 0) - (document.querySelector("main")?.clientWidth ?? 0),
          ),
        );
        expect(usageOverflow, `usage-${width}-${theme} 横向溢出`).toBeLessThanOrEqual(1);
        if (theme === "dark") await assertNoDarkLeak(page, `usage-${width}-dark`);
        await assertAxeClean(page, `usage-quota-tz-${width}-${theme}`);
        if (width === 1440 || width === 390) {
          await saveShot(page, info, `quota-timezone-usage-${width}-${theme}`);
        }
      }
    } finally {
      await context.close();
    }
  }

  // 200% 缩放（640×450, dpr=2）× 浅深双主题
  const zoomContext = await browser.newContext({
    locale: "zh-CN",
    timezoneId: "UTC",
    viewport: { width: 640, height: 450 },
    deviceScaleFactor: 2,
  });
  try {
    const page = await zoomContext.newPage();
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.clock.install({ time: new Date(EARLY_MORNING_BEIJING_UTC) });
    await setupRoutes(page, "Asia/Shanghai");

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.goto("/admin");
      await expect(page.getByRole("heading", { level: 3, name: "配额与审计时区" })).toBeVisible();
      const overflow = await page.evaluate(() =>
        Math.max(
          document.documentElement.scrollWidth - window.innerWidth,
          (document.querySelector("main")?.scrollWidth ?? 0) - (document.querySelector("main")?.clientWidth ?? 0),
        ),
      );
      expect(overflow, `zoom200-admin-${theme} 横向溢出`).toBeLessThanOrEqual(1);
      await page.goto("/admin?tab=llm-usage");
      await expect(page.locator(".usage-timezone-notice")).toBeVisible();
      const usageOverflow = await page.evaluate(() =>
        Math.max(
          document.documentElement.scrollWidth - window.innerWidth,
          (document.querySelector("main")?.scrollWidth ?? 0) - (document.querySelector("main")?.clientWidth ?? 0),
        ),
      );
      expect(usageOverflow, `zoom200-usage-${theme} 横向溢出`).toBeLessThanOrEqual(1);
    }

    // prefers-reduced-motion + forced-colors
    await page.emulateMedia({ reducedMotion: "reduce", forcedColors: "active" });
    await page.goto("/admin");
    const activePreset = page.locator('.quota-timezone-preset[aria-pressed="true"]');
    await expect(activePreset).toBeVisible();
    await expect(activePreset).toHaveCSS("transition-duration", "0s");
    await expect(activePreset).toHaveCSS("border-top-style", "solid");
    await expect(activePreset).toHaveCSS("outline-style", "solid");

    await page.goto("/admin?tab=llm-usage");
    const notice = page.locator(".usage-timezone-notice");
    await expect(notice).toBeVisible();
    await expect(notice).toHaveCSS("border-top-style", "solid");
    await expect(notice).toHaveCSS("border-top-width", "1px");
  } finally {
    await zoomContext.close();
  }

  expect(pageErrors).toEqual([]);
});
