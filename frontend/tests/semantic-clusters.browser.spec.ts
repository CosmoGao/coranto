import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";

const PRIMARY = "地铁新增机场夜间接驳班次";
const DUPLICATE = "周五起机场线加开夜间接驳";
const OTHER = "城市公开慢行路网征求意见稿";
const SIZES = [[1440, 900], [390, 844]] as const;
const THEMES = ["light", "dark"] as const;

test.beforeEach(() => {
  test.skip(process.env.CORANTO_SEMANTIC_FIXTURES !== "1", "需启动独立验收库和本地 Mock 模型。");
});

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("邮箱或用户名").fill("fixture-semantic");
  await page.getByLabel(/^密码/).fill("fixture-semantic-password");
  await page.getByRole("button", { name: "登录", exact: true }).press("Enter");
  await expect(page.getByRole("heading", { name: "阅读器", exact: true })).toBeVisible();
}

async function shot(page: Page, info: TestInfo, state: string) {
  await page.screenshot({ path: info.outputPath(state + ".png"), animations: "disabled" });
}

async function accessibility(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function reflow(page: Page) {
  const geometry = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const shell = document.querySelector(innerWidth < 1200 ? ".mobile-header" : ".sidebar-brand")!;
    const before = shell.getBoundingClientRect().y;
    main.scrollTop = main.scrollHeight;
    const shift = shell.getBoundingClientRect().y - before;
    main.scrollTop = 0;
    return {
      shift, documentScroll: document.scrollingElement?.scrollTop,
      documentOverflow: document.documentElement.scrollWidth - innerWidth,
      mainOverflow: main.scrollWidth - main.clientWidth,
      font: getComputedStyle(document.body).fontSize,
      lineHeight: getComputedStyle(document.body).lineHeight,
      mobile: innerWidth < 768,
    };
  });
  expect(geometry.shift).toBe(0);
  expect(geometry.documentScroll).toBe(0);
  expect(geometry.documentOverflow).toBeLessThanOrEqual(1);
  expect(geometry.mainOverflow).toBeLessThanOrEqual(1);
  expect(geometry.font).toBe(geometry.mobile ? "16px" : "14px");
  expect(geometry.lineHeight).toBe(geometry.mobile ? "24px" : "22px");
}

async function choose(page: Page, name: string, value: string) {
  const select = page.getByRole("combobox", { name });
  await select.press("Enter");
  await page.getByRole("option", { name: value, exact: true }).press("Enter");
  await expect(select).toContainText(value);
}

async function focusInside(page: Page, dialog: Locator) {
  await page.keyboard.press("Shift+Tab");
  await expect(dialog.locator(":focus")).toHaveCount(1);
  await page.keyboard.press("Tab");
  await expect(dialog.locator(":focus")).toHaveCount(1);
}

