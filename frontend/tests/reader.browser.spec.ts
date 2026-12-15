import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";

const FIXTURE = "local-llm-fixture-credential";

async function photo(page: Page, info: TestInfo, name: string) {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  await page.screenshot({ path: info.outputPath("screenshots", name + ".png"), animations: "disabled" });
}

async function scan(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map((node) => node.target) }))).toEqual([]);
}

async function checkLayout(page: Page, longReader = false) {
  const layout = await page.evaluate((reader) => {
    const main = document.querySelector("main")!;
    const list = document.querySelector(".reader-list");
    const scroller = reader && list ? list : main;
    const header = document.querySelector(innerWidth < 1200 ? ".mobile-header" : ".sidebar-brand")!;
    const before = header.getBoundingClientRect().top;
    scroller.scrollTop = scroller.scrollHeight;
    const scrollTop = scroller.scrollTop;
    const shift = header.getBoundingClientRect().top - before;
    scroller.scrollTop = 0;
    return {
      width: innerWidth, documentWidth: document.documentElement.scrollWidth,
      contentWidth: main.scrollWidth, mainWidth: main.clientWidth,
      bodyOverflow: getComputedStyle(document.body).overflowY, shift, scrollTop,
      foreignScroll: document.scrollingElement?.scrollTop,
      mainOverflow: getComputedStyle(main).overflowY,
    };
  }, longReader);
  expect(layout.documentWidth).toBeLessThanOrEqual(layout.width + 1);
  expect(layout.contentWidth).toBeLessThanOrEqual(layout.mainWidth + 1);
  expect(layout.bodyOverflow).toBe("hidden");
  expect(layout.shift).toBe(0);
  expect(layout.foreignScroll).toBe(0);
  if (longReader) {
    expect(layout.mainOverflow).toBe("hidden");
    expect(layout.scrollTop).toBeGreaterThan(0);
  }
}

async function desktopReaderGeometry(page: Page, parallel: boolean) {
  const geometry = await page.evaluate((bilingual) => {
    const main = document.querySelector("main")!;
    const reader = main.querySelector(".reader-page")!;
    const detail = reader.querySelector<HTMLElement>(".reader-detail")!;
    const text = Array.from(detail.querySelectorAll(bilingual
      ? ".reader-segment:first-child .article-markdown"
      : ".reader-content > div:last-child .article-markdown"));
    const detailBox = detail.getBoundingClientRect();
    const tokens = getComputedStyle(detail);
    return {
      viewport: [innerWidth, innerHeight],
      theme: document.documentElement.dataset.theme,
      mode: bilingual ? "双语" : "单栏",
      mainRight: main.getBoundingClientRect().right,
      pageRight: reader.getBoundingClientRect().right,
      panelRight: detailBox.right,
      panelLeft: detailBox.left,
      panelBackground: tokens.backgroundColor,
      panelScrollWidth: detail.scrollWidth,
      panelClientWidth: detail.clientWidth,
      lineWidthCap: parseFloat(tokens.getPropertyValue("--form-max")),
      text: text.map((element) => {
        const { left, right, width } = element.getBoundingClientRect();
        return { left, right, width, client: element.clientWidth, scroll: element.scrollWidth };
      }),
    };
  }, parallel);
  expect(geometry.pageRight).toBeCloseTo(geometry.mainRight);
  expect(geometry.panelRight).toBeCloseTo(geometry.mainRight);
  expect(geometry.panelScrollWidth).toBeLessThanOrEqual(geometry.panelClientWidth + 1);
  expect(geometry.text).toHaveLength(parallel ? 2 : 1);
  for (const column of geometry.text) {
    expect(column.width).toBeGreaterThan(0);
    expect(column.width).toBeLessThanOrEqual(geometry.lineWidthCap);
    expect(column.left).toBeGreaterThan(geometry.panelLeft);
    expect(column.right).toBeLessThan(geometry.panelRight);
    expect(column.scroll).toBeLessThanOrEqual(column.client + 1);
  }
  return geometry;
}

async function selectOption(page: Page, label: string, value: string) {
  await page.getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: value, exact: true }).click();
}

async function loginReader(page: Page, username = "fixture-reader") {
  await page.goto("/login");
  await page.getByLabel("邮箱或用户名").fill(username);
  await page.getByLabel(/^密码/).fill("fixture-reader-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "阅读器", exact: true })).toBeVisible();
}

async function nativeZoom(page: Page, baseURL: string, articlePath: string, info: TestInfo) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "Coranto 阅读器缩放验收", version: "1.0", manifest_version: 3, permissions: ["tabs"],
    background: { service_worker: "worker.js" },
  }));
  await writeFile(extension + "/worker.js", "chrome.runtime.onInstalled.addListener(() => {});");
  const browser = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension, "--window-size=1440,960"],
  });
  try {
    await browser.addCookies(await page.context().cookies());
    const zoomed = browser.pages()[0];
    await zoomed.goto(baseURL + articlePath);
    await expect(zoomed.getByRole("heading", { name: "观测台现场笔记 01" })).toBeVisible();
    const extensionWorker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker");
    const initial = await zoomed.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await extensionWorker.evaluate(async ({ baseURL, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const target = (await chrome.tabs.query({})).find((tab) => tab.url?.startsWith(baseURL));
        if (!target) throw new Error("缺少缩放验收页面");
        await chrome.tabs.setZoom(target.id, factor);
      }, { baseURL, factor });
      await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await zoomed.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      await checkLayout(zoomed, true);
      const drawer = zoomed.getByRole("dialog", { name: "文章详情" });
      await expect(drawer.getByRole("heading", { name: "观测台现场笔记 01" })).toBeVisible();
      await drawer.getByRole("button", { name: "双语对照", exact: true }).click();
      await expect(drawer.locator(".reader-segment").first()).toContainText("观测记录译文");
      for (const theme of ["light", "dark"] as const) {
        await zoomed.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
        const capture = await browser.newCDPSession(zoomed);
        const { data } = await capture.send("Page.captureScreenshot", { format: "png", fromSurface: true });
        await writeFile(info.outputPath("screenshots", "reader-" + theme + "-" + factor + "x.png"), Buffer.from(data, "base64"));
        await capture.detach();
      }
    }
  } finally {
    await browser.close();
  }
}

