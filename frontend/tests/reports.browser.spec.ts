import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const LOGIN = "fixture-reports";
const PASSWORD = "fixture-reports-password";
const FIRST = "北岸潮位观测公开";
const SECOND = "城西交通增设夜班";
const THIRD = "海湾样本追踪";
const TITLE = "港湾证据日报";
const VIEWPORTS = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const MODES = ["light", "dark"] as const;
const modelControls = process.env.CORANTO_REPORT_MODEL_URL;

test.use({ actionTimeout: 10_000, navigationTimeout: 20_000 });

async function login(page: Page, destination: string, account = LOGIN) {
  await page.goto(destination);
  await page.getByLabel("邮箱或用户名").fill(account);
  await page.getByLabel(/^密码/).fill(PASSWORD);
  await page.getByRole("button", { name: "登录", exact: true }).click();
}

const basketButton = (page: Page) => page.getByRole("button", { name: /^报告选材篮/ });
const tray = (page: Page) => page.getByRole("dialog", { name: "报告选材篮" });
const results = (page: Page) => page.getByRole("list", { name: "报告筛选结果" });
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

async function screenshot(page: Page, info: TestInfo, file: string) {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  await page.screenshot({ path: info.outputPath("screenshots", file + ".png"), animations: "disabled" });
}

async function labelOptions(page: Page, label: string, options: string[]) {
  const selector = page.getByLabel(label, { exact: true });
  await selector.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: label, exact: true });
  for (const option of options) {
    await dialog.getByRole("checkbox", { name: option, exact: true }).focus();
    await page.keyboard.press("Space");
  }
  await page.keyboard.press("Escape");
  await expect(selector).toBeFocused();
}

async function choose(page: Page, label: string, option: string) {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
}

async function axe(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map((v) => ({ rule: v.id, nodes: v.nodes.map((n) => n.target) }))).toEqual([]);
}

async function layout(page: Page, scroll: boolean) {
  const geometry = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const chrome = document.querySelector(innerWidth < 1200 ? ".mobile-header" : ".sidebar-brand")!;
    const before = chrome.getBoundingClientRect().top;
    main.scrollTop = main.scrollHeight;
    const result = {
      viewport: innerWidth, document: document.documentElement.scrollWidth,
      width: main.clientWidth, contentWidth: main.scrollWidth, scroll: main.scrollTop,
      chromeShift: chrome.getBoundingClientRect().top - before, bodyScroll: document.scrollingElement?.scrollTop,
      font: getComputedStyle(document.body).fontSize, line: getComputedStyle(document.body).lineHeight,
      headings: main.querySelectorAll("h1").length,
    };
    main.scrollTop = 0;
    return result;
  });
  expect(geometry.document).toBe(geometry.viewport);
  expect(geometry.contentWidth).toBeLessThanOrEqual(geometry.width + 1);
  if (scroll) expect(geometry.scroll).toBeGreaterThan(0);
  expect(geometry.chromeShift).toBe(0);
  expect(geometry.bodyScroll).toBe(0);
  expect(geometry.font).toBe(geometry.viewport < 768 ? "16px" : "14px");
  expect(geometry.line).toBe(geometry.viewport < 768 ? "24px" : "22px");
  expect(geometry.headings).toBe(1);
}

async function setTheme(page: Page, mode: typeof MODES[number]) {
  await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, mode);
}

async function zoomChecks(page: Page, base: string, reportPath: string, info: TestInfo) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "邸报报告缩放验收", version: "1.0", manifest_version: 3, permissions: ["tabs"],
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
    await zoomed.goto(base + reportPath);
    await expect(zoomed.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
    const worker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker");
    const initial = await zoomed.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ base, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const target = (await chrome.tabs.query({})).find((candidate) => candidate.url?.startsWith(base));
        if (target?.id === undefined) throw new Error("缺少报告缩放页面");
        await chrome.tabs.setZoom(target.id, factor);
      }, { base, factor });
      await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await zoomed.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      await layout(zoomed, false);
      for (const mode of MODES) {
        await setTheme(zoomed, mode);
        const citation = zoomed.getByRole("button", { name: "查看引用 [1]", exact: true });
        await citation.focus();
        await zoomed.keyboard.press("Enter");
        const dialog = zoomed.getByRole("dialog", { name: "引用 [1]", exact: true });
        await expect(dialog.getByRole("link", { name: "跳转站内原文" })).toBeVisible();
        await zoomed.keyboard.press("Escape");
        await expect(citation).toBeFocused();
        await zoomed.locator("main").evaluate((node) => { node.scrollTop = 0; });
        const cdp = await browser.newCDPSession(zoomed);
        const { data } = await cdp.send("Page.captureScreenshot", { format: "png", fromSurface: true });
        await writeFile(info.outputPath("screenshots", "detail-" + mode + "-" + factor + "x.png"), Buffer.from(data, "base64"));
        await cdp.detach();
      }
      if (factor === 2) {
        await zoomed.goto(base + "/reports?tab=templates");
        await zoomed.getByRole("button", { name: "复制为个人模板", exact: true }).first().click();
        const editor = zoomed.getByRole("dialog", { name: "复制为个人模板" });
        const lastField = editor.getByLabel("默认输出语言");
        await lastField.focus();
        await expect(lastField).toBeInViewport();
        await expect(editor.getByRole("button", { name: "取消", exact: true })).toBeVisible();
        await expect(editor.getByRole("button", { name: "保存模板", exact: true })).toBeVisible();
        await zoomed.keyboard.press("Escape");
        await expect(editor).toBeHidden();
        await zoomed.goto(base + reportPath);
        await expect(zoomed.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
      }
    }
  } finally {
    await browser.close();
  }
}