for (const theme of THEMES) {
  for (const [width, height] of SIZES) {
    test(`${theme} ${width}×${height} 的模型配置、用量、阅读器和事件对比`, async ({ page, baseURL }, info) => {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await login(page);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect((await page.request.delete("/api/v1/basket", { headers: { Origin: baseURL! } })).ok()).toBeTruthy();

      await page.goto("/admin?tab=llm-providers");
      const edit = page.getByRole("button", { name: "编辑向量服务 本地向量验收" });
      await edit.press("Enter");
      const settings = page.getByRole("dialog", { name: "编辑向量模型服务" });
      const embedding = settings.getByRole("textbox", { name: "向量模型 ID" });
      await expect(embedding).toHaveValue("embedding-fallback");
      await embedding.focus();
      await expect(embedding).toBeInViewport();
      await accessibility(page);
      await shot(page, info, "01-provider-form");
      await focusInside(page, settings);
      await settings.getByRole("button", { name: "保存向量服务" }).press("Enter");
      await expect(settings).toHaveCount(0);
      await expect(edit).toBeFocused();
      await page.getByRole("button", { name: "测试连接" }).press("Enter");
      await expect(page.getByText(/向量模型可用/)).toBeVisible();
      await expect(page.getByText(/聊天模型连接成功/)).toHaveCount(0);
      await reflow(page);
      await shot(page, info, "02-provider-probe");

      await page.goto("/admin?tab=llm-usage");
      await choose(page, "计费归属", "共享加工");
      await choose(page, "任务类型", "文章向量化");
      await choose(page, "模型档位", "向量模型");
      await page.getByRole("button", { name: "应用", exact: true }).press("Enter");
      const usage = page.getByRole("table", { name: "模型调用及配额拦截记录" });
      await expect(usage.getByRole("row")).toHaveCount(5);
      await expect(usage.getByRole("cell", { name: /文章向量化 向量模型/ }).first()).toBeVisible();
      await reflow(page);
      await accessibility(page);
      await usage.scrollIntoViewIfNeeded();
      await shot(page, info, "03-embedding-usage");

      await page.goto("/reader");
      const list = page.getByRole("region", { name: "文章列表" });
      await expect(list.getByText("共 3 篇")).toBeVisible();
      await page.getByRole("button", { name: width < 1200 ? /筛选与来源/ : /来源与标签/ }).click();
      const dedupe = page.getByRole("checkbox", { name: "合并近似重复" });
      await dedupe.focus();
      await dedupe.press("Space");
      await expect(list.getByText("共 2 篇")).toBeVisible();
      await expect(list.getByText(DUPLICATE)).toHaveCount(0);
      await expect(list.getByText("关联 2 个来源")).toBeVisible();
      await reflow(page);
      await accessibility(page);
      await shot(page, info, "04-reader-dedupe");
      const primary = list.getByRole("button", { name: new RegExp(PRIMARY) });
      await primary.press("Enter");
      const related = page.getByRole("region", { name: "关联事件与多源报道" });
      const story = related.getByRole("link", { name: DUPLICATE });
      await story.scrollIntoViewIfNeeded();
      await expect(related.getByText(/^通勤观察 ·/)).toBeVisible();
      await accessibility(page);
      await shot(page, info, "05-reader-related");
      await related.getByRole("button", { name: "加入选材篮 " + DUPLICATE }).press("Enter");
      await expect(related.getByRole("button", { name: "移出选材篮 " + DUPLICATE })).toBeVisible();
      await story.press("Enter");
      await expect(page.getByRole("heading", { name: DUPLICATE, exact: true })).toBeFocused();
      if (width < 1200) {
        await page.keyboard.press("Escape");
        await expect(primary).toBeFocused();
      }
      await list.getByRole("button", { name: new RegExp(OTHER) }).press("Enter");
      await expect(page.getByText("这篇文章暂时没有可用的向量。")).toBeVisible();

      await page.goto("/wall");
      const hotspots = page.getByRole("region", { name: "热点事件" });
      const event = hotspots.getByRole("button", { name: new RegExp(PRIMARY) });
      await event.scrollIntoViewIfNeeded();
      await expect(event.getByText("2 个来源")).toBeVisible();
      expect((await event.boundingBox())?.height).toBeGreaterThanOrEqual(width < 768 ? 44 : 36);
      await accessibility(page);
      await shot(page, info, "06-wall-events");
      await event.press("Enter");
      const comparison = page.getByRole("dialog", { name: "多源报道对比" });
      await expect(comparison.getByText("2 个来源 · 2 篇报道")).toBeVisible();
      await expect(comparison.getByRole("link", { name: DUPLICATE })).toBeVisible();
      const addAll = comparison.getByRole("button", { name: "整簇加入选材篮" });
      await expect(addAll).toBeInViewport();
      await accessibility(page);
      await shot(page, info, "07-wall-comparison");
      await focusInside(page, comparison);
      await addAll.press("Enter");
      await expect(comparison.getByRole("button", { name: "整簇已在选材篮" })).toBeDisabled();
      await page.keyboard.press("Escape");
      await expect(event).toBeFocused();
      await expect(page.getByRole("button", { name: "报告选材篮 2 篇" })).toBeVisible();
    });
  }
}

test("热点事件局部失败后可用键盘重试", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/wall/clusters?*", (route) => route.fulfill({
    status: 502,
    json: { error: { code: "TEST_UNAVAILABLE", message: "事件暂时无法读取。" } },
  }), { times: 1 });
  await page.goto("/wall");
  const hotspots = page.getByRole("region", { name: "热点事件" });
  await expect(hotspots.getByText("热点事件加载失败")).toBeVisible();
  await expect(page.getByRole("heading", { name: "卡片墙" })).toBeVisible();
  await hotspots.getByRole("button", { name: "重试热点事件" }).press("Enter");
  await expect(hotspots.getByRole("button", { name: new RegExp(PRIMARY) })).toBeVisible();
});

