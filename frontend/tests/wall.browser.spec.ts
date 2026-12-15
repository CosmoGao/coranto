import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Locator, type Page, type Request, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import type { Tag } from "../src/api/reader";
import type { Page as SourcePage, Source } from "../src/api/sources";
import type { WallLayoutView } from "../src/api/wall";

const ARTICLE = "港区新增夜间货运班次";
const SECRET_FIXTURE_TEXT = "验收用上游错误";
const viewportSizes = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const metrics = (page: Page) => page.getByRole("region", { name: "情报概览" });
const clusters = (page: Page) => page.getByRole("region", { name: "热点事件" });
const board = (page: Page) => page.getByRole("region", { name: "卡片墙" });
const stream = (page: Page) => page.getByRole("region", { name: "实时新情报" });
const trends = (page: Page) => page.getByRole("region", { name: "热门标签趋势" });
const health = (page: Page) => page.getByRole("region", { name: "信息源健康" });
const drawer = (page: Page) => page.getByRole("dialog", { name: "文章详情" });
const layoutDrawer = (page: Page) => page.getByRole("dialog", { name: "自定义布局", exact: true });
const layoutTrigger = (page: Page) => page.getByRole("button", { name: "自定义布局", exact: true });
const enterPresentation = (page: Page) => page.getByRole("button", { name: "全屏投屏", exact: true });
const leavePresentation = (page: Page) => page.getByRole("button", { name: "退出投屏", exact: true });
const wallLayoutEndpoint = "/api/v1/wall/layout";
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

