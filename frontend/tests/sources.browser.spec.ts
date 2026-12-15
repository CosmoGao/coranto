import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, readFile, writeFile } from "node:fs/promises";

const ORIGIN = "https://feed.coranto.test";
const KEY = "local-search-fixture-value";
const credentials = {
  email: "sources-admin@example.com", username: "sources-admin",
  display_name: "观测台编辑", password: "fixture-sources-password",
};
test.use({ actionTimeout: 10_000, navigationTimeout: 15_000 });

async function tabTo(page: Page, control: Locator) {
  await expect(control).toBeVisible();
  for (let index = 0; index < 160; index += 1) {
    if (await control.evaluate((node) => document.activeElement === node)) return;
    await page.keyboard.press("Tab");
  }
  await expect(control).toBeFocused();
}

async function photo(page: Page, info: TestInfo, name: string) {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  await page.screenshot({ path: info.outputPath("screenshots", name + ".png"), animations: "disabled" });
}

async function scan(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map((node) => node.target) }))).toEqual([]);
}

async function setTheme(page: Page, value: "light" | "dark") {
  if ((await page.locator("html").getAttribute("data-theme")) === value) return;
  const nav = page.getByRole("button", { name: "打开导航" });
  const narrow = await nav.isVisible();
  if (narrow) await nav.click();
  await page.getByRole("combobox", { name: "界面主题" }).click();
  const response = page.waitForResponse((item) =>
    item.url().endsWith("/auth/me/preferences") && item.request().method() === "PATCH",
  );
  await page.getByRole("option", { name: value === "light" ? "浅色" : "深色", exact: true }).click();
  expect((await response).ok()).toBe(true);
  await expect(page.locator("html")).toHaveAttribute("data-theme", value);
  if (narrow) await page.keyboard.press("Escape");
}

async function checkFormLayout(page: Page) {
  const last = page.getByLabel("Cookie", { exact: true });
  await last.scrollIntoViewIfNeeded();
  await last.focus();
  const lastBox = (await last.boundingBox())!;
  const footer = (await page.locator(".source-form-footer").boundingBox())!;
  const save = (await page.getByRole("button", { name: "保存", exact: true }).boundingBox())!;
  const cancel = (await page.getByRole("link", { name: "取消", exact: true }).boundingBox())!;
  expect(lastBox.y + lastBox.height).toBeLessThanOrEqual(footer.y);
  expect(save.y + save.height).toBeLessThanOrEqual(await page.evaluate(() => innerHeight));
  expect(cancel.y + cancel.height).toBeLessThanOrEqual(await page.evaluate(() => innerHeight));
  expect(await page.locator(".source-form-scroll").evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
}

async function checkViewport(page: Page, longList: boolean) {
  const dimensions = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const header = document.querySelector(innerWidth < 1200 ? ".mobile-header" : ".sidebar-brand")!;
    const before = header.getBoundingClientRect().top;
    main.scrollTop = main.scrollHeight;
    const after = header.getBoundingClientRect().top;
    const scroll = main.scrollTop;
    main.scrollTop = 0;
    return { width: innerWidth, documentWidth: document.documentElement.scrollWidth,
      bodyOverflow: getComputedStyle(document.body).overflowY, before, after, scroll };
  });
  expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.width + 1);
  expect(dimensions.bodyOverflow).toBe("hidden");
  expect(dimensions.before).toBe(dimensions.after);
  if (longList) expect(dimensions.scroll).toBeGreaterThan(0);
}