test("中间视口和 200% / 400% 浏览器缩放下保持重排", async ({ page, baseURL }, info) => {
  await login(page);
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme });
    for (const [width, height] of [[1024, 768], [768, 1024], [320, 720]]) {
      await page.setViewportSize({ width, height });
      for (const path of ["/admin?tab=llm-providers", "/admin?tab=llm-usage", "/reader", "/wall"]) {
        await page.goto(path);
        await expect(page.locator("main h1")).toBeVisible();
        await reflow(page);
      }
    }
  }

  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "Coranto 缩放验收", version: "1.0", manifest_version: 3, permissions: ["tabs"],
    background: { service_worker: "worker.js" },
  }));
  await writeFile(extension + "/worker.js", "chrome.runtime.onInstalled.addListener(() => {});");
  const browser = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension, "--window-size=1280,960"],
  });
  try {
    await browser.addCookies(await page.context().cookies());
    const zoomed = browser.pages()[0];
    await zoomed.goto(baseURL + "/wall");
    const worker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker");
    const initial = await zoomed.evaluate(() => devicePixelRatio);
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ baseURL, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const target = (await chrome.tabs.query({})).find((tab) => tab.url?.startsWith(baseURL));
        if (!target) throw new Error("缺少缩放验收页面");
        await chrome.tabs.setZoom(target.id, factor);
      }, { baseURL: baseURL!, factor });
      await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(initial * factor);
      for (const theme of THEMES) {
        await zoomed.emulateMedia({ colorScheme: theme });
        for (const path of ["/admin?tab=llm-providers", "/admin?tab=llm-usage", "/reader", "/wall"]) {
          await zoomed.goto(baseURL + path);
          await expect(zoomed.locator("main h1")).toBeVisible();
          if (path === "/admin?tab=llm-providers") {
            const edit = zoomed.getByRole("button", { name: "编辑向量服务 本地向量验收" });
            await edit.press("Enter");
            const editor = zoomed.getByRole("dialog", { name: "编辑向量模型服务" });
            const last = editor.getByRole("checkbox", { name: "设为全局默认" });
            await last.focus();
            await last.scrollIntoViewIfNeeded();
            await expect(last).toBeInViewport({ ratio: 1 });
            await expect(editor.getByRole("button", { name: "保存向量服务" })).toBeInViewport({ ratio: 1 });
            expect(await editor.locator(".overlay-body").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
            await shot(zoomed, info, `vector-${factor}x-${theme}`);
            await zoomed.keyboard.press("Escape");
            await expect(edit).toBeFocused();
          }
          await reflow(zoomed);
        }
        const event = zoomed.getByRole("region", { name: "热点事件" })
          .getByRole("button", { name: new RegExp(PRIMARY) });
        await event.press("Enter");
        const drawer = zoomed.getByRole("dialog", { name: "多源报道对比" });
        await expect(drawer.getByRole("link", { name: DUPLICATE })).toBeVisible();
        await expect(drawer.getByRole("button", { name: /整簇/ })).toBeInViewport();
        await zoomed.keyboard.press("Escape");
        await expect(event).toBeFocused();
      }
    }
  } finally {
    await browser.close();
  }
});

test("在独立验收库中创建纯向量服务并核对探测与删除", async ({ page }) => {
  await login(page);
  await page.goto("/admin?tab=llm-providers");
  await expect(page.getByText("暂无对话模型服务")).toBeVisible();
  const add = page.getByRole("button", { name: "新建向量模型服务" });
  const editor = page.getByRole("dialog", { name: /向量模型服务/ });
  const save = editor.getByRole("button", { name: "保存向量服务" });
  await add.press("Enter");
  await editor.getByRole("textbox", { name: "名称" }).fill("目录验收");
  await editor.getByRole("textbox", { name: "API Base URL" }).fill(process.env.CORANTO_E2E_LLM_URL!);
  await editor.getByLabel("API Key", { exact: true }).fill("local-llm-fixture-credential");
  await editor.getByRole("button", { name: "获取模型列表" }).press("Enter");
  const picker = editor.getByRole("combobox", { name: "向量模型 ID", exact: true });
  await picker.press("ArrowDown");
  await expect(editor.getByRole("option").first()).toHaveText("bge-fixture");
  await picker.press("Enter");
  await editor.getByRole("checkbox", { name: "设为全局默认" }).press("Space");
  await save.press("Enter");
  await expect(add).toBeFocused();
  const list = page.getByRole("list", { name: "向量模型服务列表" });
  const row = list.getByRole("listitem").filter({ hasText: "目录验收" });
  await expect(row.getByText("全局默认")).toBeVisible();
  const probe = row.getByRole("button", { name: /测试连接/ });
  await probe.press("Enter");
  await expect(row.getByRole("status")).toContainText("1536 维");
  const edit = row.getByRole("button", { name: "编辑向量服务 目录验收" });
  await edit.press("Enter");
  await expect(editor.getByLabel("API Key", { exact: true })).toHaveValue("");
  await editor.getByRole("textbox", { name: "向量模型 ID" }).fill("embedding-short");
  await editor.getByRole("checkbox", { name: "启用向量服务" }).press("Space");
  await save.press("Enter");
  await expect(edit).toBeFocused();
  await expect(row.getByText("已停用")).toBeVisible();
  await expect(list.getByText("全局默认")).toHaveCount(0);
  await probe.press("Enter");
  await expect(row.getByRole("status")).toContainText("实测 2 维");
  await row.getByRole("button", { name: "删除向量服务 目录验收" }).press("Enter");
  await page.getByRole("button", { name: "删除向量模型服务" }).press("Enter");
  await expect(add).toBeFocused();
  await expect(row).toHaveCount(0);
  await expect(list.getByRole("listitem")).toHaveCount(1);
});