async function tabTo(page: Page, target: Locator) {
  for (let step = 0; step < 55; step += 1) {
    if (await target.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function choose(page: Page, control: Locator, value: string) {
  await tabTo(page, control);
  await page.keyboard.press("Enter");
  const option = page.getByRole("option", { name: value, exact: true });
  await expect(option).toBeVisible();
  const options = page.getByRole("option");
  const optionIndex = () => options.evaluateAll((nodes) => nodes.findIndex((node) => node === document.activeElement));
  await expect.poll(optionIndex).toBeGreaterThanOrEqual(0);
  let current = await optionIndex();
  const desired = (await options.allTextContents()).findIndex((label) => label === value);
  expect(desired).toBeGreaterThanOrEqual(0);
  while (current !== desired) {
    const direction = current < desired ? 1 : -1;
    await page.keyboard.press(direction > 0 ? "ArrowDown" : "ArrowUp");
    current += direction;
    await expect.poll(optionIndex).toBe(current);
  }
  await expect(option).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(control).toBeFocused();
}

async function openLayout(page: Page) {
  await layoutTrigger(page).press("Enter");
  await expect(layoutDrawer(page).getByRole("button", { name: "关闭", exact: true })).toBeFocused();
}

async function checkLayoutReflow(page: Page) {
  const result = await layoutDrawer(page).evaluate((dialog) => {
    const body = dialog.querySelector(".overlay-body")!;
    const footer = dialog.querySelector(".form-actions")!;
    const footerTop = footer.getBoundingClientRect().top;
    body.scrollTop = body.scrollHeight;
    const clockBottom = dialog.querySelector(".wall-layout-fields:last-child .checkbox-field")!.getBoundingClientRect().bottom;
    const measured = {
      actual: body.scrollWidth, available: body.clientWidth, width: dialog.getBoundingClientRect().width,
      viewport: innerWidth, height: innerHeight, footerBottom: footer.getBoundingClientRect().bottom,
      footerShift: footer.getBoundingClientRect().top - footerTop, fieldVisible: clockBottom <= footerTop,
      windowScroll: document.scrollingElement!.scrollTop,
    };
    body.scrollTop = 0;
    return measured;
  });
  expect(result.actual).toBeLessThanOrEqual(result.available + 1);
  expect(result.width).toBeLessThanOrEqual(result.viewport);
  expect(result.footerBottom).toBeLessThanOrEqual(result.height);
  expect(result.footerShift).toBe(0);
  expect(result.fieldVisible).toBe(true);
  expect(result.windowScroll).toBe(0);
  const save = layoutDrawer(page).getByRole("button", { name: "保存布局" });
  expect((await save.boundingBox())?.height).toBeGreaterThanOrEqual(result.viewport < 768 ? 44 : 36);
}

async function checkPresentationReflow(page: Page) {
  await expect(page.getByRole("heading", { name: "邸报 Coranto · 情报大屏", exact: true })).toBeVisible();
  await expect(page.locator(".wall-page")).toHaveAttribute("data-presenting", "true");
  await expect(page.locator(".sidebar")).toBeHidden();
  await expect(page.locator(".mobile-header")).toBeHidden();
  const result = await page.evaluate(() => {
    const content = document.querySelector(".wall-content")!;
    const bar = document.querySelector(".wall-presentation-bar")!;
    const top = bar.getBoundingClientRect().top;
    content.scrollTop = content.scrollHeight;
    const geometry = {
      width: innerWidth, documentWidth: document.documentElement.scrollWidth, scrollerWidth: content.clientWidth,
      contentWidth: content.scrollWidth, scrollTop: content.scrollTop, barShift: bar.getBoundingClientRect().top - top,
      barBottom: bar.getBoundingClientRect().bottom, height: innerHeight, windowScroll: document.scrollingElement!.scrollTop,
    };
    content.scrollTop = 0;
    return geometry;
  });
  expect(result.documentWidth).toBeLessThanOrEqual(result.width);
  expect(result.contentWidth).toBeLessThanOrEqual(result.scrollerWidth + 1);
  expect(result.scrollTop).toBeGreaterThan(0);
  expect(result.barShift).toBe(0);
  expect(result.barBottom).toBeLessThan(result.height);
  expect(result.windowScroll).toBe(0);
  expect((await leavePresentation(page).boundingBox())?.height).toBeGreaterThanOrEqual(result.width < 768 ? 44 : 36);
}

async function checkColumnSelection(page: Page) {
  const options = page.getByRole("group", { name: "卡片分栏方式" });
  const light = ["rgb(24, 51, 84)", "rgb(230, 238, 246)"];
  const dark = ["rgb(185, 211, 240)", "rgb(33, 45, 60)"];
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

async function checkEditorialSignals(page: Page) {
  // KPI 字号升级至 28-32px（30px），保留 tabular-nums，异常信息源卡片高亮
  const kpiStyles = await metrics(page).locator(".wall-metric").evaluateAll((cards) =>
    cards.map((card) => {
      const value = card.querySelector<HTMLElement>(".wall-metric-value")!;
      const style = getComputedStyle(value);
      return {
        alert: card.getAttribute("data-alert"),
        fontSize: parseFloat(style.fontSize),
        fontWeight: Number(style.fontWeight),
        tabular: style.fontVariantNumeric,
        color: style.color,
      };
    }),
  );
  expect(kpiStyles).toHaveLength(4);
  for (const item of kpiStyles) {
    expect(item.fontSize).toBeGreaterThanOrEqual(28);
    expect(item.fontSize).toBeLessThanOrEqual(32);
    expect(item.fontWeight).toBeGreaterThanOrEqual(700);
    expect(item.tabular).toContain("tabular-nums");
  }
  expect(kpiStyles[3].alert).toBe("true");
  expect(kpiStyles[3].color).not.toBe(kpiStyles[0].color);

  // 热点事件卡片为单一整卡按钮，无嵌套按钮且包含来源徽标、报道数、标题与摘要
  const clusterCards = clusters(page).locator("button.wall-cluster-card");
  await expect(clusterCards.first()).toBeVisible();
  expect(await clusterCards.first().locator("button").count()).toBe(0);
  await expect(clusterCards.first().locator(".wall-cluster-meta")).toContainText("2 个来源");
  await expect(clusterCards.first().locator(".wall-cluster-title")).toBeVisible();

  // 高重要度 5/5（emphasis）与 4/5（warning）清晰区别于普通中性标签
  const badgeStyles = await page.evaluate(() => {
    const pick = (selector: string) => {
      const node = document.querySelector<HTMLElement>(selector);
      if (!node) return null;
      const style = getComputedStyle(node);
      return { bg: style.backgroundColor, color: style.color, text: node.textContent?.trim() ?? "" };
    };
    return {
      streamFive: pick('section:has(h2 svg.lucide-radio) .badge[data-tone="emphasis"]'),
      streamFour: pick('section:has(h2 svg.lucide-radio) .badge[data-tone="warning"]'),
      boardFive: pick('section.wall-board .badge[data-tone="emphasis"]'),
      boardFour: pick('section.wall-board .badge[data-tone="warning"]'),
      boardNeutral: pick('section.wall-board .badge[data-tone="neutral"]'),
    };
  });
  expect(badgeStyles.streamFive?.text).toContain("高重要度 5/5");
  expect(badgeStyles.streamFour?.text).toContain("高重要度 4/5");
  expect(badgeStyles.boardFive?.text).toContain("高重要度 5/5");
  expect(badgeStyles.boardFour?.text).toContain("高重要度 4/5");
  expect(badgeStyles.boardNeutral).not.toBeNull();
  expect(badgeStyles.boardFive!.bg).not.toBe(badgeStyles.boardNeutral!.bg);
  expect(badgeStyles.boardFour!.bg).not.toBe(badgeStyles.boardNeutral!.bg);
  expect(badgeStyles.boardFive!.bg).not.toBe(badgeStyles.boardFour!.bg);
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
        const captureZoom = async (state: string) => {
          const { data } = await capture.send("Page.captureScreenshot", { format: "png", fromSurface: true });
          await writeFile(info.outputPath("screenshots", state + "-" + mode + "-" + factor + "x.png"), Buffer.from(data, "base64"));
        };
        await captureZoom("wall");
        await openLayout(zoomed);
        await checkLayoutReflow(zoomed);
        await captureZoom("layout");
        await zoomed.keyboard.press("Escape");
        await expect(layoutTrigger(zoomed)).toBeFocused();
        await enterPresentation(zoomed).press("Enter");
        await expect(leavePresentation(zoomed)).toBeFocused();
        await checkPresentationReflow(zoomed);
        await captureZoom("presentation");
        await zoomed.keyboard.press("Escape");
        await expect(enterPresentation(zoomed)).toBeFocused();
        await expect.poll(() => zoomed.evaluate(() => document.fullscreenElement)).toBeNull();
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
  await expect(enterPresentation(page)).toBeFocused();
  await expect.poll(() => page.evaluate(() => document.fullscreenElement)).toBeNull();
  await expect(page.getByRole("navigation", { name: "主导航" })).toBeVisible();

  await stream(page).getByRole("button", { name: "查看文章 " + ARTICLE, exact: true }).click();
  await expect(details.getByRole("heading", { name: ARTICLE })).toBeVisible();
  await details.getByRole("link", { name: "打开阅读器" }).click();
  await expect(page).toHaveURL(/\/reader\?article=[0-9a-f-]+$/);
  await expect(page.getByRole("heading", { name: ARTICLE, exact: true })).toBeVisible();
});

test("浅深同数据、五档视口、原生浏览器缩放与无障碍", async ({ page, browser, baseURL }, info) => {
  await login(page);
  await ready(page);
  for (const mode of ["light", "dark"] as const) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await theme(page, mode);
    await checkAxe(page);
    await checkEditorialSignals(page);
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
      const spans = await page.locator(".wall-grid-item").evaluateAll((items) =>
        items.map((item) => item.getAttribute("data-span")),
      );
      expect(spans).toEqual(["full", "wide", "wide", "narrow", "narrow", "narrow"]);
      const splitGeometry = await page.locator(".wall-band-split").evaluate((split) => {
        const main = split.querySelector(".wall-band-main")!;
        const aside = split.querySelector(".wall-band-aside")!;
        const mainRect = main.getBoundingClientRect();
        const asideRect = aside.getBoundingClientRect();
        return {
          columns: getComputedStyle(split).gridTemplateColumns.trim().split(/\s+/).length,
          mainRight: mainRect.right,
          asideLeft: asideRect.left,
          mainBottom: mainRect.bottom,
          asideTop: asideRect.top,
        };
      });
      if (width >= 1000) {
        expect(splitGeometry.columns).toBe(2);
        expect(splitGeometry.asideLeft).toBeGreaterThanOrEqual(splitGeometry.mainRight - 1);
      } else {
        expect(splitGeometry.columns).toBe(1);
        expect(splitGeometry.asideTop).toBeGreaterThanOrEqual(splitGeometry.mainBottom - 1);
      }
      if (width === 1440) {
        const clusterBox = (await clusters(page).boundingBox())!;
        const boardBox = (await board(page).boundingBox())!;
        const gap = boardBox.y - (clusterBox.y + clusterBox.height);
        expect(gap).toBeGreaterThanOrEqual(0);
        expect(gap).toBeLessThanOrEqual(48);
      }
      await openLayout(page);
      await checkLayoutReflow(page);
      if (width === 1440 || width === 390) await checkAxe(page);
      await screenshot(page, info, "layout-" + mode + "-" + width);
      await page.keyboard.press("Escape");
      await expect(layoutTrigger(page)).toBeFocused();
      await enterPresentation(page).press("Enter");
      await expect(leavePresentation(page)).toBeFocused();
      await checkPresentationReflow(page);
      if (width === 1440 || width === 390) await checkAxe(page);
      await screenshot(page, info, "presentation-" + mode + "-" + width);
      await page.keyboard.press("Escape");
      await expect(enterPresentation(page)).toBeFocused();
      await expect.poll(() => page.evaluate(() => document.fullscreenElement)).toBeNull();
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
  await page.emulateMedia({ forcedColors: "active" });
  const clusterCard = clusters(page).locator("button.wall-cluster-card").first();
  await expect(clusterCard).toHaveCSS("border-top-style", "solid");
  await expect(clusterCard).toHaveCSS("border-top-width", "1px");
  await expect(metrics(page).locator('.wall-metric[data-alert="true"]')).toHaveCSS("border-left-width", "3px");
  await expect(board(page).locator('.badge[data-tone="emphasis"]').first()).toHaveCSS("border-top-style", "solid");
  await openLayout(page);
  const close = layoutDrawer(page).getByRole("button", { name: "关闭", exact: true });
  await expect(close).toHaveCSS("outline-style", "solid");
  await expect(close).toHaveCSS("outline-width", "2px");
  await page.keyboard.press("Escape");
  await expect(layoutTrigger(page)).toBeFocused();

  const touch = await browser.newContext({
    baseURL, hasTouch: true, viewport: { width: 390, height: 844 },
    storageState: await page.context().storageState(),
  });
  try {
    const small = await touch.newPage();
    await small.goto("/wall");
    expect(await small.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    await layoutTrigger(small).tap();
    const editor = layoutDrawer(small);
    await editor.getByRole("button", { name: "配置 情报概览" }).tap();
    await editor.getByLabel("自定义标题").tap();
    await small.setViewportSize({ width: 390, height: 400 });
    await checkLayoutReflow(small);
    await expect(editor.getByRole("button", { name: "保存布局" })).toBeInViewport();
  } finally {
    await touch.close();
  }
});

test("布局支持键盘和指针排序、聚焦筛选、保存、重载和确认重置", async ({ page }, info) => {
  await login(page);
  await ready(page);
  await theme(page, "light");
  await page.getByRole("link", { name: "阅读器", exact: true }).click();
  await expect(page).toHaveURL(/\/reader$/);
  await page.getByRole("link", { name: "情报大屏", exact: true }).click();
  const origin = new URL(page.url()).origin;
  try {
    await tabTo(page, layoutTrigger(page));
    await page.keyboard.press("Enter");
    const editor = layoutDrawer(page);
    const save = editor.getByRole("button", { name: "保存布局", exact: true });
    const moveUp = editor.getByRole("button", { name: "上移 热点事件" });
    await tabTo(page, moveUp);
    await page.keyboard.press("Space");
    await expect(moveUp).toBeFocused();
    await expect(moveUp).toHaveAttribute("aria-disabled", "true");
    await expect(editor.locator("[aria-live=polite]")).toHaveText("热点事件已移到第 1 位，共 6 个组件。");
    await page.keyboard.press("Enter");
    await expect(editor.locator("[data-wall-widget-editor]").first()).toHaveAttribute("data-wall-widget-editor", "w-clusters");
    const grip = editor.locator('[data-wall-widget-editor="w-stream"] .wall-drag-handle');
    const target = editor.locator('[data-wall-widget-editor="w-overview"]');
    const from = (await grip.boundingBox())!;
    const to = (await target.boundingBox())!;
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 8 });
    await page.mouse.up();
    await expect(editor.locator("[data-wall-widget-editor]").nth(1)).toHaveAttribute("data-wall-widget-editor", "w-stream");

    async function activate(button: Locator, key = "Enter") {
      await tabTo(page, button);
      await page.keyboard.press(key);
    }
    await activate(editor.getByRole("button", { name: "配置 实时新情报" }));
    await activate(editor.getByRole("checkbox", { name: "显示组件" }), "Space");
    await activate(editor.getByRole("button", { name: "移除 卡片墙" }));

    const kind = editor.getByRole("combobox", { name: "组件类型" });
    const add = editor.getByRole("button", { name: "添加组件" });
    await choose(page, kind, "标签聚焦");
    await activate(add);
    await expect(editor.getByRole("button", { name: "配置 标签聚焦" })).toBeFocused();
    await activate(save);
    await expect(editor.getByRole("alert")).toBeFocused();
    await expect(editor.getByRole("group", { name: "标签 必选" })).toHaveAttribute("aria-invalid", "true");
    await tabTo(page, editor.getByLabel("自定义标题"));
    await page.keyboard.insertText("交通重点");
    await activate(editor.getByRole("checkbox", { name: "城市交通" }), "Space");
    await choose(page, editor.getByRole("combobox", { name: "组件宽度" }), "整行");
    await choose(page, editor.getByRole("combobox", { name: "最低重要度" }), "4 / 5");

    await activate(add);
    await tabTo(page, editor.getByLabel("自定义标题"));
    await page.keyboard.insertText("雨洪动态");
    await activate(editor.getByRole("checkbox", { name: "雨洪管理" }), "Space");
    await choose(page, kind, "信息源聚焦");
    await activate(add);
    await tabTo(page, editor.getByLabel("自定义标题"));
    await page.keyboard.insertText("生态通讯");
    await activate(editor.getByRole("checkbox", { name: "城市生态通讯" }), "Space");
    await choose(page, editor.getByRole("combobox", { name: "刷新间隔" }), "15 秒");
    await choose(page, editor.getByRole("combobox", { name: "显示密度" }), "紧凑");
    await activate(editor.getByRole("checkbox", { name: "显示时钟" }), "Space");
    await screenshot(page, info, "layout-custom-settings");
    await page.keyboard.press("Escape");
    const discard = page.getByRole("dialog", { name: "放弃本次修改？" });
    await expect(discard.getByRole("button", { name: "继续编辑" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(editor.getByRole("checkbox", { name: "显示时钟" })).not.toBeChecked();
    await page.evaluate(() => history.back());
    await expect(discard.getByRole("button", { name: "继续编辑" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/wall$/);
    await expect(editor.getByRole("checkbox", { name: "显示时钟" })).not.toBeChecked();
    const beforeReload = page.waitForEvent("dialog", { predicate: (dialog) => dialog.type() === "beforeunload" });
    await page.evaluate(() => { setTimeout(() => location.reload(), 0); });
    await (await beforeReload).dismiss();
    await expect(editor.getByRole("checkbox", { name: "显示时钟" })).not.toBeChecked();

    const stored = page.waitForResponse((response) => response.url().endsWith(wallLayoutEndpoint)
      && response.request().method() === "PUT");
    await activate(save);
    expect((await stored).ok()).toBe(true);
    await expect(editor).toHaveCount(0);
    await expect(layoutTrigger(page)).toBeFocused();
    const persisted = await (await page.request.get(wallLayoutEndpoint)).json() as WallLayoutView;
    expect(persisted.presentation).toEqual({ refresh_interval_seconds: 15, show_clock: false, density: "compact" });
    expect(persisted.widgets.map(({ type }) => type)).toEqual([
      "clusters", "stream", "overview", "trends", "source_health", "tag_feed", "tag_feed", "source_feed",
    ]);

    await page.reload();
    const tags = page.getByRole("region", { name: "交通重点" });
    const otherTags = page.getByRole("region", { name: "雨洪动态" });
    const sources = page.getByRole("region", { name: "生态通讯" });
    await expect(tags.getByRole("button", { name: "查看文章 " + ARTICLE })).toBeVisible();
    await expect(tags.getByRole("button", { name: /查看文章 / })).toHaveCount(1);
    await expect(otherTags.getByRole("button", { name: /查看文章 街区开放雨水花园/ })).toBeVisible();
    await expect(sources.getByRole("button", { name: /查看文章 街区开放雨水花园/ })).toBeVisible();
    await expect(stream(page)).toHaveCount(0);
    await expect(board(page)).toHaveCount(0);
    await expect(tags.locator("..")).toHaveAttribute("data-span", "full");
    await expect(page.locator(".wall-band-wide")).toHaveCount(1);
    await expect(page.locator(".wall-band-narrow")).toHaveCount(2);
    await tags.scrollIntoViewIfNeeded();
    await screenshot(page, info, "wall-custom-feeds");

    await openLayout(page);
    const resetButton = editor.getByRole("button", { name: "恢复默认布局", exact: true });
    await activate(resetButton);
    const confirm = page.getByRole("dialog", { name: "恢复默认布局？" });
    await expect(confirm.getByRole("button", { name: "取消", exact: true })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(resetButton).toBeFocused();
    await page.keyboard.press("Enter");
    await activate(confirm.getByRole("button", { name: "恢复默认布局", exact: true }));
    await expect(editor).toHaveCount(0);
    await expect(layoutTrigger(page)).toBeFocused();
    await ready(page);
    expect((await (await page.request.get(wallLayoutEndpoint)).json()).is_default).toBe(true);
  } finally {
    await page.request.delete(wallLayoutEndpoint, { headers: { Origin: origin } });
  }
});

test("投屏统一轮询八类组件、保留旧数据、后台停刷并快捷切换主题", async ({ page }, info) => {
  await login(page);
  await ready(page);
  await theme(page, "light");
  const origin = new URL(page.url()).origin;
  const layout = await (await page.request.get(wallLayoutEndpoint)).json() as WallLayoutView;
  const tags = await (await page.request.get("/api/v1/tags")).json() as Tag[];
  const sources = await (await page.request.get("/api/v1/sources")).json() as SourcePage<Source>;
  const tag = tags.find(({ name }) => name === "城市交通")!;
  const source = sources.items.find(({ title }) => title === "城市生态通讯")!;
  const initial = await page.request.put(wallLayoutEndpoint, {
    headers: { Origin: origin },
    data: {
      schema_version: 1, presentation: { refresh_interval_seconds: 15, show_clock: false, density: "compact" },
      widgets: [...layout.widgets,
        { id: "traffic", type: "tag_feed", title: "交通关注", span: "wide", visible: true,
          config: { tag_ids: [tag.id], tag_mode: "or", limit: 3 } },
        { id: "ecology", type: "source_feed", title: "生态关注", span: "narrow", visible: true,
          config: { source_ids: [source.id], limit: 3 } },
      ],
    },
  });
  expect(initial.ok()).toBe(true);
  try {
    await page.clock.install();
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.reload();
    await ready(page);
    const traffic = page.getByRole("region", { name: "交通关注" });
    const ecology = page.getByRole("region", { name: "生态关注" });
    await expect(traffic.getByRole("button", { name: "查看文章 " + ARTICLE })).toBeVisible();
    await expect(ecology.getByRole("button", { name: /查看文章 街区开放雨水花园/ })).toBeVisible();
    await expect(page.getByRole("region", { name: "热点事件" }).getByText("2 个来源")).toBeVisible();
    await enterPresentation(page).press("Enter");
    const bar = page.locator(".wall-presentation-bar");
    const status = bar.locator(".wall-sync");
    await expect(bar.locator("time")).toHaveCount(0);
    await expect(page.locator(".wall-page")).toHaveAttribute("data-density", "compact");
    await expect(page.locator(".wall-bands")).toHaveCSS("row-gap", "12px");
    await expect(page.locator(".wall-band-split")).toHaveCSS("column-gap", "12px");
    await expect(status).toHaveText(/每 15 秒静默刷新 · 上次同步 \d{2}:\d{2}:\d{2}/);
    await expect(status).toHaveCSS("animation-name", "none");

    const requests: string[] = [];
    page.on("request", (request: Request) => {
      const url = new URL(request.url());
      if (!url.pathname.startsWith("/api/v1/wall/")) return;
      const name = url.pathname.split("/").at(-1);
      requests.push(name === "feed" ? (url.searchParams.has("tag_ids") ? "tag_feed" : "source_feed") : name!);
    });
    let releaseOverview!: () => void;
    const held = new Promise<void>((resolve) => { releaseOverview = resolve; });
    await page.route("**/api/v1/wall/overview", async (route) => {
      const upstream = await route.fetch();
      await held;
      await route.fulfill({ response: upstream });
    }, { times: 1 });
    try {
      await page.clock.fastForward(15_500);
      const expected = ["clusters", "columns", "overview", "source-health", "source_feed", "stream", "tag_feed", "trending-tags"];
      await expect.poll(() => [...new Set(requests)].sort()).toEqual(expected);
      await expect(status).toHaveText(/刷新中… · 上次同步/);
      await expect(metrics(page).locator(".wall-metric-value")).toHaveText(["6", "3", "8", "2"]);
      await expect(traffic.getByRole("button", { name: "查看文章 " + ARTICLE })).toBeVisible();
    } finally {
      releaseOverview();
    }
    await expect(status).toHaveText(/每 15 秒静默刷新/);

    const visibility = (state: "visible" | "hidden") => page.evaluate((value) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, value });
      document.dispatchEvent(new Event("visibilitychange", { bubbles: true }));
    }, state);
    await visibility("hidden");
    const before = requests.length;
    await page.clock.fastForward(31_000);
    expect(requests).toHaveLength(before);
    await visibility("visible");
    await expect.poll(() => requests.length).toBeGreaterThan(before);
    await expect(status).toHaveText(/每 15 秒静默刷新/);
    await screenshot(page, info, "presentation-light-custom");
    const toggle = bar.getByRole("button", { name: "切换主题" });
    await expect(leavePresentation(page)).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(toggle).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(toggle).toBeEnabled();
    await screenshot(page, info, "presentation-dark-custom");
    await page.keyboard.press("Escape");
    await expect(enterPresentation(page)).toBeFocused();

    await page.route("**/api/v1/wall/feed?*", async (route) => {
      if (!new URL(route.request().url()).searchParams.has("tag_ids")) return route.continue();
      return route.fulfill({ status: 502, json: { error: { message: "标签聚焦暂不可用。" } } });
    });
    await page.reload();
    await expect(traffic.getByText("标签聚焦暂不可用。")).toBeVisible();
    await expect(ecology.getByRole("button", { name: /查看文章 街区开放雨水花园/ })).toBeVisible();
    await page.unroute("**/api/v1/wall/feed?*");
    await traffic.getByRole("button", { name: "重试交通关注" }).press("Enter");
    await expect(traffic.getByRole("button", { name: "查看文章 " + ARTICLE })).toBeVisible();
  } finally {
    await page.request.delete(wallLayoutEndpoint, { headers: { Origin: origin } });
  }
});