async function nativeZoom(page: Page, baseURL: string, info: TestInfo) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "Coranto 缩放验收", version: "1.0", manifest_version: 3, permissions: ["tabs"],
    background: { service_worker: "worker.js" },
  }));
  await writeFile(extension + "/worker.js", "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension, "--window-size=1440,960"],
  });
  try {
    await context.addCookies(await page.context().cookies());
    const zoomed = context.pages()[0];
    await zoomed.goto(baseURL + "/sources/new");
    await expect(zoomed.getByRole("heading", { name: "新增信息源" })).toBeVisible();
    const extensionWorker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    const initial = await zoomed.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await extensionWorker.evaluate(async ({ address, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const tab = (await chrome.tabs.query({})).find((tab) => tab.url?.startsWith(address));
        if (!tab) throw new Error("缺少缩放验收页面");
        await chrome.tabs.setZoom(tab.id, factor);
      }, { address: baseURL, factor });
      await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await zoomed.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      for (const value of ["light", "dark"] as const) {
        await zoomed.evaluate((theme) => { document.documentElement.dataset.theme = theme; }, value);
        await checkFormLayout(zoomed);
        const screenshot = await context.newCDPSession(zoomed);
        const { data } = await screenshot.send("Page.captureScreenshot", { format: "png", fromSurface: true });
        await writeFile(info.outputPath("screenshots", "form-" + value + "-" + factor + "x.png"), Buffer.from(data, "base64"));
        await screenshot.detach();
      }
    }
  } finally {
    await context.close();
  }
}

