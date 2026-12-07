import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir, readFile, writeFile } from "node:fs/promises";

const LOGIN = "fixture-reports";
const PASSWORD = "fixture-reports-password";
const FIRST = "北岸潮位观测公开";
const SECOND = "城西交通增设夜班";
const THIRD = "海湾样本追踪";
const TITLE = "港湾证据日报";
const VIEWPORTS = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const MODES = ["light", "dark"] as const;

test.use({ actionTimeout: 10_000, navigationTimeout: 20_000 });

test.beforeEach(() => {
  test.skip(process.env.CORANTO_REPORT_FIXTURES !== "1", "需独立验收实例与报告模拟模型");
});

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
  const citation = page.getByRole("button", { name: "查看引用 [1]", exact: true });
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
  await page.getByRole("button", { name: "应用筛选", exact: true }).click();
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

test("大样本显示 Map-Reduce 进度，取消保留选材并显示归档状态", async ({ page, baseURL }, info) => {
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
  await expect(basketButton(page)).toHaveAccessibleName("报告选材篮 21 篇");
  await tab(page, "历史报告归档").click();
  await expect(page.getByRole("row", { name: /取消演练报告/ }).first().getByText("已取消", { exact: true })).toBeVisible();
});
