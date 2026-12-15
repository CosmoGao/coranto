import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import type { AutoEnrichMode } from "../src/api/sources";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const articleId = "019abc01-2022-7123-a123-444455556666";
const pages = <T,>(items: T[]) => ({ items, total: items.length, page: 1, page_size: 20, has_next: false });

async function fixtures(page: Page, failedSharedSummary = false) {
  const state = { enabled: true, mode: "inherit" as AutoEnrichMode, generated: false };
  const source = () => ({ ...FIXTURE_SOURCE, source_type: "rss", active_alert: null, drift_state: "none",
    feed_url: "https://example.test/feed", auto_enrich_mode: state.mode, job_runs: [],
    effective_auto_enrich: state.mode === "enabled" || (state.mode === "inherit" && state.enabled) });
  const summary = { target_lang: "zh-CN", status: "completed", key_points: ["观测组已完成复核。"],
    billed_scope: "user", suggested_tags: [], failure_version: null, can_retry: false,
    error_message: null, previous_error_message: null, retry_id: "fixture-request" };
  const article = () => ({
    id: articleId, source_id: SOURCE_ID, source_title: source().title, title: "本周轨道观测",
    title_translated: null, one_liner: state.generated ? "本周测量结果已经复核。" : null,
    importance_score: null, published_at: TIME, fetched_at: TIME, tags: [], language: "zh-CN",
    can_generate_enrichment: !state.generated, enrichment: state.generated ? summary : null,
    enrichment_summary: failedSharedSummary ? {
      status: "failed", billed_scope: "user", retry_billed_scope: "system_shared",
      failure_version: "019abc01-2022-7123-a123-444455556667", can_retry: true,
    } : null,
    content_markdown: "观测组完成了本周各观测站的测量记录复核。", original_url: "https://example.test/news",
    state: { is_read: true, is_starred: false }, translation: { status: "already_target_language", target_lang: "zh-CN", segments_json: [] },
  });
  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice(7);
    const json = (value: unknown, status = 200) => route.fulfill({ json: value, status });
    if (path === "/auth/me") return json(FIXTURE_USER);
    if (path === "/admin/system-settings") {
      if (req.method() === "PATCH") state.enabled = req.postDataJSON().auto_enrich_enabled;
      return json({ auto_enrich_enabled: state.enabled });
    }
    if (path === "/sources") return json(pages([source()]));
    if (path === "/sources/" + SOURCE_ID || path === "/subscriptions/" + FIXTURE_SOURCE.subscription.id) {
      if (req.method() === "PATCH") state.mode = req.postDataJSON().auto_enrich_mode;
      return json(path.startsWith("/subscriptions/") ? source().subscription : source());
    }
    if (path === "/articles") return json(pages([article()]));
    if (path === "/articles/" + articleId) return json(article());
    if (path.endsWith("/related")) return json({ items: [], embedding_available: false, cluster: null });
    if (path.endsWith("/enrichment") && req.method() === "POST") {
      state.generated = true;
      return json({ ...summary, status: "pending", key_points: [] }, 202);
    }
    if (path === "/version") return json({ version: "fixture", commit: "fixture" });
    if (path === "/basket") return json({ items: [], limit: 100 });
    return json([]);
  });
  return state;
}

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let i = 0; i < 100; i++) {
    if (await target.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function inspect(page: Page, info: TestInfo, selector: string, name: string) {
  const { violations } = await new AxeBuilder({ page }).include(selector)
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: info.outputPath(name + ".png"), animations: "disabled" });
}

test.describe.configure({ mode: "parallel" });

test("共享文章的按需摘要失败后，管理员补跑确认使用共享预算", async ({ page }) => {
  await fixtures(page, true);
  await page.goto("/reader");
  await page.getByRole("checkbox", { name: "选择 本周轨道观测" }).check();
  await page.getByRole("button", { name: "补跑所选摘要" }).click();
  const dialog = page.getByRole("dialog", { name: "补跑所选摘要" });
  await expect(dialog.getByText("共享预算 1 篇")).toBeVisible();
  await expect(dialog.getByText("个人配额 0 篇")).toBeVisible();
});

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  test.describe(`${width}×${height}`, () => {
    test.use({ viewport: { width, height }, hasTouch: width <= 390, reducedMotion: "reduce" });
    for (const theme of ["light", "dark"] as const) {
      test(`${theme} 主题下通过键盘保存策略、切换白名单并生成摘要`, async ({ page }, info) => {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        const state = await fixtures(page);
        await page.goto("/admin?tab=llm-providers");
        const toggle = page.getByRole("checkbox", { name: "新入库文章自动生成 AI 摘要" });
        await tabTo(page, toggle);
        await page.keyboard.press("Space");
        await expect(toggle).not.toBeChecked();
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await inspect(page, info, "#admin-panel-llm-providers", "admin");
        await page.goto("/sources");
        const opener = page.getByRole("button", { name: "更多操作 " + FIXTURE_SOURCE.title });
        await tabTo(page, opener);
        await page.keyboard.press("Enter");
        const settingItem = page.getByRole("menuitem", { name: "订阅设置 " + FIXTURE_SOURCE.title });
        await expect(settingItem).toBeVisible();
        for (let i = 0; i < 10; i++) {
          if (await settingItem.evaluate((el) => el === document.activeElement)) break;
          await page.keyboard.press("ArrowDown");
        }
        await expect(settingItem).toBeFocused();
        await page.keyboard.press("Enter");
        const mode = page.getByRole("combobox", { name: "入库自动 AI 摘要" });
        await tabTo(page, mode);
        await page.keyboard.press("Enter");
        await expect(page.getByRole("option", { name: "跟随全局设置" })).toBeFocused();
        await page.keyboard.press("ArrowDown");
        await expect(page.getByRole("option", { name: "强制开启（白名单）" })).toBeFocused();
        await page.keyboard.press("Enter");
        await expect(mode).toHaveText("强制开启（白名单）");
        await inspect(page, info, '[role="dialog"]', "subscription");
        await tabTo(page, page.getByRole("button", { name: "保存", exact: true }));
        await page.keyboard.press("Enter");
        await expect(opener).toBeFocused();
        expect(state.mode).toBe("enabled");
        await page.goto("/sources/" + SOURCE_ID + "/edit");
        await tabTo(page, mode);
        await expect(mode).toHaveText("强制开启（白名单）");
        await inspect(page, info, 'section[aria-labelledby="source-basics"]', "source");
        await page.keyboard.press("Enter");
        await expect(page.getByRole("option", { name: "强制开启（白名单）" })).toBeFocused();
        await page.keyboard.press("End");
        await expect(page.getByRole("option", { name: "强制关闭" })).toBeFocused();
        await page.keyboard.press("Enter");
        await tabTo(page, page.getByRole("button", { name: "保存", exact: true }));
        await page.keyboard.press("Enter");
        await expect(page).toHaveURL(/\/sources$/);
        expect(state.mode).toBe("disabled");
        await page.goto("/reader?article=" + articleId);
        const generate = page.getByRole("button", { name: "生成 AI 摘要" });
        await tabTo(page, generate);
        await inspect(page, info, ".reader-summary", "reader");
        await page.keyboard.press("Enter");
        await expect(page.getByText("摘要已排队…")).toBeVisible();
        await expect(page.getByText("观测组已完成复核。")).toBeVisible();
      });
    }
  });
}