test.describe("完整报告后端验收", () => {
  test.beforeEach(() => {
    test.skip(process.env.CORANTO_REPORT_FIXTURES !== "1", "需独立验收实例与报告模拟模型");
  });

test("阅读器和大屏跨筛选选材，浏览器流式生成、键盘引用核验与下载", async ({ page, baseURL }, info) => {
  await login(page, "/reader");
  await expect(page.getByRole("heading", { name: "阅读器", exact: true })).toBeVisible();
  const reset = await page.request.delete("/api/v1/basket", { headers: { Origin: baseURL! } });
  expect(reset.ok()).toBeTruthy();
  await page.reload();
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 0 篇");
  expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe("INPUT");
  const article = page.getByRole("button", { name: new RegExp(FIRST) }).first();
  await article.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: FIRST, exact: true })).toBeVisible();
  await page.keyboard.press("b");
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 1 篇");

  await page.getByRole("link", { name: "情报大屏", exact: true }).click();
  const wall = page.getByRole("region", { name: "卡片墙", exact: true });
  await wall.getByRole("button", { name: "加入选材篮 " + SECOND, exact: true }).click();
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 2 篇");
  const wallArticle = wall.getByRole("button", { name: "查看文章 " + SECOND, exact: true });
  await wallArticle.click();
  const preview = page.getByRole("dialog", { name: "文章详情" });
  await expect(preview.getByRole("button", { name: "移出选材篮", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(preview).toBeHidden();
  await expect(wallArticle).toBeFocused();

  await basketButton(page).focus();
  await page.keyboard.press("Enter");
  await expect(tray(page).getByRole("link", { name: FIRST, exact: true })).toBeVisible();
  await expect(tray(page).getByRole("link", { name: SECOND, exact: true })).toBeVisible();
  await axe(page);
  await page.keyboard.press("Escape");
  await expect(basketButton(page)).toBeFocused();
  await basketButton(page).click();
  await tray(page).getByRole("link", { name: "去生成报告" }).click();
  await expect(page.getByRole("heading", { name: "选材与报告", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "生成报告", exact: true })).toBeFocused();
  await page.reload();
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 2 篇");

  const advancedToggle = page.getByRole("button", { name: /^高级筛选/ });
  await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");
  const initialFirst = results(page).getByRole("listitem").first();
  await expect(initialFirst).toBeVisible();
  const initialBox = await initialFirst.boundingBox();
  expect(initialBox).not.toBeNull();
  expect(initialBox!.y).toBeLessThan(900);

  await advancedToggle.click();
  await expect(advancedToggle).toHaveAttribute("aria-expanded", "true");
  await page.getByRole("textbox", { name: "关键词" }).fill(THIRD);
  await labelOptions(page, "信息源", ["海岸观测台"]);
  await labelOptions(page, "包含标签", ["观测", "数据公开"]);
  await choose(page, "标签组合方式", "满足全部标签（AND）");
  await labelOptions(page, "排除标签", ["旧档"]);
  await choose(page, "日期范围", "最近 7 天");
  await choose(page, "阅读状态", "未读");
  await page.getByRole("textbox", { name: "关键词" }).press("Enter");
  await expect(results(page).getByRole("link", { name: THIRD, exact: true })).toBeVisible();
  await expect(results(page).getByRole("listitem")).toHaveCount(1);
  await advancedToggle.click();
  await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");
  await expect(advancedToggle).toHaveText(/高级筛选\s*\(6\)/);
  const selection = results(page).getByRole("checkbox", { name: "选择 " + THIRD });
  await selection.focus();
  await page.keyboard.press("Space");
  await page.getByRole("button", { name: "加入选材篮", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 3 篇");

  await choose(page, "提示词模板", "系统 · 每日情报早报");
  await page.getByLabel("报告标题（选填）").fill(TITLE);
  await page.getByLabel("临时追加要求").fill("流式核验。请关注港湾调度。");
  const stream = page.waitForResponse((response) => /\/api\/v1\/reports\/[^/]+\/stream$/.test(response.url()));
  await page.getByRole("button", { name: "生成报告", exact: true }).focus();
  await page.keyboard.press("Enter");
  const headers = (await stream).headers();
  expect(headers["content-type"]).toContain("text/event-stream");
  expect(headers["x-accel-buffering"]).toBe("no");
  const output = page.getByRole("region", { name: "报告生成预览" });
  await expect(output.getByText("观测记录已公开", { exact: true })).toBeVisible();
  await expect(output.getByText("报告已归档。")).toBeVisible();
  await expect(output.getByRole("button", { name: "查看引用 [1]", exact: true })).toBeVisible();
  await expect(output.getByText("[9999]", { exact: false })).toHaveCount(0);

  await output.getByRole("link", { name: "查看报告详情" }).click();
  await expect(page.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
  const reportPath = new URL(page.url()).pathname;
  const detailsToggle = page.getByRole("button", { name: "生成详情", exact: true });
  await expect(detailsToggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#report-generation-details")).toBeHidden();
  const readingBox = await page.locator(".report-reading").boundingBox();
  const referencesBox = await page.locator(".report-references-card").boundingBox();
  expect(readingBox).not.toBeNull();
  expect(referencesBox).not.toBeNull();
  expect(readingBox!.y).toBeLessThan(referencesBox!.y);
  await detailsToggle.click();
  await expect(detailsToggle).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#report-generation-details")).toBeVisible();
  await detailsToggle.click();
  await expect(detailsToggle).toHaveAttribute("aria-expanded", "false");

  const citation = page.getByRole("button", { name: "查看引用 [1]", exact: true });
  const citationMetrics = await citation.evaluate((el) => ({
    width: el.getBoundingClientRect().width,
    fontSize: getComputedStyle(el).fontSize,
    verticalAlign: getComputedStyle(el).verticalAlign,
  }));
  expect(citationMetrics.fontSize).toBe("11px");
  expect(citationMetrics.verticalAlign).toBe("super");
  expect(citationMetrics.width).toBeLessThan(32);
  await citation.focus();
  await page.keyboard.press("Enter");
  const popover = page.getByRole("dialog", { name: "引用 [1]", exact: true });
  await expect(popover.getByText(FIRST, { exact: true })).toBeVisible();
  await screenshot(page, info, "citation-light-1440");
  await page.keyboard.press("Escape");
  await expect(citation).toBeFocused();
  await page.keyboard.press("Enter");
  await popover.getByRole("link", { name: "跳转站内原文" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/reader\?article=/);
  await expect(page.getByRole("heading", { name: FIRST, exact: true })).toBeVisible();

  await page.getByRole("link", { name: "选材与报告", exact: true }).click();
  await tab(page, "筛选与生成").focus();
  await page.keyboard.press("End");
  await expect(tab(page, "推送通道")).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(tab(page, "定时简报")).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(tab(page, "历史报告归档")).toBeFocused();
  await page.keyboard.press("Enter");
  const row = page.getByRole("row", { name: new RegExp(TITLE) }).first();
  await expect(row.getByText("已完成", { exact: true })).toBeVisible();
  const download = page.waitForEvent("download");
  await row.getByRole("link", { name: "导出", exact: true }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.md$/);
  const path = await file.path();
  expect(await readFile(path!, "utf8")).toContain("## 参考文献\n\n1. [" + FIRST + "]");
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 3 篇");

  // 比较同一批素材与同一份报告的浅深主题。
  await screenshot(page, info, "history-light-1440");
  await choose(page, "界面主题", "深色");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await screenshot(page, info, "history-dark-1440");
  await choose(page, "界面主题", "浅色");
  await tab(page, "筛选与生成").click();
  await expect(results(page).getByRole("link", { name: FIRST, exact: true })).toBeVisible();
  for (const [width, height] of VIEWPORTS) {
    await page.setViewportSize({ width, height });
    await page.goto("/reports");
    await expect(results(page)).toBeVisible();
    await layout(page, true);
    for (const mode of MODES) {
      await setTheme(page, mode);
      await screenshot(page, info, "workbench-" + mode + "-" + width);
      const button = page.getByRole("button", { name: "生成报告", exact: true });
      const rect = await button.boundingBox();
      expect(rect?.height).toBeGreaterThanOrEqual(width < 768 ? 44 : 36);
      if (width === 1440 || width === 320) await axe(page);
    }
    await page.goto(reportPath);
    await expect(page.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
    await layout(page, false);
    for (const mode of MODES) {
      await setTheme(page, mode);
      await screenshot(page, info, "detail-" + mode + "-" + width);
      if (width === 1440 || width === 320) await axe(page);
    }
    if (width === 320) {
      await page.goto("/reports?tab=history");
      const archive = page.getByRole("region", { name: "历史报告列表" });
      await expect(archive).toBeVisible();
      await layout(page, false);
      expect(await archive.evaluate((region) => region.scrollWidth > region.clientWidth)).toBe(true);
      for (const mode of MODES) {
        await setTheme(page, mode);
        await archive.evaluate((region) => { region.scrollLeft = region.scrollWidth; });
        await screenshot(page, info, "history-" + mode + "-320");
      }
    }
  }
  await zoomChecks(page, baseURL!, reportPath, info);
});

test("个人模板复制、编辑、删除，空态、加载和筛选失败重试", async ({ page }, info) => {
  await login(page, "/reports", "fixture-reports-empty");
  await expect(page.getByRole("button", { name: "生成报告", exact: true })).toBeDisabled();
  await expect(page.getByText("选材篮为空，请先加入要生成报告的文章。")).toBeVisible();
  await screenshot(page, info, "workbench-light-empty");
  await setTheme(page, "dark");
  await screenshot(page, info, "workbench-dark-empty");
  await page.getByRole("textbox", { name: "关键词" }).fill("虚构未命中文章");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await expect(page.getByRole("heading", { name: "没有匹配的文章" })).toBeVisible();

  let release!: () => void;
  const delay = new Promise<void>((resolve) => { release = resolve; });
  const unfiltered = (url: URL) => url.pathname === "/api/v1/articles" && !url.searchParams.has("q");
  await page.route(unfiltered, async (route) => {
    await delay;
    await route.fulfill({ status: 503, json: { error: { code: "TEST", message: "模拟筛选服务暂不可用。" } } });
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  try {
    await expect(page.getByText("正在筛选文章…")).toBeVisible();
  } finally {
    release();
  }
  await expect(page.getByRole("heading", { name: "无法加载筛选结果" })).toBeVisible();
  await expect(page.getByRole("button", { name: "生成报告", exact: true })).toBeDisabled();
  await page.unroute(unfiltered);
  await page.getByRole("button", { name: "重试", exact: true }).click();
  await expect(page.getByRole("heading", { name: "暂无文章" })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await tab(page, "提示词模板").click();
  await page.getByRole("button", { name: "复制为个人模板", exact: true }).first().click();
  const form = page.getByRole("dialog", { name: "复制为个人模板" });
  await form.getByLabel("模板名称").fill("观察记录验收模板");
  await form.getByLabel("默认输出语言").fill("en");
  await axe(page);
  await setTheme(page, "light");
  await screenshot(page, info, "template-editor-light-390");
  await setTheme(page, "dark");
  await screenshot(page, info, "template-editor-dark-390");
  await form.getByRole("button", { name: "保存模板", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "观察记录验收模板", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "编辑模板", exact: true }).click();
  const editor = page.getByRole("dialog", { name: "编辑提示词模板" });
  await editor.getByLabel("用途说明").fill("用独立证据核对事实");
  await editor.getByRole("button", { name: "取消", exact: true }).click();
  await expect(editor.getByRole("button", { name: "继续编辑", exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(editor.getByLabel("用途说明")).toHaveValue("用独立证据核对事实");
  await editor.getByRole("button", { name: "保存模板", exact: true }).click();
  await expect(page.getByText("用独立证据核对事实")).toBeVisible();
  await page.getByRole("button", { name: "删除模板", exact: true }).click();
  const removal = page.getByRole("dialog", { name: "删除模板", exact: true });
  await expect(removal.getByRole("button", { name: "取消", exact: true })).toBeFocused();
  await removal.getByRole("button", { name: "删除模板", exact: true }).click();
  await expect(page.getByText("用独立证据核对事实")).toHaveCount(0);

  await page.goto("/reports/00000000-0000-4000-8000-000000000001");
  await expect(page.getByRole("heading", { name: "无法打开报告" })).toBeVisible();
  await expect(page.getByRole("link", { name: "返回历史报告" })).toBeVisible();
});

test("大样本显示 Map-Reduce 进度，取消保留选材并显示归档状态", async ({ page, request, baseURL }, info) => {
  const model = modelControls ? controlModel(request) : undefined;
  const before = await model?.stats();
  await login(page, "/reports");
  await expect(page.getByRole("heading", { name: "选材与报告", exact: true })).toBeVisible();
  const response = await page.request.get("/api/v1/articles?page_size=50");
  expect(response.ok()).toBeTruthy();
  const { items }: { items: { id: string }[] } = await response.json();
  const setup = await page.request.post("/api/v1/basket/items/batch", {
    data: { article_ids: items.map(({ id }) => id) }, headers: { Origin: baseURL! },
  });
  expect(setup.ok()).toBeTruthy();
  await page.reload();
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 21 篇");
  await page.getByLabel("报告标题（选填）").fill("取消演练报告");
  await page.getByLabel("临时追加要求").fill("取消演练。请综合全部材料。");
  await page.getByRole("button", { name: "生成报告", exact: true }).click();
  const preview = page.getByRole("region", { name: "报告生成预览" });
  await expect(preview.getByText("分层综合", { exact: true })).toBeVisible();
  await expect(preview.getByText("正在综合全部批次并生成报告。")).toBeVisible();
  await screenshot(page, info, "map-reduce-progress-light");
  await page.getByRole("button", { name: "取消生成", exact: true }).click();
  await expect(preview.getByText("报告生成已取消。")).toBeVisible();
  if (model && before) await expect.poll(async () => (await model.stats()).cancelled).toBe(before.cancelled + 1);
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 21 篇");
  await tab(page, "历史报告归档").click();
  await expect(page.getByRole("row", { name: /取消演练报告/ }).first().getByText("已取消", { exact: true })).toBeVisible();
});

const livePreview = (page: Page) => page.getByRole("region", { name: "报告生成预览" });
const firstFragment = (page: Page) => livePreview(page).getByText("观测记录已公开", { exact: true });

function controlModel(request: APIRequestContext) {
  const url = new URL("/fixture/reports", modelControls!).href;
  return {
    async set(hold: boolean, failNext = false) {
      const response = await request.post(url, { params: { hold, fail_next: failNext } });
      expect(response.ok()).toBeTruthy();
    },
    async stats(): Promise<{ reasoning: number; cancelled: number }> {
      const response = await request.get(url);
      expect(response.ok()).toBeTruthy();
      return response.json();
    },
  };
}

async function beginDirectReport(page: Page, baseURL: string, title: string) {
  await expect(page.getByRole("heading", { name: "选材与报告", exact: true })).toBeVisible();
  const headers = { Origin: baseURL };
  const articles = await page.request.get("/api/v1/articles?page_size=20");
  expect(articles.ok()).toBeTruthy();
  const { items } = await articles.json();
  expect((await page.request.delete("/api/v1/basket", { headers })).ok()).toBeTruthy();
  expect((await page.request.post("/api/v1/basket/items", { data: { article_id: items[0].id }, headers })).ok()).toBeTruthy();
  await page.reload();
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 1 篇");
  await page.getByLabel("报告标题（选填）").fill(title);
  const response = page.waitForResponse((result) =>
    new URL(result.url()).pathname === "/api/v1/reports" && result.request().method() === "POST");
  await page.getByRole("button", { name: "生成报告", exact: true }).click();
  const created = await response;
  expect(created.status()).toBe(201);
  const { id, synthesis_strategy } = await created.json();
  expect(synthesis_strategy).toBe("direct");
  await expect(firstFragment(page)).toBeVisible();
  return "/reports/" + id;
}

async function expectArchived(page: Page, reportPath: string, attempt: number) {
  await expect.poll(async () => (await (await page.request.get("/api/v1" + reportPath)).json()).status).toBe("completed");
  const report = await (await page.request.get("/api/v1" + reportPath)).json();
  expect(report.generation_attempt).toBe(attempt);
  expect(report.content_markdown).toContain("[1]，样本来源可核验。");
  expect(report.content_markdown.match(/观测记录已公开/g)).toHaveLength(1);
  expect(report.content_markdown).not.toContain("[9999]");
  await expect(page.getByRole("button", { name: "查看引用 [1]", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "核心进展", exact: true })).toHaveCount(1);
}

for (const action of ["打开详情", "刷新工作台", "离线后上线"] as const) {
  test(`首段后${action}，原报告继续成稿且模型只调用一次`, async ({ page, request, baseURL }) => {
    test.skip(!modelControls, "需配置报告模型夹具的控制地址 CORANTO_REPORT_MODEL_URL");
    const model = controlModel(request);
    const before = await model.stats();
    await login(page, "/reports");
    await model.set(true);
    try {
      const title = "断线续看 · " + action;
      const reportPath = await beginDirectReport(page, baseURL!, title);
      if (action === "打开详情") {
        await tab(page, "历史报告归档").click();
        await page.getByRole("link", { name: "查看 " + title, exact: true }).first().click();
        await expect(page).toHaveURL(baseURL! + reportPath);
      } else if (action === "刷新工作台") {
        await page.reload();
      } else {
        await page.context().setOffline(true);
        await expect(livePreview(page).getByRole("button", { name: "重新连接报告" })).toBeVisible();
        await expect(livePreview(page).getByRole("button", { name: "重试生成" })).toHaveCount(0);
        await page.context().setOffline(false);
        await expect(livePreview(page).getByRole("button", { name: "重新连接报告" })).toHaveCount(0);
      }
      await expect(firstFragment(page)).toBeVisible();
      await expect(livePreview(page).getByRole("heading", { name: "核心进展" })).toHaveCount(1);
      if (action !== "打开详情") {
        await expect(livePreview(page).getByRole("link", { name: "查看报告详情" })).toHaveAttribute("href", reportPath);
      }
      await model.set(false);
      await expectArchived(page, reportPath, 1);
      expect(await model.stats()).toEqual({ reasoning: before.reasoning + 1, cancelled: before.cancelled });
    } finally {
      await page.context().setOffline(false);
      await model.set(false);
    }
  });
}

for (const ending of ["失败", "取消"] as const) {
  for (const entry of ["预览", "详情", "历史"] as const) {
    test(`${ending}后从${entry}重试生成，仍使用原报告`, async ({ page, request, baseURL }) => {
      test.skip(!modelControls, "需配置报告模型夹具的控制地址 CORANTO_REPORT_MODEL_URL");
      const model = controlModel(request);
      const before = await model.stats();
      await login(page, "/reports");
      await model.set(true, ending === "失败");
      try {
        const title = `重试 · ${ending} / ${entry}`;
        const reportPath = await beginDirectReport(page, baseURL!, title);
        if (ending === "失败") await model.set(false);
        else await page.getByRole("button", { name: "取消生成", exact: true }).click();
        await expect(livePreview(page).getByRole("button", { name: "重试生成" })).toBeVisible();
        await model.set(true);

        let retryEntry = livePreview(page);
        if (entry === "详情") {
          await retryEntry.getByRole("link", { name: "查看报告详情" }).click();
          await expect(page.getByRole("heading", { name: title, exact: true, level: 1 })).toBeVisible();
          retryEntry = page.locator(".report-detail");
        } else if (entry === "历史") {
          await tab(page, "历史报告归档").click();
          retryEntry = page.getByRole("row").filter({ has: page.getByRole("link", { name: title, exact: true }) }).first();
          await expect(retryEntry.getByText(ending === "失败" ? "生成失败" : "已取消", { exact: true })).toBeVisible();
        }
        const retry = retryEntry.getByRole("button", { name: "重试生成" });
        const accepted = page.waitForResponse((response) =>
          new URL(response.url()).pathname === "/api/v1" + reportPath + "/retry" && response.status() === 202);
        if (entry === "预览") await retry.dblclick();
        else await retry.click();
        expect((await (await accepted).json()).generation_attempt).toBe(2);
        if (entry !== "预览") await expect(page).toHaveURL(baseURL! + reportPath);
        await expect(firstFragment(page)).toBeVisible();
        await expect.poll(async () => (await model.stats()).reasoning).toBe(before.reasoning + 2);
        if (ending === "取消") {
          await expect.poll(async () => (await model.stats()).cancelled).toBe(before.cancelled + 1);
        }
        await model.set(false);
        await expectArchived(page, reportPath, 2);
        expect(await model.stats()).toEqual({ reasoning: before.reasoning + 2, cancelled: before.cancelled + (ending === "取消" ? 1 : 0) });
      } finally {
        await model.set(false);
      }
    });
  }
}
});

test.describe("选材与报告 Editorial Gazette 工作流与多视口无障碍验收", () => {
  const REPORT_COMPLETED_ID = "019abc90-0000-7000-8000-000000000001";
  const REPORT_FAILED_ID = "019abc90-0000-7000-8000-000000000002";
  const REPORT_SHORT_ID = "019abc90-0000-7000-8000-000000000003";
  const REPORT_STREAMING_ID = "019abc90-0000-7000-8000-000000000004";
  const ART_1 = "019abc80-0000-7000-8000-000000000001";
  const ART_2 = "019abc80-0000-7000-8000-000000000002";
  const ART_3 = "019abc80-0000-7000-8000-000000000003";
  const TAG_OBS = "019abc70-0000-7000-8000-000000000001";
  const TAG_DATA = "019abc70-0000-7000-8000-000000000002";

  async function mockReportsEditorial(page: Page) {
    const articles = [
      {
        id: ART_1,
        source_id: SOURCE_ID,
        source_title: FIXTURE_SOURCE.title,
        title: "North Harbor Tide Telemetry Released",
        title_translated: FIRST,
        one_liner: "观测台公开了近 24 小时潮位与航道调度原始记录，可供港湾评估交叉核验。",
        importance_score: 5,
        published_at: TIME,
        fetched_at: TIME,
        tags: [{ id: TAG_OBS, name: "观测", origin: "ai" }, { id: TAG_DATA, name: "数据公开", origin: "manual" }],
        state: { is_read: false, is_starred: true, read_at: null, starred_at: TIME, note: null },
      },
      {
        id: ART_2,
        source_id: SOURCE_ID,
        source_title: FIXTURE_SOURCE.title,
        title: SECOND,
        title_translated: null,
        one_liner: "城西干线夜间班次加密至每 15 分钟一班，覆盖港口港区夜班通勤。",
        importance_score: 4,
        published_at: TIME,
        fetched_at: TIME,
        tags: [{ id: TAG_OBS, name: "观测", origin: "manual" }],
        state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      },
      {
        id: ART_3,
        source_id: SOURCE_ID,
        source_title: FIXTURE_SOURCE.title,
        title: THIRD,
        title_translated: null,
        one_liner: "常规周度抽检样本已完成复核，关键指标与上月持平。",
        importance_score: 2,
        published_at: TIME,
        fetched_at: TIME,
        tags: [{ id: TAG_DATA, name: "数据公开", origin: "ai" }],
        state: { is_read: true, is_starred: false, read_at: TIME, starred_at: null, note: null },
      },
    ];

    let basketIds = [ART_1, ART_2];
    const basketPayload = () => ({
      limit: 100,
      items: basketIds
        .map((id) => articles.find((item) => item.id === id))
        .filter((item): item is (typeof articles)[number] => Boolean(item))
        .map((article, index) => ({ id: "basket-" + index + "-" + article.id, article, added_at: TIME })),
    });

    const completedReport = {
      id: REPORT_COMPLETED_ID,
      title: TITLE,
      template_id: "tpl-daily",
      template_name: "每日情报早报",
      template_snapshot: {
        name: "每日情报早报",
        description: "聚焦关键趋势与可核验引用。",
        system_prompt: "system",
        user_prompt_template: "user",
        output_structure_hint: "## 核心进展\n### 分项核验",
        default_language: "zh-CN",
        model_tier: "reasoning",
      },
      status: "completed",
      generation_attempt: 1,
      synthesis_strategy: "direct",
      article_count: 3,
      created_at: TIME,
      completed_at: TIME,
      trigger_mode: "scheduled",
      extra_instructions: "聚焦港湾潮位与夜班交通联动影响。",
      filter_snapshot: {},
      content_markdown: [
        "## 核心进展",
        "",
        "北岸观测台今日公开的潮位遥测数据证实低潮窗口较预测提前 18 分钟[1]，同期城西交通夜班加密计划已在港区外围生效[2]。",
        "",
        "### 联动风险核验",
        "",
        "综合历史样本回溯可见，高重要度监测指标未出现连续偏移[3]，后续可按既有调度表持续跟踪。",
      ].join("\n"),
      citations: {
        "1": {
          article_id: ART_1,
          title: "North Harbor Tide Telemetry Released",
          title_translated: FIRST,
          source_name: FIXTURE_SOURCE.title,
          original_url: "https://observatory.example.test/tide",
          published_at: TIME,
          one_liner: "观测台公开了近 24 小时潮位与航道调度原始记录。",
          key_points: ["低潮窗口提前 18 分钟"],
        },
        "2": {
          article_id: ART_2,
          title: SECOND,
          title_translated: null,
          source_name: FIXTURE_SOURCE.title,
          original_url: "https://observatory.example.test/transit",
          published_at: TIME,
          one_liner: "城西干线夜间班次加密覆盖港区夜班通勤。",
          key_points: [],
        },
        "3": {
          article_id: null,
          title: "历史海湾快照样本归档",
          title_translated: null,
          source_name: FIXTURE_SOURCE.title,
          original_url: "https://observatory.example.test/snapshot",
          published_at: TIME,
          one_liner: "原始条目已清理，当前保留生成时的选材快照。",
          key_points: ["连续三周基线稳定", "未触发次级告警"],
        },
      },
      model_used: "gpt-5-editorial",
      prompt_tokens: 4820,
      completion_tokens: 1290,
      invalid_citations_stripped: 1,
      error_code: null,
      error_message: null,
    };

    const failedReport = {
      ...completedReport,
      id: REPORT_FAILED_ID,
      title: "失败诊断演练报告",
      status: "failed",
      content_markdown: "",
      invalid_citations_stripped: 0,
      error_code: "LLM_TIMEOUT",
      error_message: "上游综合模型响应超时，可核对生成详情后重试。",
    };

    const shortReport = {
      ...completedReport,
      id: REPORT_SHORT_ID,
      title: "简短报告测试",
      article_count: 1,
      content_markdown: "## 简讯\n\n短句测试[1]。",
      citations: { "1": completedReport.citations["1"] },
      invalid_citations_stripped: 0,
    };

    const streamingReport = {
      ...completedReport,
      id: REPORT_STREAMING_ID,
      title: "流式生成中报告",
      status: "streaming",
      synthesis_strategy: "map_reduce",
      article_count: 1,
      content_markdown: "",
      citations: { "1": completedReport.citations["1"] },
      invalid_citations_stripped: 0,
    };

    await page.route("**/api/v1/**", async (route) => {
      const url = new URL(route.request().url());
      const path = url.pathname.replace(/^\/api\/v1/, "");
      const method = route.request().method();

      if (path === "/auth/me") return route.fulfill({ json: FIXTURE_USER });
      if (path === "/auth/setup-status") return route.fulfill({ json: { initialized: true } });
      if (path === "/version") return route.fulfill({ json: { version: "0.7.0", commit: "editorial" } });
      if (path === "/processing-queue/summary") {
        return route.fulfill({
          json: {
            active_count: 0, pending_count: 0, processing_count: 0, waiting_slot_count: 0,
            waiting_cooldown_count: 0, failed_count: 0, oldest_waiting_seconds: null,
            by_task_type: { enrich: { active: 0, failed: 0 }, translate: { active: 0, failed: 0 }, embed: { active: 0, failed: 0 } },
          },
        });
      }
      if (path === "/tags") {
        return route.fulfill({
          json: [
            { id: TAG_OBS, parent_id: null, name: "观测", slug: "obs", color_token: null, sort_order: 1, article_count: 2 },
            { id: TAG_DATA, parent_id: null, name: "数据公开", slug: "data", color_token: null, sort_order: 2, article_count: 2 },
          ],
        });
      }
      if (path === "/sources") {
        return route.fulfill({ json: { items: [FIXTURE_SOURCE], total: 1, page: 1, page_size: 100, has_next: false } });
      }
      if (path === "/basket" && method === "GET") return route.fulfill({ json: basketPayload() });
      if (path.startsWith("/basket/items/") && method === "DELETE") {
        const removeId = path.slice("/basket/items/".length);
        basketIds = basketIds.filter((id) => id !== removeId);
        return route.fulfill({ json: basketPayload() });
      }
      if (path === "/basket/items/batch" && method === "POST") {
        const body = route.request().postDataJSON() as { article_ids?: string[] };
        for (const id of body.article_ids ?? []) {
          if (!basketIds.includes(id)) basketIds.push(id);
        }
        return route.fulfill({ json: basketPayload() });
      }
      if (path === "/articles") {
        const q = url.searchParams.get("q")?.trim();
        const isRead = url.searchParams.get("is_read");
        const minImportance = url.searchParams.get("min_importance");
        const filteredItems = articles.filter((item) => {
          if (q && ![item.title, item.title_translated ?? "", item.one_liner ?? ""].some((text) => text.includes(q))) return false;
          if (isRead === "false" && item.state.is_read) return false;
          if (isRead === "true" && !item.state.is_read) return false;
          if (minImportance && (item.importance_score ?? 0) < Number(minImportance)) return false;
          return true;
        });
        return route.fulfill({
          json: { items: filteredItems, total: filteredItems.length, page: 1, page_size: 20, has_next: false },
        });
      }
      if (path === "/report-templates") {
        return route.fulfill({
          json: [{
            id: "tpl-daily",
            is_system: true,
            slug: "daily-brief",
            visibility: "system",
            owner_user_id: null,
            owner_display_name: null,
            can_edit: false,
            forked_from_id: null,
            ...completedReport.template_snapshot,
          }],
        });
      }
      if (path === "/reports") {
        return route.fulfill({
          json: { items: [completedReport, failedReport], total: 2, page: 1, page_size: 20, has_next: false },
        });
      }
      if (path === "/reports/" + REPORT_COMPLETED_ID) return route.fulfill({ json: completedReport });
      if (path === "/reports/" + REPORT_FAILED_ID) return route.fulfill({ json: failedReport });
      if (path === "/reports/" + REPORT_SHORT_ID) return route.fulfill({ json: shortReport });
      if (path === "/reports/" + REPORT_STREAMING_ID) return route.fulfill({ json: streamingReport });
      if (path === `/reports/${REPORT_STREAMING_ID}/stream`) {
        const meta = JSON.stringify({
          report_id: REPORT_STREAMING_ID,
          generation_attempt: 1,
          status: "streaming",
          article_count: 1,
          synthesis_strategy: "map_reduce",
          citations: streamingReport.citations,
        });
        const delta = JSON.stringify({ text: "## 实时生成段\n\n短句流式输出[1]。" });
        return route.fulfill({
          status: 200,
          headers: {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
          },
          body: `event: meta\ndata: ${meta}\n\nevent: delta\ndata: ${delta}\n\n`,
        });
      }
      if (path === `/reports/${REPORT_SHORT_ID}/deliveries`) {
        return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20, has_next: false } });
      }
      if (path === `/reports/${REPORT_COMPLETED_ID}/deliveries`) {
        return route.fulfill({
          json: {
            items: [{
              id: "del-1",
              report_id: REPORT_COMPLETED_ID,
              channel_id: "ch-1",
              channel_name_snapshot: "港湾值班邮件",
              channel_type: "email_smtp",
              status: "succeeded",
              attempt: 1,
              max_attempts: 3,
              error_summary: null,
              next_retry_at: null,
              sent_at: TIME,
              created_at: TIME,
            }],
            total: 1, page: 1, page_size: 20, has_next: false,
          },
        });
      }
      if (path === "/report-schedules") return route.fulfill({ json: [] });
      if (path === "/notification-channels") return route.fulfill({ json: [] });
      return route.fulfill({ status: 404, json: { error: { code: "NOT_FOUND", message: "未模拟路径：" + path } } });
    });
  }

  test("工作台统一 Tabs、分层筛选计数、选材摘要条与报告详情出版物排版", async ({ page }, info) => {
    await mockReportsEditorial(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/reports");

    // 1. 统一 Tabs 原语 + 手动键盘导航 + ?tab= 同步
    await expect(page.locator(".tabs-list")).toBeVisible();
    await expect(page.locator(".tabs-trigger")).toHaveCount(5);
    await tab(page, "筛选与生成").focus();
    await page.keyboard.press("ArrowRight");
    await expect(tab(page, "提示词模板")).toBeFocused();
    await expect(tab(page, "筛选与生成")).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/tab=templates/);
    await tab(page, "筛选与生成").click();
    await expect(page).toHaveURL(/\/reports$/);

    // 2. 1440x900 默认收起高级筛选，左栏首屏立即可见文章列表
    const advancedToggle = page.getByRole("button", { name: /^高级筛选/ });
    await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");
    const firstRow = results(page).getByRole("listitem").first();
    await expect(firstRow).toBeVisible();
    const firstBox = await firstRow.boundingBox();
    expect(firstBox).not.toBeNull();
    expect(firstBox!.y + firstBox!.height).toBeLessThan(900);

    // 选中态保留 4 层清晰层次（非全文染蓝）+ 左侧 3px 指示条
    const selectedStyle = await firstRow.evaluate((row) => {
      const style = getComputedStyle(row);
      const before = getComputedStyle(row, "::before");
      const title = getComputedStyle(row.querySelector("a")!);
      const meta = getComputedStyle(row.querySelector(".muted")!);
      return {
        bg: style.backgroundColor,
        beforeWidth: before.width,
        titleColor: title.color,
        metaColor: meta.color,
      };
    });
    expect(selectedStyle.beforeWidth).toBe("3px");
    expect(selectedStyle.titleColor).not.toBe(selectedStyle.metaColor);

    // 3. 快捷筛选具备 group 语义，芯片即时生效 + 计数徽标 + 轻量重置
    await expect(page.getByRole("group", { name: "快捷筛选", exact: true })).toBeVisible();
    const highImp = page.getByRole("button", { name: "高重要度 ≥4", exact: true });
    const unread = page.getByRole("button", { name: "仅未读", exact: true });
    await highImp.click();
    await expect(highImp).toHaveAttribute("aria-pressed", "true");
    await expect(results(page).getByRole("listitem")).toHaveCount(2);
    await unread.click();
    await expect(unread).toHaveAttribute("aria-pressed", "true");
    await expect(advancedToggle).toHaveText(/高级筛选\s*\(2\)/);
    await expect(page.getByRole("button", { name: "重置筛选", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "重置筛选", exact: true }).click();
    await expect(advancedToggle).toHaveText("高级筛选");
    await expect(results(page).getByRole("listitem")).toHaveCount(3);

    // 4. 展开高级筛选：完整 10 项高级控件 + 自定义日期顺序校验保持展开并聚焦结束日期
    await advancedToggle.click();
    await expect(advancedToggle).toHaveAttribute("aria-expanded", "true");
    await choose(page, "日期范围", "自定义日期");
    await page.getByLabel("开始日期").fill("2026-12-12");
    await page.getByLabel("结束日期").fill("2026-12-05");
    await page.getByRole("button", { name: "应用筛选", exact: true }).click();
    await expect(advancedToggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByLabel("结束日期")).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByText("开始日期须早于或等于结束日期。")).toBeVisible();
    await expect(page.getByLabel("结束日期")).toBeFocused();
    await page.getByRole("button", { name: "重置筛选", exact: true }).click();
    await advancedToggle.click();
    await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");

    // 5. 右侧选材摘要条替代原生 <details>，展开支持查看与移出
    await expect(page.locator("#report-generator details")).toHaveCount(0);
    await expect(page.locator(".report-basket-bar")).toContainText("选材篮 · 2 篇");
    const basketToggle = page.getByRole("button", { name: "查看选材", exact: true });
    await expect(basketToggle).toHaveAttribute("aria-expanded", "false");
    await basketToggle.click();
    await expect(page.getByRole("button", { name: "收起", exact: true })).toHaveAttribute("aria-expanded", "true");
    await page.getByRole("button", { name: "移出选材篮 " + SECOND, exact: true }).click();
    await expect(page.locator(".report-basket-bar")).toContainText("选材篮 · 1 篇");
    await page.getByRole("button", { name: "收起", exact: true }).click();

    // 6. 报告详情：居中出版物版心、正文置顶、单行副标、折叠生成详情、紧凑上标引用
    await page.goto("/reports/" + REPORT_COMPLETED_ID);
    await expect(page.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
    await expect(page.locator(".report-byline")).toContainText("已完成");
    await expect(page.locator(".report-byline")).toContainText("定时简报");
    await expect(page.locator(".report-byline")).toContainText("每日情报早报");
    await expect(page.locator(".report-byline")).toContainText("3 篇素材");

    const detailsToggle = page.getByRole("button", { name: "生成详情", exact: true });
    await expect(detailsToggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("#report-generation-details")).toBeHidden();

    const detailGeometry = await page.evaluate(() => {
      const pub = document.querySelector(".report-publication")!;
      const body = document.querySelector(".report-reading .article-markdown")!;
      const readingCard = document.querySelector(".report-reading")!;
      const refsCard = document.querySelector(".report-references-card")!;
      const deliveriesHeading = Array.from(document.querySelectorAll("h2")).find((node) => node.textContent === "推送历史")!;
      const probe = document.createElement("span");
      probe.textContent = "0";
      probe.style.visibility = "hidden";
      probe.style.position = "absolute";
      body.appendChild(probe);
      const chPx = probe.getBoundingClientRect().width;
      probe.remove();
      const pubRect = pub.getBoundingClientRect();
      const bodyRect = body.getBoundingClientRect();
      return {
        pubWidth: pubRect.width,
        bodyWidth: bodyRect.width,
        bodyCh: bodyRect.width / chPx,
        readingTop: readingCard.getBoundingClientRect().top,
        refsTop: refsCard.getBoundingClientRect().top,
        deliveriesTop: deliveriesHeading.getBoundingClientRect().top,
        bodyVisibleAboveFold: readingCard.getBoundingClientRect().top < 400,
      };
    });
    expect(detailGeometry.readingTop).toBeLessThan(detailGeometry.refsTop);
    expect(detailGeometry.refsTop).toBeLessThan(detailGeometry.deliveriesTop);
    expect(detailGeometry.bodyVisibleAboveFold).toBe(true);
    expect(detailGeometry.bodyCh).toBeGreaterThanOrEqual(68);
    expect(detailGeometry.bodyCh).toBeLessThanOrEqual(72);

    // 展开与收起「生成详情」
    await detailsToggle.click();
    await expect(detailsToggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#report-generation-details")).toBeVisible();
    await expect(page.locator("#report-generation-details")).toContainText("gpt-5-editorial");
    await expect(page.locator("#report-generation-details")).toContainText("4,820 / 1,290");
    await detailsToggle.click();
    await expect(page.locator("#report-generation-details")).toBeHidden();

    // 行内引用 [1] 紧凑上标微胶囊与键盘/弹窗回焦
    const citation = page.getByRole("button", { name: "查看引用 [1]", exact: true });
    const citationMetrics = await citation.evaluate((el) => ({
      width: el.getBoundingClientRect().width,
      height: el.getBoundingClientRect().height,
      fontSize: getComputedStyle(el).fontSize,
      verticalAlign: getComputedStyle(el).verticalAlign,
    }));
    expect(citationMetrics.fontSize).toBe("11px");
    expect(citationMetrics.verticalAlign).toBe("super");
    expect(citationMetrics.width).toBeLessThan(32);
    expect(citationMetrics.height).toBeLessThan(20);
    await citation.focus();
    await page.keyboard.press("Enter");
    const popover = page.getByRole("dialog", { name: "引用 [1]", exact: true });
    await expect(popover.getByRole("link", { name: "跳转站内原文" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(popover).toBeHidden();
    await expect(citation).toBeFocused();

    // 失败报告异常提示直接在报头下展示，不藏在「生成详情」内
    await page.goto("/reports/" + REPORT_FAILED_ID);
    await expect(page.getByRole("button", { name: "生成详情", exact: true })).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByText("上游综合模型响应超时，可核对生成详情后重试。")).toBeVisible();

    // 6b. 短报告与流式预览正文宽度稳定落在 68ch–72ch，不塌缩居中漂移
    const measureReadingLayout = async () => page.evaluate(() => {
      const card = document.querySelector(".report-reading")!;
      const body = document.querySelector(".report-reading .article-markdown")!;
      const cardStyle = getComputedStyle(card);
      const cardRect = card.getBoundingClientRect();
      const bodyRect = body.getBoundingClientRect();
      const innerLeft = cardRect.left + parseFloat(cardStyle.borderLeftWidth) + parseFloat(cardStyle.paddingLeft);
      const probe = document.createElement("span");
      probe.textContent = "0";
      probe.style.visibility = "hidden";
      probe.style.position = "absolute";
      body.appendChild(probe);
      const chPx = probe.getBoundingClientRect().width;
      probe.remove();
      return {
        bodyCh: bodyRect.width / chPx,
        leftOffset: bodyRect.left - innerLeft,
      };
    });

    await page.goto("/reports/" + REPORT_SHORT_ID);
    await expect(page.getByRole("heading", { name: "简短报告测试", exact: true })).toBeVisible();
    const shortLayout = await measureReadingLayout();
    expect(shortLayout.bodyCh).toBeGreaterThanOrEqual(68);
    expect(shortLayout.bodyCh).toBeLessThanOrEqual(72);
    expect(shortLayout.leftOffset).toBeLessThan(16);
    await screenshot(page, info, "mock-short-report-light-1440");

    await page.goto("/reports/" + REPORT_STREAMING_ID);
    await expect(page.getByRole("heading", { name: "流式生成中报告", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "实时生成段", exact: true })).toBeVisible();
    const streamingLayout = await measureReadingLayout();
    expect(streamingLayout.bodyCh).toBeGreaterThanOrEqual(68);
    expect(streamingLayout.bodyCh).toBeLessThanOrEqual(72);
    expect(streamingLayout.leftOffset).toBeLessThan(16);
    await screenshot(page, info, "mock-streaming-report-light-1440");

    // 7. 五档视口 × 浅/深双主题布局、axe-core 零违规与截图留档
    for (const [width, height] of VIEWPORTS) {
      await page.setViewportSize({ width, height });
      await page.goto("/reports");
      await expect(results(page)).toBeVisible();
      await layout(page, false);
      for (const mode of MODES) {
        await setTheme(page, mode);
        await axe(page);
        if (width === 1440 || width === 390 || width === 320) {
          await screenshot(page, info, `mock-workbench-${mode}-${width}`);
        }
      }
      await page.goto("/reports/" + REPORT_COMPLETED_ID);
      await expect(page.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
      await layout(page, false);
      if (width <= 767) {
        const touchBox = await page.getByRole("button", { name: "查看引用 [1]", exact: true }).evaluate((el) => {
          const rect = el.getBoundingClientRect();
          const after = getComputedStyle(el, "::after");
          const top = parseFloat(after.top);
          const bottom = parseFloat(after.bottom);
          const left = parseFloat(after.left);
          const right = parseFloat(after.right);
          return {
            visualWidth: rect.width,
            visualHeight: rect.height,
            hitWidth: rect.width - left - right,
            hitHeight: rect.height - top - bottom,
          };
        });
        expect(touchBox.visualWidth).toBeLessThan(32);
        expect(touchBox.visualHeight).toBeLessThan(20);
        expect(touchBox.hitWidth).toBeGreaterThanOrEqual(44);
        expect(touchBox.hitHeight).toBeGreaterThanOrEqual(44);
      }
      for (const mode of MODES) {
        await setTheme(page, mode);
        await axe(page);
        if (width === 1440 || width === 390 || width === 320) {
          await screenshot(page, info, `mock-detail-${mode}-${width}`);
        }
      }
    }

    // forced-colors 高对比检查
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ forcedColors: "active" });
    await page.goto("/reports");
    await expect(results(page).getByRole("listitem").first()).toBeVisible();
    await page.emulateMedia({ forcedColors: "none" });
  });
});
