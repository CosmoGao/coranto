import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const ARTICLES = "/api/v1/articles";
const BATCHES = ARTICLES + "/enrichment/retry-batches";

async function login(page: Page, account: "admin" | "member") {
  await page.goto("/login");
  await page.getByLabel("邮箱或用户名").fill("fixture-batch-" + account);
  await page.getByLabel(/^密码/).fill("fixture-batch-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "阅读器", exact: true })).toBeVisible();
}

async function filterFailed(page: Page, width: number) {
  const trigger = page.getByRole("button", { name: width < 1200 ? /筛选与来源/ : /来源与标签/ });
  await trigger.click();
  const filter = page.getByRole("checkbox", { name: "仅看摘要失败" });
  await filter.focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("dialog", { name: width < 1200 ? "筛选与来源" : "来源与标签" })).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "选择 补跑样本 B" })).toBeVisible();
}

async function selectBatch(page: Page) {
  for (const label of "ABC") {
    await page.getByRole("checkbox", { name: `选择 补跑样本 ${label}` }).check();
  }
  await expect(page.getByText("本页已选 3 篇")).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "选择 补跑样本 D" })).not.toBeChecked();
}

test("补跑勾选的失败摘要，取消零调用并按篇保留结果", async ({ page, browser, baseURL }, info) => {
  test.skip(process.env.CORANTO_READER_BATCH_FIXTURES !== "1", "需启动独立验收数据库、Worker 和本地摘要模型。");
  page.setDefaultTimeout(8000);
  const headers = { Origin: baseURL! };
  const callsURL = new URL("/fixture/calls", process.env.CORANTO_E2E_LLM_URL!);
  const modelCalls = async () => (await (await page.request.get(callsURL.href)).json()).enrich ?? 0;
  let submissions = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === BATCHES) submissions++;
  });
  await login(page, "admin");
  const opener = page.getByRole("button", { name: "补跑所选摘要" });
  const confirm = page.getByRole("dialog", { name: "补跑所选摘要" });
  const cancel = confirm.getByRole("button", { name: "取消" });
  const submit = confirm.getByRole("button", { name: "确认补跑" });
  const dimensions = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 800]];
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    for (const [width, height] of dimensions) {
      await page.setViewportSize({ width, height });
      await page.goto("/reader");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await filterFailed(page, width);
      await selectBatch(page);
      await opener.focus();
      await page.keyboard.press("Enter");
      await expect(cancel).toBeFocused();
      await expect(confirm.getByText("个人配额 2 篇")).toBeVisible();
      await expect(confirm.getByText("共享预算 1 篇")).toBeVisible();
      await expect(confirm.getByText(/消耗 Token/)).toBeVisible();
      const bounds = (await submit.boundingBox())!;
      expect(bounds.height).toBeGreaterThanOrEqual(width < 768 ? 44 : 36);
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(height);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.keyboard.press("Tab");
      await expect(submit).toBeFocused();
      if (width === 1440 || width === 390) {
        const { violations } = await new AxeBuilder({ page }).include('[role="dialog"]')
          .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
        expect(violations.map(({ id }) => id)).toEqual([]);
        const screenshot = info.outputPath(`confirmation-${theme}-${width}.png`);
        await page.screenshot({ path: screenshot });
        await info.attach(`确认 · ${theme} · ${width}×${height}`, { path: screenshot, contentType: "image/png" });
      }
      if (width < 768) await cancel.click();
      else await page.keyboard.press("Escape");
      await expect(confirm).toHaveCount(0);
      await expect(opener).toBeFocused();
      await expect(page.getByText("本页已选 3 篇")).toBeVisible();
    }
  }
  expect(submissions).toBe(0);
  expect(await modelCalls()).toBe(0);

  const filtered = await page.request.get(ARTICLES, { params: { enrichment_status: "failed" } });
  expect(filtered.ok()).toBe(true);
  const { items } = await filtered.json() as {
    items: { id: string; title: string; enrichment_summary: { status: string; failure_version: string } }[];
  };
  expect(items).toHaveLength(4);
  expect(items.map((item) => item.enrichment_summary.status)).toEqual(Array(4).fill("failed"));
  const [a, b, c, d] = [..."ABCD"].map((label) => items.find((item) => item.title === `补跑样本 ${label}`)!);

  const subscriber = await browser.newContext({ baseURL });
  try {
    const member = await subscriber.newPage();
    await login(member, "member");
    await filterFailed(member, 1440);
    await expect(member.getByText("摘要失败", { exact: true })).toBeVisible();
    await member.getByRole("checkbox", { name: "选择 补跑样本 B" }).check();
    await expect(member.getByRole("button", { name: "补跑所选摘要" })).toBeDisabled();
    await expect(member.getByText("共享摘要由可查看该文章的管理员补跑。")).toBeVisible();
    await expect(member.getByRole("checkbox", { name: "选择 补跑样本 A" })).toHaveCount(0);
  } finally {
    await subscriber.close();
  }

  await page.setViewportSize({ width: 1440, height: 900 });
  await opener.click();
  const details = async (id: string) => (await (await page.request.get(`${ARTICLES}/${id}`)).json()).enrichment;
  // C 在确认框打开后从单篇入口完成，验证提交使用勾选时的版本。
  const cAccepted = await page.request.post(`${ARTICLES}/${c.id}/enrichment/retry`, {
    headers, data: { failure_version: c.enrichment_summary.failure_version },
  });
  expect(cAccepted.status()).toBe(202);
  await expect.poll(async () => (await details(c.id)).status).toBe("completed");
  expect(await modelCalls()).toBe(1);

  const responsePromise = page.waitForResponse((response) =>
    response.request().method() === "POST" && new URL(response.url()).pathname === BATCHES,
  );
  await submit.click();
  const response = await responsePromise;
  expect(response.status()).toBe(202);
  expect(response.request().postDataJSON()).toEqual({ articles: [a, b, c].map((item) => ({
    article_id: item.id, failure_version: item.enrichment_summary.failure_version,
  })) });
  const outcome = page.getByRole("region", { name: "摘要补跑结果" });
  await expect(outcome.getByText("本次已排队 2 篇", { exact: true })).toBeVisible();
  await expect(outcome.getByText(/跳过 1 篇/)).toBeVisible();
  const finished = "成功 1 篇 · 失败 1 篇 · 跳过 1 篇";
  await expect(outcome.getByText(finished)).toBeVisible({ timeout: 15_000 });
  await expect(outcome.getByRole("listitem").filter({ hasText: "补跑样本 B" })).toContainText("共享加工已暂停（当前共享日限额为 0），请联系管理员调整后再试。");
  await expect(outcome.getByRole("listitem").filter({ hasText: "补跑样本 C" })).toContainText("摘要已完成。");
  expect(submissions).toBe(1);
  expect(await modelCalls()).toBe(2);
  expect(await details(a.id)).toMatchObject({ status: "completed", billed_scope: "user" });
  expect(await details(b.id)).toMatchObject({ status: "failed", billed_scope: "system_shared", error_code: "QUOTA_EXCEEDED" });
  expect(await details(d.id)).toMatchObject({ status: "failed", retry_id: null, failure_version: d.enrichment_summary.failure_version });
  const { id: userId } = await (await page.request.get("/api/v1/auth/me")).json();
  const usageResponse = await page.request.get("/api/v1/admin/llm-usage", { params: { task_type: "enrich" } });
  expect(usageResponse.ok()).toBe(true);
  const usage = (await usageResponse.json()).items;
  expect(usage).toHaveLength(3);
  expect(usage).toEqual(expect.arrayContaining([
    expect.objectContaining({ article_id: a.id, user_id: userId, billed_scope: "user", total_tokens: 23, status: "ok" }),
    expect.objectContaining({ article_id: b.id, user_id: null, billed_scope: "system_shared", total_tokens: 0, status: "quota_blocked" }),
    expect.objectContaining({ article_id: c.id, user_id: userId, billed_scope: "user", total_tokens: 23, status: "ok" }),
  ]));

  await expect(page).toHaveURL(/summary_batch=/);
  await page.reload();
  await expect(outcome.getByText(finished)).toBeVisible();
  await expect(outcome.getByText(/共享加工已暂停（当前共享日限额为 0）/)).toBeVisible();
  const screenshot = info.outputPath("batch-final-dark-1440.png");
  await page.screenshot({ path: screenshot });
  await info.attach("终态 · 深色 · 1440×900", { path: screenshot, contentType: "image/png" });
});
