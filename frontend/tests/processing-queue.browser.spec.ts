import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const MEMBER_USER = {
  ...FIXTURE_USER,
  id: "019abc00-0000-7000-8000-000000000009",
  username: "member-queue",
  email: "member-queue@example.com",
  display_name: "普通成员",
  role: "member" as const,
};

const SHARED_ART_ID = "019abc10-0000-7000-8000-000000000001";
const WAITING_ART_ID = "019abc10-0000-7000-8000-000000000002";
const EMBED_ART_ID = "019abc10-0000-7000-8000-000000000003";
const FAILED_ART_ID = "019abc10-0000-7000-8000-000000000004";
const MEMBER_PRIVATE_ID = "019abc10-0000-7000-8000-000000000005";

async function mockQueueFixtures(page: Page, role: "admin" | "member") {
  const adminRequestedEndpoints: string[] = [];
  let cancelledWaiting = false;
  let retriedFailed = false;

  const currentUser = role === "admin" ? FIXTURE_USER : MEMBER_USER;
  const buildItems = () => {
    const items = [
      {
        id: `enrich:${SHARED_ART_ID}:zh-CN`,
        task_type: "enrich",
        article_id: SHARED_ART_ID,
        article_title: "正在加工中的共享情报",
        source_title: FIXTURE_SOURCE.title,
        article_accessible: true,
        target_lang: "zh-CN",
        status: "processing",
        queue_state: "processing",
        billed_scope: "system_shared",
        retry_billed_scope: null,
        failure_version: null,
        waiting_since: null,
        defer_count: 0,
        error_code: null,
        error_message: null,
        can_retry: false,
        can_cancel: false,
        action_hint: "执行中的任务不可中止。",
        created_at: TIME,
        updated_at: TIME,
      },
      ...(!cancelledWaiting ? [{
        id: `enrich:${WAITING_ART_ID}:zh-CN`,
        task_type: "enrich",
        article_id: WAITING_ART_ID,
        article_title: "等待 CLI 槽位排队的文章",
        source_title: FIXTURE_SOURCE.title,
        article_accessible: true,
        target_lang: "zh-CN",
        status: "pending",
        queue_state: "waiting_slot",
        billed_scope: role === "admin" ? "system_shared" : "user",
        retry_billed_scope: null,
        failure_version: null,
        waiting_since: TIME,
        defer_count: 4,
        error_code: null,
        error_message: null,
        can_retry: false,
        can_cancel: true,
        action_hint: null,
        created_at: TIME,
        updated_at: TIME,
      }] : []),
      {
        id: `embed:${EMBED_ART_ID}:`,
        task_type: "embed",
        article_id: EMBED_ART_ID,
        article_title: "等待摘要完成的向量化任务",
        source_title: FIXTURE_SOURCE.title,
        article_accessible: true,
        target_lang: null,
        status: "pending",
        queue_state: "waiting_enrichment",
        billed_scope: "system_shared",
        retry_billed_scope: null,
        failure_version: null,
        waiting_since: null,
        defer_count: 0,
        error_code: null,
        error_message: null,
        can_retry: false,
        can_cancel: role === "admin",
        action_hint: role === "admin" ? null : "共享文章向量化仅限管理员取消。",
        created_at: TIME,
        updated_at: TIME,
      },
      ...(!retriedFailed ? [{
        id: `enrich:${FAILED_ART_ID}:zh-CN`,
        task_type: "enrich",
        article_id: FAILED_ART_ID,
        article_title: "共享自动摘要失败样本",
        source_title: FIXTURE_SOURCE.title,
        article_accessible: true,
        target_lang: "zh-CN",
        status: "failed",
        queue_state: "failed",
        billed_scope: "system_shared",
        retry_billed_scope: role === "admin" ? "system_shared" : null,
        failure_version: "019abc10-0000-7000-8000-000000000099",
        waiting_since: null,
        defer_count: 0,
        error_code: "AI_TIMEOUT",
        error_message: "模型任务超时，可稍后重试。",
        can_retry: role === "admin",
        can_cancel: false,
        action_hint: role === "admin" ? null : "共享文章摘要由管理员补跑，或在阅读器按需使用个人配额生成。",
        created_at: TIME,
        updated_at: TIME,
      }] : []),
      ...(role === "member" ? [{
        id: `enrich:${MEMBER_PRIVATE_ID}:zh-CN`,
        task_type: "enrich",
        article_id: MEMBER_PRIVATE_ID,
        article_title: "普通成员绝密私有文章",
        source_title: "成员私有信源",
        article_accessible: true,
        target_lang: "zh-CN",
        status: "failed",
        queue_state: "failed",
        billed_scope: "user",
        retry_billed_scope: "user",
        failure_version: "019abc10-0000-7000-8000-000000000088",
        waiting_since: null,
        defer_count: 0,
        error_code: "AI_FAILED",
        error_message: "私有摘要失败，可自行重试。",
        can_retry: true,
        can_cancel: false,
        action_hint: null,
        created_at: TIME,
        updated_at: TIME,
      }] : []),
    ];
    return items;
  };

  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.slice(7);
    if (path.startsWith("/admin/")) adminRequestedEndpoints.push(path);
    const json = (value: unknown, status = 200) => route.fulfill({ json: value, status });

    if (path === "/auth/me") return json(currentUser);
    if (path === "/auth/me/preferences" && req.method() === "PATCH") {
      const body = req.postDataJSON() as { theme_preference?: "system" | "light" | "dark" };
      return json({ ...currentUser, theme_preference: body.theme_preference ?? currentUser.theme_preference });
    }
    if (path === "/version") return json({ version: "fixture", commit: "fixture" });
    if (path === "/basket") return json({ items: [], limit: 200 });
    if (path === "/sources") {
      return json({ items: [FIXTURE_SOURCE], total: 1, page: 1, page_size: 100, has_next: false });
    }
    if (path === "/articles") {
      return json({
        items: [{
          id: SHARED_ART_ID,
          source_id: SOURCE_ID,
          source_title: FIXTURE_SOURCE.title,
          title: "正在加工中的共享情报",
          title_translated: null,
          one_liner: null,
          importance_score: null,
          published_at: TIME,
          fetched_at: TIME,
          tags: [],
          state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
        }],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      });
    }
    if (path === `/articles/${SHARED_ART_ID}`) {
      return json({
        id: SHARED_ART_ID,
        source_id: SOURCE_ID,
        source_title: FIXTURE_SOURCE.title,
        title: "正在加工中的共享情报",
        title_translated: null,
        one_liner: null,
        importance_score: null,
        published_at: TIME,
        fetched_at: TIME,
        tags: [],
        language: "en",
        original_url: "https://example.test/shared",
        author: null,
        content_markdown: "Article content.",
        can_generate_enrichment: false,
        state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
        enrichment: {
          target_lang: "zh-CN",
          status: "processing",
          billed_scope: "system_shared",
          failure_version: null,
          can_retry: false,
          title_translated: null,
          one_liner: null,
          key_points: [],
          suggested_tags: [],
          importance_score: null,
          error_message: null,
          previous_error_message: null,
          retry_id: null,
        },
        translation: {
          status: "not_requested",
          target_lang: "zh-CN",
          segments_json: [],
          translated_markdown: null,
          completed_parts: 0,
          error_code: null,
          error_message: null,
        },
      });
    }
    if (path.endsWith("/related")) return json({ items: [], embedding_available: false, cluster: null });
    if (path === "/processing-queue/summary") {
      const items = buildItems();
      const pending = items.filter((i) => i.status === "pending").length;
      const waitingSlot = items.filter((i) => i.queue_state === "waiting_slot").length;
      const processing = items.filter((i) => i.status === "processing").length;
      const failed = items.filter((i) => i.status === "failed").length;
      return json({
        counts: {
          pending,
          waiting_slot: waitingSlot,
          processing,
          failed,
          active: pending + processing,
          by_type: {
            enrich: { pending: cancelledWaiting ? 0 : 1, waiting_slot: waitingSlot, processing, failed, active: processing + (cancelledWaiting ? 0 : 1) },
            translate: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
            embed: { pending: 1, waiting_slot: 0, processing: 0, failed: 0, active: 1 },
          },
        },
        runtime: {
          provider_mode: "cli_native",
          embedding_configured: true,
          cli_slots: {
            available: true,
            global_active: 1,
            global_limit: 2,
            provider_active: 1,
            provider_limit: 1,
            degraded_reason: null,
          },
        },
        can_write: true,
      });
    }
    if (path === "/processing-queue/items") {
      const typeFilter = url.searchParams.get("task_type");
      const statusFilter = url.searchParams.get("status") ?? "all";
      const filtered = buildItems().filter((item) => {
        if (typeFilter && item.task_type !== typeFilter) return false;
        if (statusFilter === "active") return item.status === "pending" || item.status === "processing";
        if (statusFilter !== "all" && item.status !== statusFilter) return false;
        return true;
      });
      return json({ items: filtered, total: filtered.length, page: 1, page_size: 20, has_next: false });
    }
    if (path === "/processing-queue/batches") {
      return json({
        items: [{
          batch_id: "019abc11-0000-7000-8000-000000000001",
          target_lang: "zh-CN",
          created_at: TIME,
          queued: 2,
          remaining: 0,
          succeeded: 1,
          failed: 0,
          skipped: 0,
          cancelled: 1,
          entries: [{
            position: 1,
            status: "cancelled",
            article_id: WAITING_ART_ID,
            title: "等待 CLI 槽位排队的文章",
            billed_scope: "user",
            reason_code: "TASK_CANCELLED",
            reason_message: "已在加工队列中取消。",
            article_accessible: true,
          }],
        }],
      });
    }
    if (path === "/processing-queue/cancel" && req.method() === "POST") {
      cancelledWaiting = true;
      return json({
        cancelled: 1,
        skipped: 0,
        results: [{ task_type: "enrich", article_id: WAITING_ART_ID, target_lang: "zh-CN", outcome: "cancelled", reason_code: null, reason_message: null }],
      });
    }
    if (path === "/processing-queue/retry-failed/preview" && req.method() === "POST") {
      return json({
        total_failed: role === "admin" ? 1 : 2,
        eligible: 1,
        capped_limit: 500,
        truncated: false,
        user_billed: role === "admin" ? 0 : 1,
        shared_billed: role === "admin" ? 1 : 0,
        skipped_permission: role === "admin" ? 0 : 1,
        skipped_unavailable: 0,
        by_type: {
          enrich: {
            total_failed: role === "admin" ? 1 : 2,
            eligible: 1,
            user_billed: role === "admin" ? 0 : 1,
            shared_billed: role === "admin" ? 1 : 0,
            skipped_permission: role === "admin" ? 0 : 1,
            skipped_unavailable: 0,
          },
          translate: { total_failed: 0, eligible: 0, user_billed: 0, shared_billed: 0, skipped_permission: 0, skipped_unavailable: 0 },
          embed: { total_failed: 0, eligible: 0, user_billed: 0, shared_billed: 0, skipped_permission: 0, skipped_unavailable: 0 },
        },
      });
    }
    if (path === "/processing-queue/retry-failed" && req.method() === "POST") {
      retriedFailed = true;
      return json({
        queued: 1,
        skipped: role === "admin" ? 0 : 1,
        skipped_permission: role === "admin" ? 0 : 1,
        skipped_unavailable: 0,
        skipped_quota: 0,
        user_billed: role === "admin" ? 0 : 1,
        shared_billed: role === "admin" ? 1 : 0,
        capped_limit: 500,
        truncated: false,
        batch_ids: [],
      }, 202);
    }
    return json([]);
  });

  return { adminRequestedEndpoints };
}

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let i = 0; i < 80; i++) {
    if (await target.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function auditDrawer(page: Page, info: TestInfo, width: number, name: string) {
  const { violations } = await new AxeBuilder({ page })
    .include('[role="dialog"]')
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  if (width === 1440 || width === 390) {
    await page.screenshot({ path: info.outputPath(`${name}.png`), animations: "disabled" });
  }
}

for (const [width, height] of [[1440, 900], [1280, 800], [390, 844], [320, 720]]) {
  test.describe(`加工队列抽屉 · ${width}×${height}`, () => {
    test.use({ viewport: { width, height }, hasTouch: width <= 390, reducedMotion: "reduce" });

    for (const theme of ["light", "dark"] as const) {
      test(`${theme} 主题下入口、抽屉、键盘可达性与取消/重试闭环`, async ({ page }, info) => {
        const pageErrors: string[] = [];
        page.on("pageerror", (err) => pageErrors.push(err.message));
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        const { adminRequestedEndpoints } = await mockQueueFixtures(page, "admin");

        await page.goto("/reader");
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);

        const trigger = width >= 1200
          ? page.getByTestId("queue-trigger-sidebar")
          : page.getByTestId("queue-trigger-mobile");
        await expect(trigger).toBeVisible();
        await expect(trigger).toHaveAccessibleName("加工队列，3 项活跃，1 项失败");
        await expect(trigger.locator(".queue-trigger-failed-dot")).toBeVisible();

        // 整页级 WCAG 2.1 AA（显式覆盖 failed > 0 时的桌面侧栏与移动顶栏入口，清零 label-content-name-mismatch）
        if (width === 1440 || width === 390) {
          const { violations } = await new AxeBuilder({ page })
            .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
            .analyze();
          expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([]);
        }

        if (width === 1440) {
          // 验证侧栏底部总高度压至 ~110–130px，且品牌印徽尺寸 >= 24px
          const footerHeight = await page.evaluate(() => {
            const actions = document.querySelector(".sidebar .account-actions");
            const version = document.querySelector(".sidebar .build-version");
            if (!actions || !version) return 0;
            return Math.round(actions.getBoundingClientRect().height + version.getBoundingClientRect().height);
          });
          expect(footerHeight).toBeGreaterThanOrEqual(105);
          expect(footerHeight).toBeLessThanOrEqual(135);

          const markBox = (await page.locator(".sidebar .brand-mark").boundingBox())!;
          expect(markBox.width).toBeGreaterThanOrEqual(24);
          expect(markBox.height).toBeGreaterThanOrEqual(24);
          await page.screenshot({ path: info.outputPath(`sidebar-editorial-${theme}-${width}.png`), animations: "disabled" });
        }

        if (width < 768) {
          const box = (await trigger.boundingBox())!;
          expect(box.height).toBeGreaterThanOrEqual(44);
          expect(box.width).toBeGreaterThanOrEqual(44);
          expect(box.x + box.width).toBeLessThanOrEqual(width + 1);
        }

        // 键盘打开抽屉并检查无障碍与视觉
        await tabTo(page, trigger);
        await page.keyboard.press("Enter");
        const drawer = page.getByRole("dialog", { name: "加工队列" });
        await expect(drawer).toBeVisible();
        await expect(drawer.getByText(/原生 CLI 并发：运行中 1 \/ 全局上限 2/)).toBeVisible();
        await expect(drawer.getByText("等待槽位中", { exact: true })).toBeVisible();
        await expect(drawer.getByText("等待摘要", { exact: true })).toBeVisible();
        await expect(drawer.getByText("普通成员绝密私有文章")).toHaveCount(0);
        await auditDrawer(page, info, width, `queue-admin-${theme}-${width}`);

        // 取消排队中任务后立即移出队列
        await drawer.getByRole("button", { name: "取消排队 等待 CLI 槽位排队的文章" }).click();
        await expect(
          drawer.getByRole("list", { name: "加工任务列表" }).getByRole("link", { name: "等待 CLI 槽位排队的文章" }),
        ).toHaveCount(0);

        // 一键重试全部失败弹层
        await drawer.getByRole("button", { name: "一键重试全部失败" }).click();
        const confirm = page.getByRole("dialog", { name: "一键重试全部失败" });
        await expect(confirm).toBeVisible();
        await expect(confirm.getByRole("button", { name: "取消" })).toBeFocused();
        await expect(confirm.getByText(/个人配额 0 项 · 共享预算 1 项/)).toBeVisible();
        await confirm.getByRole("button", { name: "确认重试" }).click();
        await expect(confirm).toHaveCount(0);

        // Escape 关闭抽屉并正确恢复焦点
        await page.keyboard.press("Escape");
        await expect(drawer).toHaveCount(0);
        await expect(trigger).toBeFocused();

        expect(adminRequestedEndpoints).toEqual([]);
        expect(pageErrors).toEqual([]);
      });
    }
  });
}

test("双账号隔离：普通成员可见个人私有失败与脱敏 CLI 槽位，不可重试共享预算且不调管理员接口", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { adminRequestedEndpoints } = await mockQueueFixtures(page, "member");
  await page.goto("/reader");

  // 主导航普通成员 5 项（隐藏系统管理），不额外新增导航项
  const navLinks = page.getByRole("navigation", { name: "主导航" }).getByRole("link");
  await expect(navLinks).toHaveCount(5);

  await page.getByTestId("queue-trigger-sidebar").click();
  const drawer = page.getByRole("dialog", { name: "加工队列" });
  await expect(drawer.getByText(/原生 CLI 并发：运行中 1 \/ 全局上限 2/)).toBeVisible();
  await expect(drawer.getByRole("link", { name: "普通成员绝密私有文章" })).toBeVisible();
  await expect(drawer.getByText("共享文章摘要由管理员补跑，或在阅读器按需使用个人配额生成。")).toBeVisible();
  await expect(drawer.getByRole("button", { name: "重试 共享自动摘要失败样本" })).toHaveCount(0);
  await expect(drawer.getByRole("button", { name: "重试 普通成员绝密私有文章" })).toBeVisible();

  await drawer.getByRole("button", { name: "一键重试全部失败" }).click();
  const confirm = page.getByRole("dialog", { name: "一键重试全部失败" });
  await expect(confirm.getByText(/个人配额 1 项 · 共享预算 0 项/)).toBeVisible();
  await expect(confirm.getByText("因权限跳过 1 项")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(confirm).toHaveCount(0);
  expect(adminRequestedEndpoints).toEqual([]);
});

test("Editorial Gazette 底座：品牌图标静态资源、无边框按钮、紧凑徽标与紧凑主题切换", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const externalRequests: string[] = [];
  page.on("request", (req) => {
    const url = req.url();
    if (!url.startsWith("http://127.0.0.1") && !url.startsWith("http://localhost") && !url.startsWith("data:")) {
      externalRequests.push(url);
    }
  });
  await mockQueueFixtures(page, "admin");
  await page.goto("/reader");

  // 1. 品牌与 Favicon 静态资源直出且无外部 CDN 请求
  const assets = [
    ["/favicon.svg", "image/svg+xml"],
    ["/favicon-16x16.png", "image/png"],
    ["/favicon-32x32.png", "image/png"],
    ["/apple-touch-icon.png", "image/png"],
    ["/icon-192.png", "image/png"],
    ["/icon-512.png", "image/png"],
    ["/brand/mark.svg", "image/svg+xml"],
    ["/brand/logo-light.svg", "image/svg+xml"],
    ["/brand/logo-dark.svg", "image/svg+xml"],
    ["/site.webmanifest", ""],
  ] as const;
  for (const [assetPath, expectedType] of assets) {
    const res = await page.request.get(assetPath);
    expect(res.status(), assetPath).toBe(200);
    const contentType = res.headers()["content-type"] ?? "";
    expect(contentType, assetPath).not.toContain("text/html");
    if (expectedType) expect(contentType, assetPath).toContain(expectedType);
  }
  expect(externalRequests).toEqual([]);

  // 2. 侧栏紧凑主题切换（三态 + PATCH 持久化）
  const themeTrigger = page.getByRole("combobox", { name: "界面主题" });
  await expect(themeTrigger).toBeVisible();
  const patchPromise = page.waitForRequest((req) => (
    req.url().endsWith("/api/v1/auth/me/preferences") && req.method() === "PATCH"
  ));
  await themeTrigger.click();
  await page.getByRole("option", { name: "深色" }).click();
  const patchReq = await patchPromise;
  expect(patchReq.postDataJSON()).toEqual({ theme_preference: "dark" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await themeTrigger.click();
  await page.getByRole("option", { name: "浅色" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

  // 3. 按钮无浅色实心灰边、ghost 悬停不弹出边框、Badge 为 12px/18px
  const logoutBtn = page.getByRole("button", { name: "退出登录" });
  await logoutBtn.hover();
  await expect(logoutBtn).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");

  await page.getByTestId("queue-trigger-sidebar").click();
  const drawer = page.getByRole("dialog", { name: "加工队列" });
  const badge = drawer.locator(".badge").first();
  await expect(badge).toBeVisible();
  await expect(badge).toHaveCSS("font-size", "12px");
  await expect(badge).toHaveCSS("line-height", "18px");

  await drawer.getByRole("button", { name: "一键重试全部失败" }).click();
  const confirmBtn = page.getByRole("dialog", { name: "一键重试全部失败" }).getByRole("button", { name: "确认重试" });
  await expect(confirmBtn).toBeEnabled();
  await expect(confirmBtn).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");
});

for (const theme of ["light", "dark"] as const) {
  test(`桌面侧栏紧凑主题保存失败态不挤压账号栏且登出不溢出（${theme}）`, async ({ page }, info) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await mockQueueFixtures(page, "admin");
    let failPreferences = true;
    await page.route("**/api/v1/auth/me/preferences", (route) => {
      if (route.request().method() === "PATCH" && failPreferences) {
        return route.fulfill({
          status: 500,
          json: { error: { code: "INTERNAL_ERROR", message: "服务暂不可用，请稍后重试。" } },
        });
      }
      const body = route.request().postDataJSON() as { theme_preference?: "system" | "light" | "dark" };
      return route.fulfill({ json: { ...FIXTURE_USER, theme_preference: body.theme_preference ?? "system" } });
    });

    await page.goto("/reader");
    const sidebar = page.locator(".sidebar");
    const account = sidebar.locator(".sidebar-account");
    const themeTrigger = sidebar.getByRole("combobox", { name: "界面主题" });
    const logoutBtn = sidebar.getByRole("button", { name: "退出登录" });

    const targetOption = theme === "light" ? "深色" : "浅色";
    await themeTrigger.click();
    await page.getByRole("option", { name: targetOption }).click();

    const errorAlert = sidebar.getByRole("alert");
    await expect(errorAlert).toBeVisible();
    await expect(errorAlert).toContainText("服务暂不可用，请稍后重试。");

    // 验证账号栏宽度未受挤压、与主题图标无重叠、登出按钮不越过侧栏右边界、错误在账号行下方且无横向溢出
    const sidebarBox = (await sidebar.boundingBox())!;
    const accountBox = (await account.boundingBox())!;
    const themeBox = (await themeTrigger.boundingBox())!;
    const logoutBox = (await logoutBtn.boundingBox())!;
    const errorBox = (await errorAlert.boundingBox())!;

    expect(accountBox.width).toBeGreaterThanOrEqual(100);
    expect(accountBox.x + accountBox.width).toBeLessThanOrEqual(themeBox.x + 1);
    expect(logoutBox.x + logoutBox.width).toBeLessThanOrEqual(sidebarBox.x + sidebarBox.width);
    expect(errorBox.y).toBeGreaterThanOrEqual(accountBox.y + accountBox.height - 1);
    expect(errorBox.x + errorBox.width).toBeLessThanOrEqual(sidebarBox.x + sidebarBox.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);

    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([]);
    await page.screenshot({ path: info.outputPath(`theme-error-compact-fixed-${theme}.png`), animations: "disabled" });

    // 接口恢复后再次切换，错误自动清除且主题生效
    failPreferences = false;
    await themeTrigger.click();
    await page.getByRole("option", { name: targetOption }).click();
    await expect(errorAlert).toHaveCount(0);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme === "light" ? "dark" : "light");
  });
}