test("模型配置、个人标签、异步翻译和阅读器响应式验收", async ({ page, baseURL }, info) => {
  test.skip(process.env.CORANTO_READER_FIXTURES !== "1", "需启动独立数据库、Worker 和本地模型夹具。");
  const origin = { Origin: baseURL! };
  page.setDefaultTimeout(8000);
  await loginReader(page);

  await page.getByRole("link", { name: "系统管理" }).click();
  await page.getByRole("tab", { name: "LLM Provider 配置" }).click();
  await expect(page.getByText("暂无对话模型服务")).toBeVisible();
  await page.getByRole("button", { name: "新建对话模型服务" }).click();
  await page.getByLabel("名称").fill("本地模型验收");
  await page.getByLabel("API Base URL").fill(process.env.CORANTO_E2E_LLM_URL!);
  await page.getByRole("textbox", { name: "轻量模型", exact: true }).fill("fixture-light");
  await page.getByRole("textbox", { name: "推理模型", exact: true }).fill("fixture-reasoning");
  await page.getByLabel("API Key").fill(FIXTURE);
  await page.getByRole("checkbox", { name: "设为全局默认" }).check();
  await page.getByRole("button", { name: "保存对话模型服务" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("凭据已配置", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "编辑 本地模型验收" }).click();
  await expect(page.getByLabel("API Key")).toHaveValue("");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "编辑 本地模型验收" })).toBeFocused();
  await page.getByRole("button", { name: "测试连接" }).click();
  await expect(page.getByText(/连接成功/)).toBeVisible();
  await expect(page.locator("body")).not.toContainText(FIXTURE);
  await page.getByRole("tab", { name: "Token 用量审计" }).click();
  await selectOption(page, "任务类型", "连通测试");
  await selectOption(page, "模型档位", "轻量");
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect(page.getByRole("cell", { name: "17 / 6 / 23", exact: true })).toBeVisible();

  await page.getByRole("link", { name: "标签管理" }).click();
  await expect(page.getByText("暂无个人标签")).toBeVisible();
  await selectOption(page, "AI 打标偏好", "仅匹配已有标签");
  async function createTag(name: string, parent?: string) {
    await page.getByRole("button", { name: "新建标签" }).click();
    await page.getByLabel("标签名称").fill(name);
    if (parent) await selectOption(page, "父标签", parent);
    await page.getByRole("button", { name: "保存标签" }).click();
    await expect(page.getByRole("button", { name: "编辑 " + name })).toBeVisible();
  }
  await createTag("研究资料");
  await page.getByRole("button", { name: "编辑 研究资料" }).click();
  await page.getByLabel("标签名称").fill("观测资料");
  await page.getByRole("button", { name: "保存标签" }).click();
  await createTag("观测日志", "观测资料");
  await createTag("归档");
  await page.getByRole("button", { name: "合并 观测日志" }).click();
  await selectOption(page, "合并到", "归档");
  await page.getByRole("dialog").getByRole("button", { name: "合并标签", exact: true }).click();
  await expect(page.getByRole("button", { name: "编辑 观测日志" })).toHaveCount(0);
  await page.getByRole("button", { name: "删除 观测资料" }).click();
  await expect(page.getByRole("button", { name: "取消", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "删除标签", exact: true }).click();
  await expect(page.getByRole("button", { name: "编辑 观测资料" })).toHaveCount(0);

  await page.getByRole("link", { name: "信息源", exact: true }).click();
  await page.getByRole("button", { name: /^更多操作 / }).first().click();
  await page.getByRole("menuitem", { name: /^订阅设置/ }).click();
  await page.getByRole("checkbox", { name: "自动全文精翻" }).check();
  const subResponse = page.waitForResponse((response) =>
    /\/subscriptions\/[a-f\d-]+$/i.test(response.url()) && response.request().method() === "PATCH");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  expect((await (await subResponse).json()).auto_translate_full).toBe(true);

  await page.getByRole("link", { name: "阅读器", exact: true }).click();
  const list = page.getByRole("region", { name: "文章列表" });
  await expect(list.getByText("共 25 篇")).toBeVisible();
  const first = list.getByRole("button", { name: /观测台现场笔记 01/ });
  await first.focus();
  await page.keyboard.press("Enter");
  const detail = page.getByRole("region", { name: "文章详情" });
  await expect(detail.getByRole("heading", { name: "观测台现场笔记 01", exact: true })).toBeVisible();
  const articlePath = new URL(page.url()).pathname + new URL(page.url()).search;
  await expect(detail.locator("[data-fixture-raw]")).toHaveCount(0);
  await expect(detail.getByRole("table")).toBeVisible();
  await page.keyboard.press("j");
  await expect(detail.getByRole("heading", { name: "观测台现场笔记 02", exact: true })).toBeVisible();
  await page.keyboard.press("k");
  await expect(detail.getByRole("heading", { name: "观测台现场笔记 01", exact: true })).toBeVisible();
  await page.keyboard.press("m");
  await expect(detail.getByRole("button", { name: "标为未读", exact: true })).toBeVisible();
  await page.keyboard.press("s");
  await expect(detail.getByRole("button", { name: "取消收藏", exact: true })).toBeVisible();
  const search = page.getByRole("textbox", { name: "搜索文章" });
  await search.focus();
  await page.keyboard.type("j");
  await expect(search).toHaveValue("j");
  await expect(page).toHaveURL(new RegExp(articlePath.replace(/[?]/g, "\\?") + "$"));
  await search.clear();
  await first.focus();
  await page.keyboard.press("t");
  await expect(page.getByRole("dialog", { name: "编辑文章标签" })).toBeVisible();
  await page.keyboard.press("s");
  await page.getByRole("checkbox", { name: "归档", exact: true }).check();
  await page.getByRole("button", { name: "保存标签" }).click();
  await expect(detail.getByLabel("当前标签").getByText("归档")).toBeVisible();
  await expect(detail.getByRole("button", { name: "取消收藏", exact: true })).toBeVisible();
  await detail.getByRole("button", { name: "采纳 天文" }).click();
  await expect(detail.getByLabel("当前标签").getByText("天文")).toBeVisible();

  await detail.getByRole("button", { name: "全文翻译", exact: true }).click();
  await expect(detail.getByRole("status").filter({ hasText: /全文翻译已排队|正在翻译全文/ })).toBeVisible();
  await expect(detail.getByRole("button", { name: "译文", exact: true })).toBeEnabled({ timeout: 20_000 });
  await detail.getByRole("button", { name: "译文", exact: true }).click();
  await expect(detail.getByText("观测记录译文，第 1 段。")).toBeVisible();
  await detail.getByRole("button", { name: "双语对照", exact: true }).click();
  await expect(detail.locator(".reader-segment").first()).toContainText("Field report");
  await expect(detail.locator(".reader-segment").first()).toContainText("观测记录译文");
  await scan(page);

  await list.getByRole("checkbox", { name: /选择 观测台现场笔记 02/ }).check();
  await list.getByRole("button", { name: "应用到已选" }).click();
  await expect(page.getByText("已更新 1 篇文章", { exact: true })).toBeVisible();
  await search.fill("无匹配搜索项");
  await search.press("Enter");
  await expect(list.getByText("没有匹配的文章")).toBeVisible();
  await list.getByRole("button", { name: "清除筛选" }).click();
  await expect(list.getByText("共 25 篇")).toBeVisible();

  await page.route("**/api/v1/articles?*", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 800));
    await route.fulfill({ status: 503, json: { error: { code: "REQUEST_ERROR", message: "本地夹具暂不可用。" } } });
  });
  await page.goto("/reader");
  await expect(page.getByText("正在加载文章…", { exact: true })).toBeVisible();
  await expect(page.getByText("无法加载文章", { exact: true })).toBeVisible();
  await page.unroute("**/api/v1/articles?*");
  await list.getByRole("button", { name: "重试", exact: true }).click();
  await expect(list.getByText("共 25 篇")).toBeVisible();

  const desktop = [];
  for (const theme of ["light", "dark"] as const) {
    const response = await page.request.patch("/api/v1/auth/me/preferences", {
      data: { theme_preference: theme }, headers: origin,
    });
    expect(response.ok()).toBe(true);
    for (const [width, height] of [[1440, 900], [1920, 1080], [1024, 768], [768, 1024], [390, 844], [320, 800]]) {
      await page.setViewportSize({ width, height });
      await page.goto(width >= 1200 ? articlePath : "/reader");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(list.getByText("共 25 篇")).toBeVisible();
      await checkLayout(page, true);
      if (width >= 1200) {
        if (width === 1440) {
          const canvasRatio = await page.evaluate(() => {
            const detailBox = document.querySelector(".reader-detail")!.getBoundingClientRect();
            return detailBox.width / innerWidth;
          });
          expect(canvasRatio).toBeGreaterThanOrEqual(0.55);
          const bodyOpening = await detail.locator(".reader-content .article-markdown").first().boundingBox();
          expect(bodyOpening).not.toBeNull();
          expect(bodyOpening!.y).toBeLessThan(height);
        }
        for (const [label, parallel] of [["原文", false], ["双语对照", true]] as const) {
          await detail.getByRole("button", { name: label, exact: true }).click();
          const name = `desktop-${theme}-${width}-${parallel ? "parallel" : "original"}`;
          const geometry = await desktopReaderGeometry(page, parallel);
          if (parallel && width === 1920) {
            expect(geometry.text.reduce((sum, column) => sum + column.width, 0)).toBeGreaterThan(geometry.lineWidthCap);
          }
          if (parallel && width === 1440) {
            const toggle = detail.getByRole("button", { name: "沉浸阅读", exact: true });
            await toggle.click();
            await expect(page.locator(".reader-grid")).toHaveAttribute("data-immersive", "true");
            await expect(list).toBeHidden();
            const exit = detail.getByRole("button", { name: "展开列表", exact: true });
            await expect(exit).toBeFocused();
            await exit.click();
            await expect(page.locator(".reader-grid")).not.toHaveAttribute("data-immersive");
            await expect(list).toBeVisible();
            await expect(detail.getByRole("button", { name: "沉浸阅读", exact: true })).toBeFocused();
          }
          await photo(page, info, name);
          desktop.push({ ...geometry, screenshot: name + ".png" });
        }
      }
      await photo(page, info, "reader-" + theme + "-" + width);
      if (width === 1440) await scan(page);
      if (width < 1200) {
        await expect(page.locator(".reader-shortcuts")).toHaveCount(0);
        if (width === 390) {
          const firstRow = await list.locator(".reader-row").first().boundingBox();
          expect(firstRow).not.toBeNull();
          expect(firstRow!.y).toBeLessThan(height - 80);
        }
        await page.getByRole("button", { name: "筛选与来源" }).click();
        await expect(page.getByRole("dialog", { name: "筛选与来源" }).getByText("科学观察")).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(page.getByRole("button", { name: "筛选与来源" })).toBeFocused();
        await first.click();
        const drawer = page.getByRole("dialog", { name: "文章详情" });
        await expect(drawer.getByRole("heading", { name: "观测台现场笔记 01" })).toBeVisible();
        const box = (await drawer.boundingBox())!;
        expect(box.width).toBeLessThanOrEqual(width + 1);
        if (width < 768) expect(box.width).toBeGreaterThanOrEqual(width - 1);
        await drawer.getByRole("button", { name: "双语对照", exact: true }).click();
        await expect(drawer.locator(".reader-segment").first()).toContainText("观测记录译文");
        await photo(page, info, "detail-" + theme + "-" + width);
        if (width === 390) await scan(page);
        await page.keyboard.press("Escape");
        await expect(drawer).toHaveCount(0);
        await expect(first).toBeFocused();
      }
      await page.goto("/tags");
      await expect(page.getByRole("heading", { name: "标签管理" })).toBeVisible();
      await expect(page.getByRole("button", { name: "编辑 天文" })).toBeVisible();
      await checkLayout(page);
      await photo(page, info, "tags-" + theme + "-" + width);
      if (width === 390) await scan(page);
      await page.goto("/admin?tab=llm-providers");
      await expect(page.getByRole("heading", { name: "LLM Provider 配置" })).toBeVisible();
      await expect(page.getByText("本地模型验收", { exact: true })).toBeVisible();
      await checkLayout(page);
      await photo(page, info, "provider-" + theme + "-" + width);
      if (width < 768) {
        const probe = page.getByRole("button", { name: "测试连接", exact: true });
        await probe.scrollIntoViewIfNeeded();
        const bounds = (await probe.boundingBox())!;
        expect(bounds.height).toBeGreaterThanOrEqual(44);
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
        await photo(page, info, "provider-actions-" + theme + "-" + width);
      }
      if (width === 390) await scan(page);
      await page.goto("/admin?tab=llm-usage");
      await expect(page.getByRole("heading", { name: "Token 用量审计" })).toBeVisible();
      await expect(page.getByRole("cell", { name: /全文翻译/ }).first()).toBeVisible();
      await checkLayout(page);
      await photo(page, info, "usage-" + theme + "-" + width);
      if (width <= 390) {
        const usageLog = page.getByRole("region", { name: "用量记录" });
        await usageLog.scrollIntoViewIfNeeded();
        expect(await usageLog.evaluate((element) => {
          element.scrollLeft = element.scrollWidth;
          return element.scrollLeft;
        })).toBeGreaterThan(0);
        await photo(page, info, "usage-records-" + theme + "-" + width);
      }
      if (width === 1440 || width === 390) await scan(page);
    }
  }
  expect(desktop).toHaveLength(8);
  await writeFile(info.outputPath("reader-desktop-geometry.json"), JSON.stringify(desktop, null, 2));
  await nativeZoom(page, baseURL!, articlePath, info);
});

