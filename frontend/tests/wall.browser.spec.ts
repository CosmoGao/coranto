import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";

const ARTICLE = "港区新增夜间货运班次";
const SECRET_FIXTURE_TEXT = "验收用上游错误";
const viewportSizes = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const metrics = (page: Page) => page.getByRole("region", { name: "情报概览" });
const board = (page: Page) => page.getByRole("region", { name: "卡片墙" });
const stream = (page: Page) => page.getByRole("region", { name: "实时新情报" });
const trends = (page: Page) => page.getByRole("region", { name: "热门标签趋势" });
const health = (page: Page) => page.getByRole("region", { name: "信息源健康" });
const drawer = (page: Page) => page.getByRole("dialog", { name: "文章详情" });
const openCard = (page: Page) => board(page).getByRole("button", { name: "查看文章 " + ARTICLE, exact: true }).first();

test.beforeEach(() => {
  test.skip(process.env.CORANTO_WALL_FIXTURES !== "1", "需启动独立验收数据库并写入大屏夹具。");
});

async function login(page: Page, account = "fixture-wall") {
  await page.goto("/wall");
  await page.getByLabel("邮箱或用户名").fill(account);
  await page.getByLabel(/^密码/).fill("fixture-wall-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "情报大屏", exact: true })).toBeVisible();
}

async function ready(page: Page) {
  await expect(openCard(page)).toBeVisible();
  await expect(stream(page).getByRole("button", { name: "查看文章 " + ARTICLE, exact: true })).toBeVisible();
  await expect(trends(page).getByRole("list", { name: "标签热度条形图" })).toBeVisible();
  await expect(health(page).getByText("港口与交通简报", { exact: true })).toBeVisible();
}

async function screenshot(page: Page, info: TestInfo, file: string) {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  await page.screenshot({ path: info.outputPath("screenshots", file + ".png"), animations: "disabled" });
}

async function theme(page: Page, name: "light" | "dark") {
  await page.getByRole("combobox", { name: "界面主题" }).click();
  await page.getByRole("option", { name: name === "light" ? "浅色" : "深色", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", name);
  await expect(page.getByRole("combobox", { name: "界面主题" })).toBeEnabled();
}

async function checkReflow(page: Page) {
  const geometry = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const chrome = document.querySelector(innerWidth < 1200 ? ".mobile-header" : ".sidebar-brand")!;
    const before = chrome.getBoundingClientRect().top;
    main.scrollTop = main.scrollHeight;
    const result = {
      width: innerWidth, documentWidth: document.documentElement.scrollWidth,
      mainWidth: main.clientWidth, scrollWidth: main.scrollWidth, scrollTop: main.scrollTop,
      shellShift: chrome.getBoundingClientRect().top - before, documentScroll: document.scrollingElement?.scrollTop,
      bodyOverflow: getComputedStyle(document.body).overflowY,
      fontSize: getComputedStyle(document.body).fontSize, lineHeight: getComputedStyle(document.body).lineHeight,
    };
    main.scrollTop = 0;
    return result;
  });
  expect(geometry.documentWidth).toBeLessThanOrEqual(geometry.width);
  expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.mainWidth + 1);
  expect(geometry.scrollTop).toBeGreaterThan(0);
  expect(geometry.shellShift).toBe(0);
  expect(geometry.documentScroll).toBe(0);
  expect(geometry.bodyOverflow).toBe("hidden");
  expect(geometry.fontSize).toBe(geometry.width < 768 ? "16px" : "14px");
  expect(geometry.lineHeight).toBe(geometry.width < 768 ? "24px" : "22px");
  const control = await page.getByRole("button", { name: "全屏投屏" }).boundingBox();
  expect(control?.height).toBeGreaterThanOrEqual(geometry.width < 768 ? 44 : 36);
}

async function checkAxe(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map((node) => node.target) }))).toEqual([]);
}

async function checkColumnSelection(page: Page) {
  const options = page.getByRole("group", { name: "卡片分栏方式" });
  const light = ["rgb(29, 78, 216)", "rgb(239, 246, 255)"];
  const dark = ["rgb(191, 219, 254)", "rgb(30, 58, 138)"];
  for (const name of ["信息源", "主题标签"]) {
    const button = options.getByRole("button", { name, exact: true });
    await button.press("Space");
    await expect(button).toBeFocused();
    await expect(options.getByRole("button", { pressed: true })).toHaveText(name);
    await expect(button.locator("svg")).toHaveAttribute("stroke", "currentColor");
    const colors = await button.evaluate((node) => {
      const root = document.documentElement;
      const originalTheme = root.dataset.theme ?? "light";
      const label = node.querySelector(".button-content")!;
      try {
        // 立即读取浅→深和深→浅切换后的颜色，避免等到过渡结束。
        return ["light", "dark", "light"].map((mode) => {
          root.dataset.theme = mode;
          return [getComputedStyle(label).color, getComputedStyle(node).backgroundColor];
        });
      } finally {
        root.dataset.theme = originalTheme;
      }
    });
    expect(colors).toEqual([light, dark, light]);
  }
}

