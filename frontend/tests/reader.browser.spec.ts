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
  await page.getByRole("button", { name: "订阅设置" }).click();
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
        for (const [label, parallel] of [["原文", false], ["双语对照", true]] as const) {
          await detail.getByRole("button", { name: label, exact: true }).click();
          const name = `desktop-${theme}-${width}-${parallel ? "parallel" : "original"}`;
          const geometry = await desktopReaderGeometry(page, parallel);
          if (parallel && width === 1920) {
            expect(geometry.text.reduce((sum, column) => sum + column.width, 0)).toBeGreaterThan(geometry.lineWidthCap);
          }
          await photo(page, info, name);
          desktop.push({ ...geometry, screenshot: name + ".png" });
        }
      }
      await photo(page, info, "reader-" + theme + "-" + width);
      if (width === 1440) await scan(page);
      if (width < 1200) {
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
  const summary = page.getByRole("region", { name: "AI 摘要" });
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
      await expect(summary.getByText("计费归属：共享预算")).toBeVisible();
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
    const readOnlySummary = reader.getByRole("region", { name: "AI 摘要" });
    await expect(readOnlySummary.getByText(previous, { exact: true })).toBeVisible();
    await expect(readOnlySummary.getByText("计费归属：共享预算")).toBeVisible();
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
  await expect(summary.getByText("计费归属：共享预算")).toBeVisible();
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
    await expect(summary.getByText("计费归属：共享预算")).toBeVisible();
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