test("在阅读器重试历史失败摘要并核对共享计费", async ({ page, browser, baseURL }, info) => {
  test.skip(process.env.CORANTO_READER_FIXTURES !== "1", "需启动独立数据库、Worker 和本地模型夹具。");
  const headers = { Origin: baseURL! };
  const providers = "/api/v1/admin/llm-providers";
  await loginReader(page);

  const configured: { id: string; is_default: boolean }[] = await (await page.request.get(providers)).json();
  let provider = configured.find((item) => item.is_default);
  if (!provider) {
    const created = await page.request.post(providers, { headers, data: {
      name: "本地模型验收", base_url: process.env.CORANTO_E2E_LLM_URL!, api_key: FIXTURE,
      light_model: "fixture-light", reasoning_model: "fixture-reasoning", is_default: true,
    } });
    expect(created.ok()).toBe(true);
    provider = await created.json() as { id: string; is_default: boolean };
  }

  async function findArticle(number: number) {
    const title = "Observatory field notes " + number;
    const response = await page.request.get("/api/v1/articles", { params: { q: title } });
    expect(response.ok()).toBe(true);
    const { items } = await response.json() as { items: { id: string; title: string }[] };
    const article = items.find((item) => item.title === title);
    expect(article).toBeDefined();
    return article!.id;
  }

  const [successId, failureId] = await Promise.all([findArticle(25), findArticle(24)]);
  const path = "/reader?article=" + successId;
  const previous = "上次失败：上次共享加工 Token 预算不足。";
  const summary = page.getByRole("region", { name: "AI 情报提要" });
  const retry = summary.getByRole("button", { name: "重试摘要", exact: true });
  for (const theme of ["light", "dark"]) {
    const settings = await page.request.patch("/api/v1/auth/me/preferences", {
      headers, data: { theme_preference: theme },
    });
    expect(settings.ok()).toBe(true);
    for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 800]]) {
      await page.setViewportSize({ width, height });
      await page.goto(path);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(summary.getByText(previous, { exact: true })).toBeVisible();
      await expect(summary.getByText("计费归属：共享预算")).toHaveCount(0);
      await expect(summary.locator(".reader-summary-billing")).toHaveText("共享预算");
      await retry.scrollIntoViewIfNeeded();
      const bounds = (await retry.boundingBox())!;
      expect(bounds.height).toBeGreaterThanOrEqual(width < 768 ? 44 : 32);
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
      if (width === 1440 || width === 390) {
        await retry.focus();
        await expect(retry).toBeFocused();
        await photo(page, info, `summary-retry-${theme}-${width}`);
        await scan(page);
      }
    }
  }

  const subscription = await browser.newContext({ baseURL });
  try {
    const reader = await subscription.newPage();
    await loginReader(reader, "fixture-subscriber");
    await reader.goto(path);
    const readOnlySummary = reader.getByRole("region", { name: "AI 情报提要" });
    await expect(readOnlySummary.getByText(previous, { exact: true })).toBeVisible();
    await expect(readOnlySummary.getByText("计费归属：共享预算")).toHaveCount(0);
    await expect(readOnlySummary.locator(".reader-summary-billing")).toHaveText("共享预算");
    await expect(readOnlySummary.getByRole("button", { name: "重试摘要" })).toHaveCount(0);
  } finally {
    await subscription.close();
  }

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(path);
  await retry.focus();
  await page.keyboard.press("Enter");
  await expect(summary.getByText("摘要已排队…", { exact: true })).toBeVisible();
  await expect(summary.getByText(previous, { exact: true })).toBeVisible();
  await expect(retry).toHaveCount(0);
  await expect(summary.getByText("正在加工摘要…", { exact: true })).toBeVisible();
  await expect(summary.getByText(previous, { exact: true })).toBeVisible();
  await photo(page, info, "summary-retry-processing");
  await expect(summary.getByText("摘要已更新", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(summary.getByText("观测台发布了独立团队首批夜间记录。", { exact: true })).toBeVisible();
  await expect(summary.locator(".reader-summary-billing")).toHaveText("共享预算");
  await expect(summary.getByText(previous, { exact: true })).toHaveCount(0);

  const providerPath = providers + "/" + provider.id;
  const disabled = await page.request.patch(providerPath, {
    headers, data: { is_default: false, is_enabled: false },
  });
  expect(disabled.ok()).toBe(true);
  try {
    await page.goto("/reader?article=" + failureId);
    await retry.click();
    await expect(summary.getByText("本次重试失败：请管理员先配置并启用默认模型服务。")).toBeVisible();
    await expect(summary.locator(".reader-summary-billing")).toHaveText("共享预算");
    await expect(retry).toBeEnabled();
    await photo(page, info, "summary-retry-failed");
  } finally {
    const restored = await page.request.patch(providerPath, {
      headers, data: { is_default: true, is_enabled: true },
    });
    expect(restored.ok()).toBe(true);
  }

  const usage = await page.request.get("/api/v1/admin/llm-usage", { params: { task_type: "enrich" } });
  const { items } = await usage.json() as {
    items: { article_id: string; billed_scope: string; user_id: string | null; status: string; total_tokens: number }[];
  };
  const entries = items.filter((item) => [successId, failureId].includes(item.article_id));
  expect(entries).toEqual([expect.objectContaining({
    article_id: successId, billed_scope: "system_shared", user_id: null, status: "ok", total_tokens: 23,
  })]);
});

