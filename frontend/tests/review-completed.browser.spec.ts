import { expect, test } from "@playwright/test";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

test("旧详情点击按需生成后应显示另一位读者已生成的一句话摘要", async ({ page }, info) => {
  const id = "019abc01-2022-7123-a123-444455556666";
  const oneLiner = "三个观测站均已确认测量结果。";
  const point = "各站偏差均在限值内。";
  const result = { target_lang: "zh-CN", status: "completed", one_liner: oneLiner,
    title_translated: "观测结果", importance_score: 4, key_points: [point], billed_scope: "user",
    suggested_tags: [], failure_version: null, can_retry: false, retry_id: null };
  let generated = false;
  const article = () => ({ id, source_id: SOURCE_ID, source_title: FIXTURE_SOURCE.title,
    title: "Observation", title_translated: generated ? result.title_translated : null,
    one_liner: generated ? oneLiner : null, importance_score: generated ? 4 : null,
    tags: [], published_at: TIME, fetched_at: TIME, language: "zh-CN",
    can_generate_enrichment: !generated, enrichment: generated ? result : null,
    content_markdown: "三站测量。", original_url: "https://example.test/item",
    state: { is_read: true, is_starred: false },
    translation: { status: "already_target_language", target_lang: "zh-CN", segments_json: [] } });
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname.slice(7);
    const json = (data: unknown) => route.fulfill({ json: data, status: 200 });
    if (path === "/auth/me") return json(FIXTURE_USER);
    if (path === "/version") return json({ version: "fixture", commit: "fixture" });
    if (path === "/basket") return json({ items: [], limit: 100 });
    if (path === "/sources" || path === "/articles") return json({
      items: path === "/sources" ? [FIXTURE_SOURCE] : [article()], total: 1,
      page: 1, page_size: 20, has_next: false });
    if (path === "/articles/" + id) return json(article());
    if (path.endsWith("/related")) return json({ items: [], embedding_available: false, cluster: null });
    if (path.endsWith("/enrichment") && route.request().method() === "POST") {
      generated = true;
      return json(result);
    }
    return json([]);
  });
  await page.goto("/reader?article=" + id);
  await page.getByRole("button", { name: "生成 AI 摘要" }).click();
  await expect(page.getByText(point)).toBeVisible();
  await expect(page.locator(".reader-summary").getByText(oneLiner)).toBeVisible();
  await expect(page.getByRole("heading", { name: result.title_translated })).toBeVisible();
  await expect(page.getByText("重要度 4 / 5")).toBeVisible();
  await page.getByRole("region", { name: "文章详情" }).screenshot({ path: info.outputPath("completed-detail.png") });
});