test("信息源从发现、订阅、手动采集到原文预览，搜索服务凭据只写", async ({ page, baseURL }, info) => {
  test.skip(process.env.CORANTO_SOURCE_FIXTURES !== "1", "需启动采集网络夹具及独立数据库。");
  const headers = { Origin: baseURL! };
  const initialized = await page.request.post("/api/v1/auth/setup", { data: credentials, headers });
  expect(initialized.status()).toBe(201);
  await page.goto("/sources");
  await expect(page.getByText("此页暂无信息源")).toBeVisible();
  await tabTo(page, page.getByRole("link", { name: "新增信息源" }));
  await page.keyboard.press("Enter");
  const address = page.getByLabel("发现 Feed 的网址");
  await tabTo(page, address);
  await page.keyboard.insertText("http://127.0.0.1/feed");
  await page.keyboard.press("Enter");
  await expect(page.getByText("此网络目标不在允许访问的范围内。")).toBeVisible();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText(ORIGIN);
  await page.keyboard.press("Enter");
  const candidate = page.getByRole("button", { name: "轨道观测 Feed · RSS" });
  await tabTo(page, candidate);
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Feed 地址")).toHaveValue(ORIGIN + "/feed.xml");
  const save = page.getByRole("button", { name: "保存", exact: true });
  await tabTo(page, save);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/sources$/);

  const opmlSource = "手动采集观测";
  const importedBytes = Buffer.from(
    '<opml version="2.0"><body><outline text="观测组"><outline text="' + opmlSource
    + '" xmlUrl="' + ORIGIN + '/manual.xml"/></outline></body></opml>',
  );
  const moreActions = page.getByRole("button", { name: "更多操作", exact: true });
  await tabTo(page, moreActions);
  await page.keyboard.press("Enter");
  const importer = page.getByRole("menuitem", { name: "OPML 导入" });
  await expect(page.getByRole("menuitem", { name: "订阅分组" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(importer).toBeFocused();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "导入 OPML" });
  await dialog.getByLabel("OPML 文件").setInputFiles({ name: "observations.opml", mimeType: "text/xml", buffer: importedBytes });
  await tabTo(page, dialog.getByRole("button", { name: "导入", exact: true }));
  await page.keyboard.press("Enter");
  await expect(dialog.getByText("新增 1 条，已订阅 0 条，跳过 0 条。")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(moreActions).toBeFocused();

  await moreActions.click();
  await page.getByRole("menuitem", { name: "OPML 导出" }).click();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载 OPML" }).click();
  const download = await downloaded;
  expect(download.suggestedFilename()).toBe("coranto-subscriptions.opml");
  const xml = await readFile((await download.path())!, "utf8");
  expect(xml).toContain('version="2.0"');
  expect(xml).toContain("观测组");
  expect(xml).toContain("/manual.xml");
  await page.keyboard.press("Escape");
  await expect(moreActions).toBeFocused();

  await expect.poll(async () => {
    const r = await page.request.get("/api/v1/sources");
    return (await r.json()).items.find(({ title }: { title: string }) => title === opmlSource)?.article_count;
  }, { timeout: 20_000 }).toBe(1);
  const readManual = async () => {
    const r = await page.request.get("/api/v1/sources");
    return (await r.json()).items.find(({ title }: { title: string }) => title === opmlSource);
  };
  const initialFetch = Date.parse((await readManual()).last_fetched_at);

  await page.goto("/admin");
  await tabTo(page, page.getByRole("tab", { name: "用户与日配额" }));
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Search Provider 配置" })).toBeFocused();
  await page.getByRole("button", { name: "新增搜索服务" }).click();
  const editor = page.getByRole("dialog", { name: "新增搜索服务" });
  await editor.getByLabel("服务名称").fill("观测搜索");
  await editor.getByLabel("服务地址").fill("https://search.coranto.test");
  await editor.getByLabel("API Key", { exact: true }).fill(KEY);
  await editor.getByRole("checkbox", { name: "设为默认搜索服务" }).check();
  await editor.getByRole("button", { name: "保存" }).click();
  await expect(page.getByText("凭据已配置", { exact: false })).toBeVisible();
  await page.reload();
  const providerEdit = page.getByRole("button", { name: "编辑 观测搜索" });
  await providerEdit.click();
  await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("");
  await expect(page.getByRole("checkbox", { name: "清空已保存的 API Key" })).toBeVisible();
  expect(await page.content()).not.toContain(KEY);
  const providerData = await page.request.get("/api/v1/admin/search-providers");
  expect(await providerData.text()).not.toContain(KEY);
  await page.keyboard.press("Escape");
  await expect(providerEdit).toBeFocused();
  await page.getByRole("button", { name: "测试连接 观测搜索" }).click();
  await expect(page.getByText("连接成功", { exact: false })).toBeVisible();

  await page.goto("/sources/new");
  await page.getByRole("combobox", { name: "来源类型" }).click();
  await page.getByRole("option", { name: "网页搜索" }).click();
  await expect(page.getByLabel("Feed 地址")).toHaveCount(0);
  await page.getByRole("textbox", { name: "名称", exact: true }).fill("观测新闻搜索");
  await page.getByLabel("搜索关键词").fill("天文观测");
  await page.getByLabel("站点域名").fill("feed.coranto.test");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/sources$/);
  await page.getByRole("button", { name: "查看原文 观测新闻搜索" }).click();
  const preview = page.getByRole("dialog", { name: "采集记录与原文预览" });
  await expect(preview.getByText("入库原文 · 1 篇")).toBeVisible({ timeout: 20_000 });
  await preview.locator("summary").filter({ hasText: "新的观测批次" }).click();
  await expect(preview.getByText("值班小组完善了设备校准流程", { exact: false })).toBeVisible();
  await page.keyboard.press("Escape");

  await moreActions.click();
  await page.getByRole("menuitem", { name: "订阅分组" }).click();
  const groups = page.getByRole("dialog", { name: "订阅分组" });
  await groups.getByRole("button", { name: "编辑分组 观测组" }).click();
  await groups.getByLabel("分组名称").fill("观测与采集");
  await groups.getByRole("button", { name: "保存分组" }).click();
  await expect(groups.getByText("观测与采集", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(groups).toBeHidden();
  await expect(moreActions).toBeFocused();

  await page.getByRole("button", { name: "更多操作 轨道观测 Feed" }).click();
  await page.getByRole("menuitem", { name: "编辑 轨道观测 Feed" }).click();
  await expect(page.getByRole("heading", { name: "编辑信息源" })).toBeVisible();
  await page.getByRole("textbox", { name: "名称", exact: true }).fill("轨道观测订阅");
  await page.getByRole("link", { name: "取消", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "离开编辑页？" })).toBeVisible();
  await page.getByRole("button", { name: "继续编辑" }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("button", { name: "立即抓取 轨道观测订阅" })).toBeVisible();

  for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 844]]) {
    await page.setViewportSize({ width, height });
    await page.goto("/sources");
    await expect(page.getByRole("heading", { name: "信息源", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "立即抓取 " + opmlSource })).toBeVisible();
    await checkViewport(page, false);
    for (const value of ["light", "dark"] as const) {
      await setTheme(page, value);
      await photo(page, info, "sources-" + width + "-" + value);
      if (width === 1440 || width === 320) await scan(page);
    }
    await page.goto("/sources/new");
    await expect(page.getByRole("heading", { name: "新增信息源", exact: true })).toBeVisible();
    for (const value of ["light", "dark"] as const) {
      await setTheme(page, value);
      await checkFormLayout(page);
      if (width === 1440 || width === 390 || width === 320) {
        await page.locator(".source-form-scroll").evaluate((el) => { el.scrollTop = 0; });
        await photo(page, info, "form-" + width + "-" + value);
      }
    }
  }

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/sources");
  // 等待公开源的一分钟手动采集限频结束，再验证一次独立的手动任务。
  await expect.poll(() => Date.now() - initialFetch, {
    timeout: 65_000, intervals: [500, 1000, 2000],
  }).toBeGreaterThan(60_500);
  const fetch = page.getByRole("button", { name: "立即抓取 " + opmlSource });
  await tabTo(page, fetch);
  await page.keyboard.press("Enter");
  await expect(page.getByText("采集请求已提交")).toBeVisible();
  const opener = page.getByRole("button", { name: "查看原文 " + opmlSource });
  await tabTo(page, opener);
  await page.keyboard.press("Enter");
  await expect(preview.getByText("入库原文 · 2 篇")).toBeVisible({ timeout: 20_000 });
  await expect(preview.getByText("新入库 1 篇", { exact: false })).toHaveCount(2);
  await photo(page, info, "manual-capture");
  await page.keyboard.press("Escape");
  await expect(opener).toBeFocused();

  await page.goto("/admin?tab=search-providers");
  await expect(page.getByRole("heading", { name: "Search Provider 配置", exact: true })).toBeVisible();
  for (const value of ["light", "dark"] as const) {
    await setTheme(page, value);
    await photo(page, info, "providers-1440-" + value);
    await scan(page);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  for (const value of ["light", "dark"] as const) {
    await setTheme(page, value);
    await page.getByRole("button", { name: "编辑 观测搜索" }).click();
    await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("");
    await photo(page, info, "provider-editor-390-" + value);
    await scan(page);
    await page.keyboard.press("Escape");
  }
  await nativeZoom(page, baseURL!, info);

  await page.setViewportSize({ width: 320, height: 430 });
  await page.goto("/sources/new");
  await checkFormLayout(page);
  await photo(page, info, "form-320-short");
  await page.goto("/sources");
  await expect(page.getByRole("navigation", { name: "信息源分页" })).toBeVisible();
  await checkViewport(page, true);

  const extraOutlines = Array.from({ length: 21 }, (_, index) =>
    '<outline text="分页观测批次 ' + (index + 1) + '" xmlUrl="' + ORIGIN + '/feed.xml?edition=' + index + '"/>',
  ).join("");
  const bulk = await page.request.post("/api/v1/sources/opml/import", {
    headers,
    multipart: { file: { name: "pages.opml", mimeType: "application/xml",
      buffer: Buffer.from('<opml version="2.0"><body>' + extraOutlines + '</body></opml>') } },
  });
  expect((await bulk.json()).subscribed).toBe(21);
  await page.reload();
  await expect(page.getByText("共 24 条订阅", { exact: true })).toBeVisible();
  const next = page.getByRole("button", { name: "下一页" });
  await tabTo(page, next);
  await page.keyboard.press("Enter");
  await expect(page.getByText("第 2 页", { exact: true })).toBeVisible();
  await expect(next).toBeDisabled();
  await page.getByRole("textbox", { name: "搜索信息源" }).fill("没有匹配的名称");
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect(page.getByText("没有符合筛选条件的订阅")).toBeVisible();
  await page.getByRole("button", { name: "清除筛选" }).click();
  await expect(page.getByText("第 1 页", { exact: true })).toBeVisible();
});