const MOCK_TIME = "2026-12-15T06:30:00Z";
const MOCK_ARTICLE_1 = "019abc20-0000-7000-8000-000000000001";
const MOCK_ARTICLE_2 = "019abc20-0000-7000-8000-000000000002";
const MOCK_ARTICLE_3 = "019abc20-0000-7000-8000-000000000003";
const MOCK_SOURCE_1 = "019abc20-0000-7000-8000-000000000011";
const MOCK_SOURCE_2 = "019abc20-0000-7000-8000-000000000012";
const MOCK_GROUP_1 = "019abc20-0000-7000-8000-000000000021";
const MOCK_TAG_1 = "019abc20-0000-7000-8000-000000000031";
const MOCK_CLUSTER_1 = "019abc20-0000-7000-8000-000000000041";

async function mockEditorialReader(page: Page) {
  const user = {
    id: "019abc20-0000-7000-8000-000000000099",
    email: "editorial@example.test",
    username: "editorial-reader",
    display_name: "邸报主编",
    role: "admin",
    is_active: true,
    has_local_password: true,
    daily_token_quota: 50000,
    used_today: 2400,
    preferred_lang: "zh-CN",
    theme_preference: "system",
    tag_auto_create_mode: "match_only",
    created_at: MOCK_TIME,
    updated_at: MOCK_TIME,
    last_login_at: MOCK_TIME,
  };
  const tags = [
    { id: MOCK_TAG_1, parent_id: null, name: "硬件架构", slug: "hardware", color_token: null, sort_order: 0, article_count: 24 },
  ];
  const basketIds = new Set<string>();
  const articles: {
    id: string;
    source_id: string;
    source_title: string;
    title: string;
    title_translated: string | null;
    one_liner: string | null;
    importance_score: number | null;
    published_at: string;
    fetched_at: string;
    tags: { id: string; name: string; origin: "ai" | "manual" }[];
    state: { is_read: boolean; is_starred: boolean; read_at: string | null; starred_at: string | null; note: string | null };
    cluster: { id: string; source_count: number; article_count: number; collapsed_duplicates: number } | null;
    enrichment_summary: {
      status: string; billed_scope: string; retry_billed_scope?: string | null; failure_version: string | null; can_retry: boolean;
    } | null;
    can_generate_enrichment: boolean;
    author: string | null;
    language: string | null;
    original_url: string;
    content_markdown: string;
    enrichment: Record<string, unknown> | null;
    translation: Record<string, unknown>;
  }[] = [
    {
      id: MOCK_ARTICLE_1,
      source_id: MOCK_SOURCE_1,
      source_title: "全球半导体与前沿科技深度观察周刊",
      title: "Silicon Photonics Interconnects Cross 4 Tbps per Millimeter Threshold",
      title_translated: "硅光互连芯片突破每毫米 4 Tbps 传输密度阈值",
      one_liner: "研究团队展示了面向数据中心机架互连的低功耗硅光封装工艺，通信能耗较铜缆方案下降 42%。",
      importance_score: 5,
      published_at: MOCK_TIME,
      fetched_at: MOCK_TIME,
      tags: [{ id: MOCK_TAG_1, name: "硬件架构", origin: "manual" }],
      state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      cluster: { id: MOCK_CLUSTER_1, source_count: 3, article_count: 3, collapsed_duplicates: 0 },
      enrichment_summary: { status: "completed", billed_scope: "system_shared", failure_version: null, can_retry: false },
      can_generate_enrichment: false,
      author: "陈默 · 半导体组",
      language: "en",
      original_url: "https://example.test/photonics-4tbps",
      content_markdown: [
        "## 核心工艺突破与能效评估",
        "",
        "在最新的高密度数据中心互连测试中，硅光共封装模块在连续 72 小时满载工况下保持零误码，单通道延迟降至亚纳秒级，详见 [官方评测报告](https://example.test/report)。",
        "",
        "### 热管理与良率控制",
        "",
        "通过将激光源外置并采用微环调制器阵列，晶圆级测试良率由去年的 68% 提升至 91%，显著降低了规模化部署的运维门槛。",
        "",
        "#### 产业链交付节奏",
        "",
        "首批工程样品将于今年四季度向头部云厂商送测，量产封装产线预计明年下半年进入爬坡期。",
      ].join("\n"),
      enrichment: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
        title_translated: "硅光互连芯片突破每毫米 4 Tbps 传输密度阈值",
        one_liner: "研究团队展示了面向数据中心机架互连的低功耗硅光封装工艺，通信能耗较铜缆方案下降 42%。",
        importance_score: 5,
        target_lang: "zh-CN",
        key_points: [
          "共封装硅光模块带宽密度达到 4 Tbps/mm，较传统电互连能耗降低 42%。",
          "外置激光源配合微环调制器将测试良率提升至 91%。",
          "工程样品预计今年四季度交付验证，明年下半年启动规模量产。",
        ],
        suggested_tags: ["硅光互连", "数据中心"],
        error_message: null,
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "completed",
        target_lang: "zh-CN",
        segments_json: [
          {
            index: 0,
            original_md: "## Process Breakthrough\n\nIn the latest 72-hour rack-scale optical benchmark, co-packaged silicon photonics sustained zero bit errors with 42% lower energy per bit than copper traces; see the [official benchmark report](https://example.test/report).",
            translated_md: "## 核心工艺突破\n\n在最新的 72 小时机架级光互连基准测试中，共封装硅光模块保持零误码运行，单比特传输能耗较铜缆方案降低 42%，详见 [官方评测报告](https://example.test/report)。",
          },
          {
            index: 1,
            original_md: "### Yield and Thermal Control\n\nExternal laser modules paired with microring arrays lifted wafer-level test yield from 68% to 91%, clearing the path for hyperscale deployment.",
            translated_md: "### 良率与热控进展\n\n外置激光源与微环调制器阵列将晶圆级测试良率从 68% 提升至 91%，为超大规模集群部署扫清障碍。",
          },
        ],
        translated_markdown: "## 核心工艺突破\n\n在最新的 72 小时机架级光互连基准测试中，共封装硅光模块保持零误码运行，单比特传输能耗较铜缆方案降低 42%。",
        completed_parts: 2,
        error_code: null,
        error_message: null,
      },
    },
    {
      id: MOCK_ARTICLE_2,
      source_id: MOCK_SOURCE_2,
      source_title: "欧洲能源与算力基础设施简报",
      title: "Nordic Grid Operators Revise High-Density Data Center Queues",
      title_translated: "北欧电网运营商调整高密度算力中心并网排队机制",
      one_liner: "新规要求高功耗集群优先配套可调度储能，以缓解冬季峰值负荷压力。",
      importance_score: 4,
      published_at: "2026-12-15T05:00:00Z",
      fetched_at: "2026-12-15T05:00:00Z",
      tags: [],
      state: { is_read: true, is_starred: true, read_at: MOCK_TIME, starred_at: MOCK_TIME, note: null },
      cluster: null,
      enrichment_summary: {
        status: "failed",
        billed_scope: "user",
        retry_billed_scope: "system_shared",
        failure_version: "fail-v2",
        can_retry: true,
      },
      can_generate_enrichment: false,
      author: "能源研究组",
      language: "en",
      original_url: "https://example.test/nordic-grid",
      content_markdown: "北欧多国输电系统运营商今日联合发布新的并网队列细则，对 50MW 以上新建算力园区增设灵活调峰承诺。",
      enrichment: {
        status: "failed",
        billed_scope: "user",
        retry_billed_scope: "system_shared",
        failure_version: "fail-v2",
        can_retry: true,
        title_translated: null,
        one_liner: null,
        importance_score: 4,
        target_lang: "zh-CN",
        key_points: [],
        suggested_tags: [],
        error_message: "上游模型服务响应超时。",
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
    },
    {
      id: MOCK_ARTICLE_3,
      source_id: MOCK_SOURCE_1,
      source_title: "全球半导体与前沿科技深度观察周刊",
      title: "开源推理引擎发布 FP8 稀疏注意力内核更新",
      title_translated: null,
      one_liner: null,
      importance_score: null,
      published_at: "2026-12-15T04:00:00Z",
      fetched_at: "2026-12-15T04:00:00Z",
      tags: [],
      state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      cluster: null,
      enrichment_summary: null,
      can_generate_enrichment: true,
      author: null,
      language: "zh-CN",
      original_url: "https://example.test/fp8-kernel",
      content_markdown: "新版本内核针对长上下文窗口优化了显存带宽利用率，在 64K 长度下将首字延迟缩短三成。",
      enrichment: null,
      translation: {
        status: "already_target_language",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
    ...Array.from({ length: 9 }, (_, index) => {
      const n = index + 4;
      const id = `019abc20-0000-7000-8000-0000000000${String(n).padStart(2, "0")}`;
      return {
        id,
        source_id: index % 2 === 0 ? MOCK_SOURCE_1 : MOCK_SOURCE_2,
        source_title: index % 2 === 0 ? "全球半导体与前沿科技深度观察周刊" : "欧洲能源与算力基础设施简报",
        title: `Weekly Infrastructure Dispatch #${n}`,
        title_translated: `全球算力与能源基础设施跟踪简报 第 ${n} 期`,
        one_liner: `第 ${n} 期覆盖区域电网调度、液冷机柜演进与算力集群能效基准最新进展。`,
        importance_score: 3,
        published_at: "2026-12-15T03:00:00Z",
        fetched_at: "2026-12-15T03:00:00Z",
        tags: [],
        state: { is_read: true, is_starred: false, read_at: MOCK_TIME, starred_at: null, note: null },
        cluster: null,
        enrichment_summary: { status: "completed", billed_scope: "system_shared", failure_version: null, can_retry: false },
        can_generate_enrichment: false,
        author: null,
        language: "en",
        original_url: `https://example.test/dispatch-${n}`,
        content_markdown: `第 ${n} 期正文内容。`,
        enrichment: null,
        translation: {
          status: "not_requested",
          target_lang: "zh-CN",
          segments_json: [],
          translated_markdown: null,
          completed_parts: 0,
          error_code: null,
          error_message: null,
        },
      };
    }),
  ];
  const sources = [
    {
      id: MOCK_SOURCE_1,
      title: "全球半导体与前沿科技深度观察周刊",
      unread_count: 11,
      subscription: { id: "sub-1", group_id: MOCK_GROUP_1, custom_title: null, auto_translate_full: false, auto_enrich_mode: "inherit" },
    },
    {
      id: MOCK_SOURCE_2,
      title: "欧洲能源与算力基础设施简报",
      unread_count: 99,
      subscription: { id: "sub-2", group_id: null, custom_title: null, auto_translate_full: false, auto_enrich_mode: "inherit" },
    },
  ];

  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.slice("/api/v1".length);
    const json = (value: unknown, status = 200) => route.fulfill({ json: value, status });

    if (path === "/auth/me") return json(user);
    if (path === "/auth/me/preferences" && req.method() === "PATCH") {
      Object.assign(user, req.postDataJSON());
      return json(user);
    }
    if (path === "/version") return json({ version: "0.7.0-dev", commit: "editorial" });
    if (path === "/processing-queue/summary") {
      return json({
        counts: {
          pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0,
          by_type: {
            enrich: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
            translate: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
            embed: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
          },
        },
        runtime: { provider_mode: "openai_compatible", embedding_configured: true, cli_slots: null },
        can_write: true,
      });
    }
    if (path === "/basket") {
      const items = [...basketIds].map((id) => ({ id: "b-" + id, article: articles.find((a) => a.id === id)! }));
      return json({ items, limit: 200 });
    }
    if (path === "/basket/items" && req.method() === "POST") {
      const { article_id } = req.postDataJSON() as { article_id: string };
      basketIds.add(article_id);
      const items = [...basketIds].map((id) => ({ id: "b-" + id, article: articles.find((a) => a.id === id)! }));
      return json({ items, limit: 200 });
    }
    if (path.startsWith("/basket/items/") && req.method() === "DELETE") {
      basketIds.delete(path.split("/").pop()!);
      const items = [...basketIds].map((id) => ({ id: "b-" + id, article: articles.find((a) => a.id === id)! }));
      return json({ items, limit: 200 });
    }
    if (path === "/subscription-groups") return json([{ id: MOCK_GROUP_1, name: "科技与芯片", sort_order: 0 }]);
    if (path === "/sources") return json({ items: sources, total: sources.length, page: 1, page_size: 100, has_next: false });
    if (path === "/tags") return json(tags);
    if (path === "/articles") {
      let filtered = [...articles];
      const isRead = url.searchParams.get("is_read");
      const isStarred = url.searchParams.get("is_starred");
      const enrichStatus = url.searchParams.get("enrichment_status");
      const sourceId = url.searchParams.get("source_id");
      const q = (url.searchParams.get("q") ?? "").toLowerCase();
      if (isRead === "false") filtered = filtered.filter((a) => !a.state.is_read);
      if (isStarred === "true") filtered = filtered.filter((a) => a.state.is_starred);
      if (enrichStatus === "failed") filtered = filtered.filter((a) => a.enrichment_summary?.status === "failed");
      if (sourceId) filtered = filtered.filter((a) => a.source_id === sourceId);
      if (q) filtered = filtered.filter((a) => `${a.title} ${a.title_translated ?? ""} ${a.one_liner ?? ""}`.toLowerCase().includes(q));
      return json({ items: filtered, total: filtered.length, page: 1, page_size: 20, has_next: false });
    }
    const articleMatch = /^\/articles\/([^/]+)$/.exec(path);
    if (articleMatch) {
      const found = articles.find((a) => a.id === articleMatch[1]);
      return found ? json(found) : json({ error: { code: "NOT_FOUND", message: "未找到文章" } }, 404);
    }
    const stateMatch = /^\/articles\/([^/]+)\/state$/.exec(path);
    if (stateMatch && req.method() === "PATCH") {
      const found = articles.find((a) => a.id === stateMatch[1])!;
      Object.assign(found.state, req.postDataJSON());
      return json(found.state);
    }
    const tagMatch = /^\/articles\/([^/]+)\/tags$/.exec(path);
    if (tagMatch && req.method() === "PUT") {
      const found = articles.find((a) => a.id === tagMatch[1])!;
      const body = req.postDataJSON() as { tag_ids: string[]; adopt_suggestions?: string[] };
      for (const suggestion of body.adopt_suggestions ?? []) {
        const nextTag = { id: "tag-" + suggestion, name: suggestion, origin: "ai" as const };
        if (!found.tags.some((t) => t.name === suggestion)) found.tags.push(nextTag);
      }
      return json(found.tags);
    }
    const relatedMatch = /^\/articles\/([^/]+)\/related$/.exec(path);
    if (relatedMatch) {
      const items = relatedMatch[1] === MOCK_ARTICLE_1
        ? [articles[1]]
        : relatedMatch[1] === MOCK_ARTICLE_2
          ? [articles[0]]
          : [];
      return json({
        items,
        embedding_available: true,
        cluster: items.length ? { id: MOCK_CLUSTER_1, source_count: 3, article_count: 3 } : null,
      });
    }
    if (path === "/articles/batch-state" && req.method() === "POST") {
      const body = req.postDataJSON() as { article_ids: string[]; is_read?: boolean; is_starred?: boolean };
      for (const id of body.article_ids) {
        const found = articles.find((a) => a.id === id);
        if (found) {
          if (body.is_read !== undefined) found.state.is_read = body.is_read;
          if (body.is_starred !== undefined) found.state.is_starred = body.is_starred;
        }
      }
      return json({ updated: body.article_ids.length });
    }
    return json([]);
  });
}

