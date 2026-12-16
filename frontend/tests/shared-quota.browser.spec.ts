import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { QuotaTimezoneView, SharedQuotaView } from "../src/api/ai";
import { FIXTURE_USER, TIME } from "./fixtures/drift";

const INITIAL_QUOTA: SharedQuotaView = {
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

const INITIAL_TIMEZONE: QuotaTimezoneView = {
  timezone: "Asia/Shanghai",
  usage_date: "2026-12-16",
  utc_offset: "+08:00",
  source: "environment",
  env_default_timezone: "Asia/Shanghai",
  updated_at: null,
  updated_by: null,
};

async function setup(page: Page, options: { initial?: SharedQuotaView; role?: "admin" | "member" } = {}) {
  const role = options.role ?? "admin";
  let quota: SharedQuotaView = { ...(options.initial ?? INITIAL_QUOTA) };
  let putCount = 0;
  let deleteCount = 0;

  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = request.method();
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data });

    if (path === "/version") return json({ version: "dev", commit: "" });
    if (path === "/auth/me") {
      return json({
        ...FIXTURE_USER,
        role,
        username: role === "admin" ? "fixture-editor" : "fixture-member",
        display_name: role === "admin" ? "值班编辑" : "普通成员",
      });
    }
    if (path === "/basket") return json({ items: [], limit: 200 });
    if (path === "/processing-queue/summary") {
      return json({ active: 0, pending: 0, processing: 0, failed: 0, total: 0 });
    }
    if (role !== "admin" && path.startsWith("/admin/")) {
      return json({ error: { code: "FORBIDDEN", message: "需要管理员权限。" } }, 403);
    }
    if (path === "/admin/users") {
      return json({ items: [FIXTURE_USER], total: 1, page: 1, page_size: 20, has_next: false });
    }
    if (path === "/admin/quota-timezone") {
      return json(INITIAL_TIMEZONE);
    }
    if (path === "/admin/llm-usage") {
      return json({
        summary: {
          total_tokens: 12_450,
          prompt_tokens: 8_000,
          completion_tokens: 4_450,
          calls: 6,
          errors: 0,
          quota_blocked: 0,
        },
        groups: [],
        items: [],
        timezone: quota.timezone,
        usage_date: quota.usage_date,
        total: 0,
        page: 1,
        page_size: 20,
        has_next: false,
      });
    }
    if (path === "/admin/shared-quota") {
      if (method === "GET") return json(quota);
      if (method === "PUT") {
        putCount++;
        const body = request.postDataJSON() as {
          mode: SharedQuotaView["mode"];
          daily_token_quota: number | null;
        };
        quota = {
          ...quota,
          mode: body.mode,
          daily_token_quota: body.mode === "disabled" ? 0 : body.mode === "unlimited" ? null : body.daily_token_quota,
          source: "database",
          updated_at: TIME,
          updated_by: {
            id: FIXTURE_USER.id,
            display_name: FIXTURE_USER.display_name,
            username: FIXTURE_USER.username,
          },
        };
        return json(quota);
      }
      if (method === "DELETE") {
        deleteCount++;
        quota = {
          ...quota,
          mode: quota.env_default_mode,
          daily_token_quota: quota.env_default_quota,
          source: "environment",
          updated_at: null,
          updated_by: null,
        };
        return json(quota);
      }
    }
    return json([]);
  });

  return {
    getCounts: () => ({ putCount, deleteCount }),
  };
}

async function assertAxeClean(page: Page) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) })),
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

for (const [width, height] of [[1440, 900], [1280, 800], [390, 844], [320, 720]] as const) {
  for (const theme of ["light", "dark"] as const) {
    test(`共享加工日配额双主题与响应式无障碍门禁 · ${width}×${height} · ${theme}`, async ({ page }, info) => {
      const pageErrors: string[] = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));

      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await setup(page);
      await page.goto("/admin");

      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("tab")).toHaveCount(6);
      const heading = page.getByRole("heading", { level: 3, name: "共享加工日配额" });
      await expect(heading).toBeVisible();
      await assertHeadingHierarchy(page);

      // 零横向溢出
      const overflow = await page.evaluate(() =>
        Math.max(
          document.documentElement.scrollWidth - window.innerWidth,
          (document.querySelector("main")?.scrollWidth ?? 0) - (document.querySelector("main")?.clientWidth ?? 0),
        ),
      );
      expect(overflow).toBeLessThanOrEqual(1);

      // 移动端触控热区 >= 44px
      const saveButton = page.getByRole("button", { name: "保存配置" });
      if (width < 768) {
        expect((await saveButton.boundingBox())!.height).toBeGreaterThanOrEqual(44);
        const firstOption = page.locator(".shared-quota-option").first();
        expect((await firstOption.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }

      await assertAxeClean(page);
      await page.screenshot({ path: info.outputPath(`shared-quota-${width}-${theme}.png`) });
      expect(pageErrors).toEqual([]);
    });
  }
}

