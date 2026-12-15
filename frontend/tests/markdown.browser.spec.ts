import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { User } from "../src/api/accounts";
import type { ArticleDetail } from "../src/api/reader";
import type { Report } from "../src/api/reports";
import { citations, markdown } from "./fixtures/markdown";

const time = "2026-01-01T00:00:00Z";
const user: User = {
  id: "markdown-user", email: "reader@example.com", username: "reader", display_name: "测试读者",
  role: "member", is_active: true, has_local_password: true, daily_token_quota: 0, used_today: 0,
  preferred_lang: "zh-CN", theme_preference: "system", tag_auto_create_mode: "match_only",
  created_at: time, updated_at: time, last_login_at: null,
};
const article: ArticleDetail = {
  can_generate_enrichment: true,
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", source_id: "markdown-source", source_title: "观测站",
  title: "公开观测日记", title_translated: null, one_liner: null, importance_score: null,
  published_at: time, fetched_at: time, tags: [], author: null, language: "zh-CN",
  original_url: "https://example.com/article", content_markdown: markdown, enrichment: null,
  state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
  translation: {
    status: "not_requested", target_lang: "zh-CN", segments_json: [],
    translated_markdown: null, completed_parts: 0, error_code: null, error_message: null,
  },
};
const report: Report = {
  id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", title: "观测站简报", template_name: "观测日报",
  status: "completed", generation_attempt: 1, synthesis_strategy: "direct", article_count: 1, created_at: time, completed_at: time,
  template_id: null, extra_instructions: null, filter_snapshot: {}, content_markdown: markdown,
  citations, model_used: "测试模型", prompt_tokens: 100, completion_tokens: 50, invalid_citations_stripped: 0,
  error_code: null, error_message: null,
  template_snapshot: {
    name: "观测日报", description: "", system_prompt: "", user_prompt_template: "", output_structure_hint: null,
    default_language: "zh-CN", model_tier: "light",
  },
};
const reportPath = "/reports/" + report.id;
const reportModule = /\/(?:src\/features\/reports\/ReportDetail\.tsx|assets\/ReportDetail-[^/]+\.js)(?:\?.*)?$/;
const viewports = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;

function pageOf<T>(...items: T[]) {
  return { items, total: items.length, page: 1, page_size: 20, has_next: false };
}

const responses: Record<string, unknown> = {
  "/auth/me": user,
  "/version": { version: "fixture", commit: "fixture" },
  "/basket": { items: [], limit: 100 },
  "/processing-queue/summary": {
    counts: {
      pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0,
      by_type: {
        enrich: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
        translate: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
        embed: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
      },
    },
    runtime: { provider_mode: "openai_compatible", embedding_configured: false, cli_slots: null },
    can_write: true,
  },
  "/subscription-groups": [],
  "/sources": pageOf(),
  "/tags": [],
  "/articles": pageOf(article),
  ["/articles/" + article.id]: article,
  ["/articles/" + article.id + "/related"]: { items: [], cluster: null, embedding_available: false },
  "/report-templates": [],
  "/reports": pageOf(report),
  [reportPath]: report,
  [reportPath + "/deliveries"]: pageOf(),
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname.slice("/api/v1".length);
    if (route.request().method() === "GET" && Object.hasOwn(responses, path)) {
      return route.fulfill({ json: responses[path] });
    }
    return route.fulfill({ status: 404, json: { error: { code: "FIXTURE", message: "未配置验收接口。" } } });
  });
});

test("阅读器原文和历史报告详情正常渲染三级标题，控制台无错误", async ({ page }, info) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });

  await page.goto("/reader");
  await page.getByRole("region", { name: "文章列表" }).getByRole("button", { name: /公开观测日记/ }).click();
  const h2 = page.getByRole("heading", { name: "二级", level: 2 });
  const heading = page.getByRole("heading", { name: "三级", level: 3 });
  const h4 = page.getByRole("heading", { name: "四级", level: 4 });
  await expect(h2).toBeVisible();
  await expect(heading).toBeVisible();
  await expect(h4).toBeVisible();
  const sizes = await Promise.all([h2, heading, h4].map((el) => el.evaluate((node) => parseFloat(getComputedStyle(node).fontSize))));
  expect(sizes[0]).toBeGreaterThan(sizes[1]);
  expect(sizes[1]).toBeGreaterThan(sizes[2]);
  await expect(page.getByText("原始标签内的文字", { exact: false })).toBeVisible();
  await heading.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("reader-markdown.png"), animations: "disabled" });

  await page.goto("/reports?tab=history");
  await page.getByRole("link", { name: report.title, exact: true }).click();
  await expect(page).toHaveURL(reportPath);
  await expect(h2).toBeVisible();
  await expect(heading).toBeVisible();
  await expect(h4).toBeVisible();
  await heading.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("report-markdown.png"), animations: "disabled" });
  await page.getByRole("button", { name: "查看引用 [1]" }).press("Enter");
  await expect(page.getByRole("dialog", { name: "引用 [1]" })).toContainText(citations["1"].title);
  expect(errors).toEqual([]);
});

test("未知账号主题使用系统主题", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.route("**/api/v1/auth/me", (route) => route.fulfill({ json: { ...user, theme_preference: "constructor" } }));
  await page.goto("/reader");
  await expect(page.getByRole("combobox", { name: "界面主题" })).toHaveText("跟随系统");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

for (const theme of ["light", "dark"] as const) {
  test(`中文路由错误页支持 ${theme} 主题与键盘恢复`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    // 模拟应用更新后报告详情的懒加载文件暂时不可用。
    await page.route(reportModule, (route) => route.abort());
    await page.goto(reportPath);
    const main = page.getByRole("main", { name: "页面加载失败" });
    const reload = main.getByRole("button", { name: "重新加载" });
    const reader = main.getByRole("link", { name: "返回阅读器" });

    await expect(main).toBeFocused();
    await expect(main.getByRole("heading", { name: "页面加载失败", level: 1 })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.locator("body")).not.toContainText(/Unexpected Application Error|Failed to fetch dynamically imported module/);
    await page.keyboard.press("Tab");
    await expect(reload).toBeFocused();
    await expect(reload).toHaveCSS("outline-width", "2px");
    await expect(reload).toHaveCSS("outline-offset", "2px");

    for (const [width, height] of viewports) {
      await page.setViewportSize({ width, height });
      expect(await main.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
      for (const action of [reload, reader]) {
        await expect(action).toBeInViewport({ ratio: 1 });
        await expect(action).toHaveCSS("min-height", width < 768 ? "44px" : "36px");
      }
      if (width === 1440 || width === 390) {
        const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
        expect(violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }))).toEqual([]);
        await page.screenshot({ path: info.outputPath(`route-error-${theme}-${width}x${height}.png`), animations: "disabled" });
      }
    }

    await page.keyboard.press("Tab");
    await expect(reader).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL("/reader");
    await expect(page.getByRole("heading", { name: "阅读器", level: 1 })).toBeVisible();

    await page.goto(reportPath);
    await expect(main).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(reload).toBeFocused();
    await page.unroute(reportModule);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "三级", level: 3 })).toBeVisible();
  });
}