test("Editorial Gazette 阅读器：三栏架构、首屏直达正文、双语沉浸、计数不折行与多视口浅深验收", async ({ page }, info) => {
  await mockEditorialReader(page);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));

  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`/reader?article=${MOCK_ARTICLE_1}`);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.locator(".reader-sidebar")).toHaveCount(0);

    const list = page.getByRole("region", { name: "文章列表" });
    const detail = page.getByRole("region", { name: "文章详情" });
    await expect(detail.getByRole("heading", { name: "硅光互连芯片突破每毫米 4 Tbps 传输密度阈值" })).toBeVisible();

    // 1. 1440×900 阅读画布占比 >= 55%，首屏 900px 内直接可见文章正文开头
    const metrics = await page.evaluate(() => {
      const detailEl = document.querySelector<HTMLElement>(".reader-detail")!;
      const detailBox = detailEl.getBoundingClientRect();
      const firstBody = detailEl.querySelector<HTMLElement>(".reader-content .article-markdown > p")!;
      const bodyBox = firstBody.getBoundingClientRect();
      const tagsBox = detailEl.querySelector<HTMLElement>(".reader-article-tags")!.getBoundingClientRect();
      const relatedBox = detailEl.querySelector<HTMLElement>(".reader-related")!.getBoundingClientRect();
      const contentBox = detailEl.querySelector<HTMLElement>(".reader-content")!.getBoundingClientRect();
      const currentRow = document.querySelector<HTMLElement>(".reader-row[data-current]")!;
      const rowStyle = getComputedStyle(currentRow);
      const surfaceBg = getComputedStyle(detailEl).backgroundColor;
      const indicatorWidth = parseFloat(getComputedStyle(currentRow, "::before").width);
      const stickyPos = getComputedStyle(detailEl.querySelector<HTMLElement>(".reader-canvas-bar")!).position;
      return {
        canvasRatio: detailBox.width / innerWidth,
        bodyTop: bodyBox.top,
        bodyBottom: bodyBox.bottom,
        tagsBelowContent: tagsBox.top > contentBox.top,
        relatedBelowTags: relatedBox.top > tagsBox.top,
        currentRowBg: rowStyle.backgroundColor,
        surfaceBg,
        indicatorWidth,
        stickyPos,
      };
    });
    expect(metrics.canvasRatio).toBeGreaterThanOrEqual(0.55);
    expect(metrics.bodyTop).toBeLessThan(900);
    expect(metrics.tagsBelowContent).toBe(true);
    expect(metrics.relatedBelowTags).toBe(true);
    expect(metrics.currentRowBg).toBe(metrics.surfaceBg);
    expect(metrics.indicatorWidth).toBe(3);
    expect(metrics.stickyPos).toBe("sticky");

    // 2. AI 情报提要无首行「计费归属：共享预算」，保留轻量底角脚注与高重要度 emphasis/warning 徽标
    const summary = detail.getByRole("region", { name: "AI 情报提要" });
    await expect(summary.getByText(/计费归属：/)).toHaveCount(0);
    await expect(summary.locator(".reader-summary-billing")).toHaveText("共享预算");
    await expect(list.getByText("重要度 5/5")).toHaveAttribute("data-tone", "emphasis");
    await expect(list.getByText("重要度 4/5")).toHaveAttribute("data-tone", "warning");

    // 正文内联链接保持下划线区分（WCAG 1.4.1 link-in-text-block）
    const proseLink = detail.locator(".reader-content .article-markdown a").first();
    await expect(proseLink).toBeVisible();
    expect(await proseLink.evaluate((el) => getComputedStyle(el).textDecorationLine)).toContain("underline");

    // 轻量建议标签芯片
    const chip = detail.locator(".reader-suggestion-chip").first();
    await expect(chip).toHaveAttribute("aria-label", "采纳 硅光互连");
    const chipBox = (await chip.boundingBox())!;
    expect(chipBox.height).toBeLessThan(32);

    await checkLayout(page, true);
    await scan(page);
    await photo(page, info, `editorial-reader-${theme}-1440-original`);

    // 3. 来源与标签 Popover 与 .reader-count 两位数（11、99、24）单行不折行
    await list.getByRole("button", { name: /来源与标签/ }).click();
    const filterPopover = page.getByRole("dialog", { name: "来源与标签" });
    await expect(filterPopover).toBeVisible();
    const countMetrics = await filterPopover.locator(".reader-count").evaluateAll((elements) =>
      elements.map((el) => {
        const style = getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        const lineHeight = parseFloat(style.lineHeight) || 18;
        return {
          text: el.textContent?.trim(),
          whiteSpace: style.whiteSpace,
          height: rect.height,
          maxSingleLine: lineHeight * 1.4,
        };
      }),
    );
    expect(countMetrics.length).toBeGreaterThanOrEqual(3);
    for (const metric of countMetrics) {
      expect(metric.whiteSpace).toBe("nowrap");
      expect(metric.height).toBeLessThanOrEqual(metric.maxSingleLine);
    }
    await photo(page, info, `editorial-reader-${theme}-1440-filter-popover`);
    await scan(page);
    await page.keyboard.press("Escape");
    await expect(filterPopover).toHaveCount(0);
    await expect(list.getByRole("button", { name: /来源与标签/ })).toBeFocused();

    // 4. 双语对照 + 一键沉浸阅读 / 展开列表与自动退出
    await detail.getByRole("button", { name: "双语对照", exact: true }).click();
    await expect(detail.locator(".reader-segment")).toHaveCount(2);
    await photo(page, info, `editorial-reader-${theme}-1440-parallel`);
    const immersiveBtn = detail.getByRole("button", { name: "沉浸阅读", exact: true });
    await immersiveBtn.click();
    await expect(page.locator(".reader-grid")).toHaveAttribute("data-immersive", "true");
    await expect(list).toBeHidden();
    const immersiveWidth = (await detail.boundingBox())!.width;
    expect(immersiveWidth).toBeGreaterThanOrEqual(1150);
    const exitImmersiveBtn = detail.getByRole("button", { name: "展开列表", exact: true });
    await expect(exitImmersiveBtn).toBeFocused();
    await photo(page, info, `editorial-reader-${theme}-1440-immersive`);
    await scan(page);
    await exitImmersiveBtn.click();
    await expect(page.locator(".reader-grid")).not.toHaveAttribute("data-immersive");
    await expect(list).toBeVisible();
    await expect(detail.getByRole("button", { name: "沉浸阅读", exact: true })).toBeFocused();

    // 回归验证：双语沉浸 -> 关联报道跳转文章 B -> 关联报道返回文章 A，自动退出沉浸态且列表保持可见
    await detail.getByRole("button", { name: "沉浸阅读", exact: true }).click();
    await expect(page.locator(".reader-grid")).toHaveAttribute("data-immersive", "true");
    await expect(list).toBeHidden();
    const relatedSection = detail.getByRole("region", { name: "关联事件与多源报道" });
    await relatedSection.getByRole("link", { name: "北欧电网运营商调整高密度算力中心并网排队机制" }).click();
    await expect(detail.getByRole("heading", { name: "北欧电网运营商调整高密度算力中心并网排队机制" })).toBeVisible();
    await expect(page.locator(".reader-grid")).not.toHaveAttribute("data-immersive");
    await expect(list).toBeVisible();
    await relatedSection.getByRole("link", { name: "硅光互连芯片突破每毫米 4 Tbps 传输密度阈值" }).click();
    await expect(detail.getByRole("heading", { name: "硅光互连芯片突破每毫米 4 Tbps 传输密度阈值" })).toBeVisible();
    await expect(page.locator(".reader-grid")).not.toHaveAttribute("data-immersive");
    await expect(list).toBeVisible();

    // 5. 多视口（1200/1024/768/390/320）与移动端减负验证
    for (const [width, height] of [[1200, 800], [1024, 768], [768, 1024], [390, 844], [320, 800]] as const) {
      await page.setViewportSize({ width, height });
      await page.goto(width >= 1200 ? `/reader?article=${MOCK_ARTICLE_1}` : "/reader");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(list.getByText("共 12 篇")).toBeVisible();
      if (width < 1200) await expect(page.locator(".reader-shortcuts")).toHaveCount(0);
      await checkLayout(page, true);
      await scan(page);

      if (width === 390) {
        const firstRowBox = (await list.locator(".reader-row").first().boundingBox())!;
        expect(firstRowBox.y).toBeLessThan(520);
        expect(firstRowBox.y + 40).toBeLessThan(height);
        for (const label of ["导入公众号文章", "全部", "未读", "收藏", "筛选与来源"]) {
          const box = (await page.getByRole("button", { name: label, exact: true }).boundingBox())!;
          expect(box.height, `${theme} 390 button ${label}`).toBeGreaterThanOrEqual(44);
        }
        await photo(page, info, `editorial-reader-${theme}-390-list`);

        // 移动端抽屉焦点管理与计数不折行
        const mobileFilter = page.getByRole("button", { name: "筛选与来源" });
        await mobileFilter.click();
        const filterDrawer = page.getByRole("dialog", { name: "筛选与来源" });
        await expect(filterDrawer).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(filterDrawer).toHaveCount(0);
        await expect(mobileFilter).toBeFocused();

        // 打开移动端详情抽屉并校验建议标签触控区 >= 44px
        const rowBtn = list.getByRole("button", { name: /硅光互连芯片突破每毫米/ });
        await rowBtn.click();
        const detailDrawer = page.getByRole("dialog", { name: "文章详情" });
        await expect(detailDrawer).toBeVisible();
        await photo(page, info, `editorial-reader-${theme}-390-detail`);
        const mobileChip = detailDrawer.locator(".reader-suggestion-chip").first();
        await mobileChip.scrollIntoViewIfNeeded();
        expect((await mobileChip.boundingBox())!.height).toBeGreaterThanOrEqual(44);
        await photo(page, info, `editorial-reader-${theme}-390-detail-tags`);
        await scan(page);
        await page.keyboard.press("Escape");
        await expect(detailDrawer).toHaveCount(0);
        await expect(rowBtn).toBeFocused();
      }
    }
  }

  // 6. 快捷键（J/K/M/S/B/T）与 forced-colors 回归检查
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/reader?article=${MOCK_ARTICLE_1}`);
  const detail = page.getByRole("region", { name: "文章详情" });
  await expect(detail.getByRole("heading", { name: "硅光互连芯片突破每毫米 4 Tbps 传输密度阈值" })).toBeVisible();

  await page.keyboard.press("m");
  await expect(detail.getByRole("button", { name: "标为未读", exact: true })).toBeVisible();
  await page.keyboard.press("s");
  await expect(detail.getByRole("button", { name: "取消收藏", exact: true })).toBeVisible();
  await page.keyboard.press("b");
  await expect(page.getByRole("button", { name: "报告选材篮 1 篇" })).toBeVisible();
  await page.keyboard.press("t");
  await expect(page.getByRole("dialog", { name: "编辑文章标签" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "编辑文章标签" })).toHaveCount(0);
  await page.keyboard.press("j");
  await expect(detail.getByRole("heading", { name: "北欧电网运营商调整高密度算力中心并网排队机制" })).toBeVisible();
  await expect(detail.getByText("重试摘要将使用共享预算。")).toBeVisible();
  await page.keyboard.press("j");
  await expect(detail.getByRole("heading", { name: "开源推理引擎发布 FP8 稀疏注意力内核更新" })).toBeVisible();
  await expect(detail.getByText("按需生成一次摘要将使用你的个人 Token 配额。")).toBeVisible();
  await page.keyboard.press("k");
  await expect(detail.getByRole("heading", { name: "北欧电网运营商调整高密度算力中心并网排队机制" })).toBeVisible();

  await page.emulateMedia({ forcedColors: "active" });
  const forcedOutline = await page.locator(".reader-row[data-current]").evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(forcedOutline).toBe("solid");
  expect(errors).toEqual([]);
});