test("键盘完整操作、二次确认焦点管理、恢复默认回焦与审计联动", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  const { getCounts } = await setup(page);
  await page.goto("/admin");

  await expect(page.getByRole("heading", { level: 3, name: "共享加工日配额" })).toBeVisible();

  // 实时拦截输入 0，按 Enter 提交不发 PUT
  const quotaInput = page.getByRole("textbox", { name: /每日共享加工上限/ });
  await quotaInput.fill("0");
  await expect(page.getByText(/禁止输入 0；如需不限或暂停请切换上方模式/)).toBeVisible();
  await page.getByRole("button", { name: "保存配置" }).click();
  expect(getCounts().putCount).toBe(0);
  await expect(quotaInput).toBeFocused();

  // 使用方向键切换单选按钮至暂停共享加工（0），不自动保存
  const limitedRadio = page.getByRole("radio", { name: /按日限额/ });
  await limitedRadio.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("radio", { name: /不限/ })).toBeChecked();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("radio", { name: /暂停共享加工/ })).toBeChecked();
  expect(getCounts().putCount).toBe(0);

  // 保存切至暂停弹出二次确认 Dialog，默认聚焦「继续调整」，Escape 关闭并回焦「保存配置」
  const saveButton = page.getByRole("button", { name: "保存配置" });
  await saveButton.focus();
  await page.keyboard.press("Enter");
  const pauseDialog = page.getByRole("dialog", { name: "确认暂停共享加工？" });
  await expect(pauseDialog).toBeVisible();
  await expect(pauseDialog.getByRole("button", { name: "继续调整" })).toBeFocused();
  await assertAxeClean(page);
  await page.keyboard.press("Escape");
  await expect(pauseDialog).toHaveCount(0);
  await expect(saveButton).toBeFocused();
  expect(getCounts().putCount).toBe(0);

  // 再次打开确认暂停并通过键盘确认
  await page.keyboard.press("Space");
  await expect(pauseDialog).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(pauseDialog.getByRole("button", { name: "确认暂停" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(pauseDialog).toHaveCount(0);
  await expect(page.getByText("12,450 / 已暂停（0）")).toBeVisible();
  expect(getCounts().putCount).toBe(1);

  // 恢复环境变量默认：Escape 回焦重置按钮；确认后安全回焦「保存配置」
  const resetButton = page.getByRole("button", { name: "恢复环境变量默认" });
  await expect(resetButton).toBeVisible();
  await resetButton.focus();
  await page.keyboard.press("Enter");
  const resetDialog = page.getByRole("dialog", { name: "恢复环境变量默认？" });
  await expect(resetDialog).toBeVisible();
  await expect(resetDialog.getByRole("button", { name: "取消" })).toBeFocused();
  await assertAxeClean(page);
  await page.keyboard.press("Escape");
  await expect(resetDialog).toHaveCount(0);
  await expect(resetButton).toBeFocused();

  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(resetDialog.getByRole("button", { name: "确认恢复默认" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(resetButton).toHaveCount(0);
  await expect(saveButton).toBeFocused();
  await expect(page.getByText("12,450 / 2,000,000 Token")).toBeVisible();
  expect(getCounts().deleteCount).toBe(1);

  // Token 用量审计联动：筛选「共享加工」-> 展示轻量只读提示条 -> 跳转回用户与日配额并聚焦标题
  await page.goto("/admin?tab=llm-usage");
  await expect(page.getByRole("heading", { level: 2, name: "Token 用量审计" })).toBeVisible();
  await expect(page.getByRole("region", { name: "当前共享加工日配额" })).toHaveCount(0);

  await page.getByRole("combobox", { name: "计费归属" }).click();
  await page.getByRole("option", { name: "共享加工" }).click();
  await page.getByRole("button", { name: "应用" }).click();

  const bar = page.getByRole("region", { name: "当前共享加工日配额" });
  await expect(bar).toBeVisible();
  await expect(bar).toContainText("12,450 / 2,000,000 Token");
  await expect(bar).toContainText("环境变量默认");
  await assertAxeClean(page);

  await bar.getByRole("button", { name: "调整共享配额" }).click();
  const title = page.getByRole("heading", { level: 3, name: "共享加工日配额" });
  await expect(title).toBeVisible();
  await expect(title).toBeFocused();
});

test("普通成员访问系统管理页被隔离，无法看到或操作共享配额卡片", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await setup(page, { role: "member" });
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "没有访问权限" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 3, name: "共享加工日配额" })).toHaveCount(0);
});

test("系统强制颜色模式下保持清晰边界与聚焦态", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  await setup(page);
  await page.goto("/admin");
  await expect(page.getByRole("heading", { level: 3, name: "共享加工日配额" })).toBeVisible();
  const checkedOption = page.locator('.shared-quota-option[data-checked="true"]');
  await expect(checkedOption).toBeVisible();
  await expect(checkedOption).toHaveCSS("border-top-style", "solid");
  await expect(checkedOption).toHaveCSS("border-top-width", "1px");

  // 切至暂停态警示条在强制颜色模式下保留清晰边框
  await page.getByRole("radio", { name: /暂停共享加工/ }).check();
  const warningNotice = page.locator('.shared-quota-notice[data-tone="warning"]');
  await expect(warningNotice).toBeVisible();
  await expect(warningNotice).toHaveCSS("border-top-style", "solid");
  await expect(warningNotice).toHaveCSS("border-top-width", "1px");

  const saveButton = page.getByRole("button", { name: "保存配置" });
  await expect(saveButton).toHaveCSS("border-top-style", "solid");
  await page.keyboard.press("Tab");
  await expect(saveButton).toBeFocused();
  await expect(saveButton).toHaveCSS("outline-style", "solid");
  await expect(saveButton).toHaveCSS("outline-width", "2px");
});