async function nativeZoom(page: Page, baseURL: string, info: TestInfo) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "Coranto 大屏缩放验收", version: "1.0", manifest_version: 3, permissions: ["tabs"],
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
    await ready(zoomed);
    const worker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker");
    const initial = await zoomed.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ baseURL, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const target = (await chrome.tabs.query({})).find((tab) => tab.url?.startsWith(baseURL));
        if (!target) throw new Error("缺少大屏缩放验收页面");
        await chrome.tabs.setZoom(target.id, factor);
      }, { baseURL, factor });
      await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await zoomed.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      await checkReflow(zoomed);
      for (const mode of ["light", "dark"] as const) {
        await zoomed.evaluate((value) => { document.documentElement.dataset.theme = value; }, mode);
        const trigger = openCard(zoomed);
        await trigger.focus();
        await zoomed.keyboard.press("Enter");
        await expect(drawer(zoomed).getByRole("link", { name: "打开阅读器" })).toBeVisible();
        await zoomed.keyboard.press("Escape");
        await expect(trigger).toBeFocused();
        await zoomed.locator("main").evaluate((node) => { node.scrollTop = 0; });
        const capture = await browser.newCDPSession(zoomed);
        const { data } = await capture.send("Page.captureScreenshot", { format: "png", fromSurface: true });
        await writeFile(info.outputPath("screenshots", "wall-" + mode + "-" + factor + "x.png"), Buffer.from(data, "base64"));
        await capture.detach();
      }
    }
  } finally {
    await browser.close();
  }
}

test("首次加载、空态和互不影响的局部失败", async ({ page }, info) => {
  let releaseOverview!: () => void;
  const delayed = new Promise<void>((resolve) => { releaseOverview = resolve; });
  await page.route("**/api/v1/wall/overview", async (route) => { await delayed; await route.continue(); });
  try {
    await login(page, "fixture-wall-empty");
    await expect(metrics(page).getByText("正在加载情报概览…")).toBeVisible();
    await expect(board(page).getByText("暂无带主题标签的文章。")).toBeVisible();
    await expect(stream(page).getByText(/尚无新情报/)).toBeVisible();
  } finally {
    releaseOverview();
  }
  await expect(metrics(page).locator(".wall-metric-value")).toHaveText(["0", "0", "0", "0"]);
  await expect(health(page).getByText(/暂无订阅源/)).toBeVisible();
  await expect(trends(page).getByText(/暂无打标记录/)).toBeVisible();
  await screenshot(page, info, "wall-light-empty");
  await theme(page, "dark");
  await screenshot(page, info, "wall-dark-empty");

  await page.route("**/api/v1/wall/trending-tags?window=7d", async (route) => {
    await route.fulfill({ status: 503, json: { error: { message: "标签趋势暂不可用，请稍后重试。" } } });
  }, { times: 1 });
  await trends(page).getByRole("button", { name: "7 天" }).click();
  await expect(trends(page).getByText("标签趋势暂不可用，请稍后重试。")).toBeVisible();
  await expect(health(page).getByText(/暂无订阅源/)).toBeVisible();
  await screenshot(page, info, "wall-dark-local-error");
  await trends(page).getByRole("button", { name: "重试热门标签趋势" }).click();
  await expect(trends(page).getByText(/暂无打标记录/)).toBeVisible();
  await expect(trends(page).getByRole("button", { name: "7 天" })).toHaveAttribute("aria-pressed", "true");
});

test("卡片、增量轮询、数据表、键盘抽屉与投屏", async ({ page }, info) => {
  await page.clock.install();
  await login(page);
  await ready(page);
  await expect(metrics(page).locator(".wall-metric-value")).toHaveText(["6", "3", "8", "2"]);
  await expect(stream(page).getByText("订阅静默验证文章")).toHaveCount(0);
  await expect(health(page).getByText("采集超时，可稍后重试。")).toBeVisible();
  await expect(health(page)).not.toContainText(SECRET_FIXTURE_TEXT);
  await expect(health(page).getByRole("link", { name: "管理信息源" })).toHaveAttribute("href", "/sources");

  const source = board(page).getByRole("button", { name: "信息源", exact: true });
  await source.click();
  await expect(board(page).getByRole("heading", { name: "港口与交通简报", exact: true })).toBeVisible();
  await expect(board(page).getByRole("button", { name: "查看文章 订阅静默验证文章" })).toBeVisible();
  await board(page).getByRole("button", { name: "主题标签", exact: true }).click();
  const chart = trends(page).getByRole("list", { name: "标签热度条形图" });
  await expect(chart.getByRole("listitem")).toHaveCount(6);
  await expect(chart.getByText("3 篇", { exact: true })).toBeVisible();
  await expect(chart.locator(".wall-bar > span").evaluateAll((bars) =>
    bars.map((bar) => getComputedStyle(bar).getPropertyValue("--wall-series").trim().toLowerCase())
  )).resolves.toEqual(await page.evaluate(() =>
    Array.from({ length: 6 }, (_, index) =>
      getComputedStyle(document.documentElement).getPropertyValue("--color-chart-" + (index + 1)).trim().toLowerCase())
  ));
  await trends(page).getByRole("button", { name: "查看表格" }).click();
  const table = trends(page).getByRole("table", { name: /标签趋势数据/ });
  await expect(table.getByRole("row")).toHaveCount(8);
  await trends(page).getByRole("button", { name: "7 天" }).click();
  await expect(table.getByRole("row", { name: /城市交通 4 0 \+4/ })).toBeVisible();
  await trends(page).getByRole("button", { name: "查看图表" }).click();

  let releasePoll!: () => void;
  const held = new Promise<void>((resolve) => { releasePoll = resolve; });
  const fetchDelta = page.waitForRequest((request) =>
    request.url().includes("/wall/stream?") && new URL(request.url()).searchParams.has("since_id"));
  await page.route("**/api/v1/wall/stream?*", async (route) => {
    const upstream = await route.fetch();
    await held;
    await route.fulfill({ response: upstream });
  }, { times: 1 });
  try {
    await page.clock.fastForward(31_000);
    const deltaParams = new URL((await fetchDelta).url()).searchParams;
    expect(deltaParams.get("since")).toMatch(/T.+Z$/);
    expect(deltaParams.get("since_id")).toMatch(/^[0-9a-f-]{36}$/);
    await expect(stream(page).getByRole("status")).toHaveText(/刷新中/);
    await expect(stream(page).getByRole("button", { name: "查看文章 " + ARTICLE, exact: true })).toBeVisible();
    await screenshot(page, info, "wall-light-refresh");
  } finally {
    releasePoll();
  }
  const refresh = stream(page).getByRole("button", { name: "刷新实时新情报" });
  await expect(refresh).toBeEnabled();
  const manual = page.waitForResponse((response) => response.url().includes("/wall/stream?") && response.ok());
  await refresh.click();
  await manual;
  await expect(stream(page).getByRole("button", { name: "查看文章 " + ARTICLE, exact: true })).toHaveCount(1);

  const trigger = openCard(page);
  await trigger.focus();
  await page.keyboard.press("Enter");
  const details = drawer(page);
  await expect(details.getByRole("button", { name: "关闭", exact: true })).toBeFocused();
  await expect(details.getByRole("heading", { name: ARTICLE })).toBeVisible();
  await expect(details.getByText("Port adds overnight freight services")).toBeVisible();
  await expect(details.getByText("下一次复核会比较样本变化。")).toBeVisible();
  await expect(details.getByText(/The editorial team published/)).toBeVisible();
  await expect(details.locator("[data-fixture-raw]")).toHaveCount(0);
  for (const key of ["Tab", "Tab", "Tab", "Tab", "Shift+Tab"]) {
    await page.keyboard.press(key);
    await expect(details.locator(":focus")).toHaveCount(1);
  }
  await screenshot(page, info, "wall-light-detail");
  await page.keyboard.press("Escape");
  await expect(details).toHaveCount(0);
  await expect(trigger).toBeFocused();

  await page.getByRole("button", { name: "全屏投屏" }).click();
  await expect.poll(() => page.evaluate(() => document.fullscreenElement === document.documentElement)).toBe(true);
  await expect(page.getByRole("navigation", { name: "主导航" })).toHaveCount(0);
  await screenshot(page, info, "wall-light-fullscreen");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "全屏投屏" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.fullscreenElement)).toBeNull();
  await expect(page.getByRole("navigation", { name: "主导航" })).toBeVisible();

  await stream(page).getByRole("button", { name: "查看文章 " + ARTICLE, exact: true }).click();
  await expect(details.getByRole("heading", { name: ARTICLE })).toBeVisible();
  await details.getByRole("link", { name: "打开阅读器" }).click();
  await expect(page).toHaveURL(/\/reader\?article=[0-9a-f-]+$/);
  await expect(page.getByRole("heading", { name: ARTICLE, exact: true })).toBeVisible();
});

test("浅深同数据、五档视口、原生浏览器缩放与无障碍", async ({ page, baseURL }, info) => {
  await login(page);
  await ready(page);
  for (const mode of ["light", "dark"] as const) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await theme(page, mode);
    await checkAxe(page);
    for (const [width, height] of viewportSizes) {
      await page.setViewportSize({ width, height });
      await checkReflow(page);
      await screenshot(page, info, "wall-" + mode + "-" + width);
      if (width === 390 || width === 1440) {
        await trends(page).scrollIntoViewIfNeeded();
        await screenshot(page, info, "wall-" + mode + "-" + width + "-trends");
        await health(page).scrollIntoViewIfNeeded();
        await screenshot(page, info, "wall-" + mode + "-" + width + "-health");
      }
    }
    await openCard(page).click();
    await expect(drawer(page).getByRole("heading", { name: ARTICLE })).toBeVisible();
    await checkAxe(page);
    await screenshot(page, info, "wall-" + mode + "-320-detail");
    await drawer(page).getByRole("button", { name: "关闭", exact: true }).click();
    await expect(openCard(page)).toBeFocused();
  }
  await nativeZoom(page, baseURL!, info);
  await page.setViewportSize({ width: 1440, height: 900 });
  await checkColumnSelection(page);
});
