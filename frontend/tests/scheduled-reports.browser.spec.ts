import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";

const VIEWS = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const THEMES = ["light", "dark"] as const;

test.beforeEach(() => {
  test.skip(process.env.CORANTO_SCHEDULE_FIXTURES !== "1", "需独立验收实例、本地报告模型和本地 SMTP。");
});

async function choose(container: Locator, label: string, option: string, page: Page) {
  await container.getByRole("combobox", { name: label, exact: true }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
}

async function activate(page: Page, locator: Locator) {
  await locator.focus();
  await page.keyboard.press("Enter");
}

async function theme(page: Page, value: typeof THEMES[number]) {
  await page.evaluate((mode) => { document.documentElement.dataset.theme = mode; }, value);
}

async function a11y(page: Page) {
  const audit = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(audit.violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function layout(page: Page) {
  const values = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const header = document.querySelector(innerWidth >= 1200 ? ".sidebar-brand" : ".mobile-header")!;
    const before = header.getBoundingClientRect().top;
    main.scrollTop = main.scrollHeight;
    const fixed = before === header.getBoundingClientRect().top;
    main.scrollTop = 0;
    return {
      doc: document.documentElement.scrollWidth, viewport: innerWidth,
      bodyScroll: document.scrollingElement?.scrollTop, main: main.scrollWidth, inner: main.clientWidth,
      h1: main.querySelectorAll("h1").length, fixed,
    };
  });
  expect(values.doc).toBe(values.viewport);
  expect(values.main).toBeLessThanOrEqual(values.inner + 1);
  expect(values.fixed).toBeTruthy();
  expect(values.bodyScroll).toBe(0);
  expect(values.h1).toBe(1);
}

async function screenshot(page: Page, info: TestInfo, name: string) {
  await page.screenshot({ path: info.outputPath("screenshots", name + ".png"), animations: "disabled" });
}

async function zoom(page: Page, info: TestInfo, base: string, reportPath: string, plan: string, channel: string) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "定时简报缩放验收", version: "1.0", manifest_version: 3, permissions: ["tabs"],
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
    await zoomed.goto(base + "/reports?tab=schedules");
    const worker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker");
    const initial = await zoomed.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ base, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const current = (await chrome.tabs.query({})).find((entry) => entry.url?.startsWith(base));
        if (current?.id === undefined) throw new Error("缺少验收页面");
        await chrome.tabs.setZoom(current.id, factor);
      }, { base, factor });
      await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await zoomed.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      for (const mode of THEMES) {
        await zoomed.goto(base + "/reports?tab=schedules");
        await theme(zoomed, mode);
        const entry = zoomed.getByRole("button", { name: "编辑 " + plan, exact: true });
        await expect(entry).toBeVisible();
        await layout(zoomed);
        await activate(zoomed, entry);
        const drawer = zoomed.getByRole("dialog", { name: "编辑简报计划" });
        await drawer.getByRole("checkbox", { name: "启用定时运行" }).focus();
        await expect(drawer.getByRole("checkbox", { name: "启用定时运行" })).toBeInViewport();
        await expect(drawer.getByRole("button", { name: "保存计划" })).toBeInViewport();
        await screenshot(zoomed, info, `zoom-${factor}x-${mode}-schedule-editor`);
        await zoomed.keyboard.press("Escape");
        await expect(entry).toBeFocused();
        await zoomed.goto(base + "/reports?tab=channels");
        await theme(zoomed, mode);
        await expect(zoomed.getByRole("button", { name: "编辑 " + channel })).toBeVisible();
        await layout(zoomed);
        await zoomed.goto(base + reportPath);
        await theme(zoomed, mode);
        await expect(zoomed.getByRole("heading", { name: "推送历史" })).toBeVisible();
        await layout(zoomed);
      }
    }
  } finally {
    await browser.close();
  }
}

test("真实计划、通道和报告推送闭环及浅深响应式验收", async ({ page, baseURL }, info) => {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  const suffix = String(Date.now()).slice(-7);
  const channel = "本地邮件通道 " + suffix;
  const webhook = "签名通道 " + suffix;
  const plan = "北岸观测简报 " + suffix;

  await page.goto("/reports?tab=schedules");
  await page.getByLabel("邮箱或用户名").fill("fixture-reports");
  await page.getByLabel(/^密码/).fill("fixture-reports-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();

  const schedules = page.getByRole("tab", { name: "定时简报", exact: true });
  const channels = page.getByRole("tab", { name: "推送通道", exact: true });
  await expect(schedules).toHaveAttribute("aria-selected", "true");
  await schedules.focus();
  await page.keyboard.press("ArrowRight");
  await expect(channels).toBeFocused();
  await page.keyboard.press("Home");
  await expect(page.getByRole("tab", { name: "筛选与生成" })).toBeFocused();
  await page.keyboard.press("End");
  await expect(channels).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/tab=channels/);

  const newChannel = page.getByRole("button", { name: "新建通道" });
  await activate(page, newChannel);
  let drawer = page.getByRole("dialog", { name: "新建推送通道" });
  await choose(drawer, "通道类型", "通用 Webhook", page);
  await drawer.getByLabel("通道名称").fill(webhook);
  const urlField = drawer.getByLabel("Webhook URL");
  await expect(urlField).toHaveAttribute("type", "password");
  await expect(urlField).toHaveAttribute("autocomplete", "new-password");
  await urlField.fill("https://hooks.example.org/fixture-write-only");
  await drawer.getByLabel("加签密钥").fill("fixture-webhook-signing");
  await drawer.getByLabel("自定义请求头").fill('{"X-Fixture":"demo"}');
  await activate(page, drawer.getByRole("button", { name: "保存通道" }));
  await expect(page.getByRole("rowheader", { name: new RegExp(webhook) })).toBeVisible();
  const editWebhook = page.getByRole("button", { name: "编辑 " + webhook });
  await activate(page, editWebhook);
  drawer = page.getByRole("dialog", { name: "编辑推送通道" });
  await expect(drawer.getByLabel("Webhook URL")).toHaveValue("");
  await expect(drawer.getByLabel("自定义请求头")).toHaveValue("");
  await page.keyboard.press("Escape");
  await expect(editWebhook).toBeFocused();

  await activate(page, newChannel);
  drawer = page.getByRole("dialog", { name: "新建推送通道" });
  await choose(drawer, "通道类型", "SMTP 邮件", page);
  await drawer.getByLabel("通道名称").fill(channel);
  await drawer.getByLabel("SMTP 主机").fill("127.0.0.1");
  await choose(drawer, "端口", "2525", page);
  await drawer.getByLabel("发件邮箱").fill("dispatch@example.org");
  await drawer.getByLabel("收件邮箱").fill("reader@example.org");
  await activate(page, drawer.getByRole("button", { name: "保存通道" }));
  await expect(page.getByRole("rowheader", { name: new RegExp(channel) })).toBeVisible();

  await activate(page, schedules);
  await activate(page, page.getByRole("button", { name: "新建计划" }));
  drawer = page.getByRole("dialog", { name: "新建简报计划" });
  await drawer.getByLabel("计划名称").fill(plan);
  await choose(drawer, "运行频率", "周报", page);
  await expect(drawer.getByRole("checkbox", { name: "周一" })).toBeChecked();
  await expect(drawer.getByLabel("回看窗口（小时）")).toHaveValue("168");
  await choose(drawer, "运行频率", "Cron", page);
  await drawer.getByLabel("Cron 表达式").fill("*/5 * * * *");
  await activate(page, drawer.getByRole("button", { name: "保存计划" }));
  await expect(drawer.getByLabel("Cron 表达式")).toHaveAttribute("aria-invalid", "true");
  await drawer.getByLabel("Cron 表达式").fill("0 8 * * 1-5");
  await drawer.getByLabel("关键词").fill("北岸潮位观测公开");
  await drawer.getByRole("checkbox", { name: channel }).focus();
  await page.keyboard.press("Space");
  await expect(drawer.getByRole("checkbox", { name: channel })).toBeChecked();
  await activate(page, drawer.getByRole("button", { name: "保存计划" }));
  await expect(page.getByRole("rowheader", { name: new RegExp(plan) })).toBeVisible();

  const trial = page.getByRole("button", { name: "立即试跑 " + plan });
  await activate(page, trial);
  const history = page.getByRole("dialog", { name: "运行与推送历史" });
  await expect(history.getByText("推送失败", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(history.getByText(/命中 1 篇/)).toBeVisible();
  const detail = history.getByRole("link", { name: "查看归档报告" });
  const reportPath = (await detail.getAttribute("href"))!;
  await activate(page, detail);
  await expect(page.getByRole("button", { name: "查看引用 [1]" })).toBeVisible();
  await expect(page.getByText("计划试跑", { exact: true })).toBeVisible();
  const retry = page.getByRole("button", { name: "重试 " + channel });
  await expect(retry).toBeVisible();
  await retry.scrollIntoViewIfNeeded();
  for (const mode of THEMES) {
    await theme(page, mode);
    await screenshot(page, info, `delivery-failure-1440-${mode}`);
  }

  await page.goto("/reports?tab=channels");
  const editChannel = page.getByRole("button", { name: "编辑 " + channel });
  await activate(page, editChannel);
  drawer = page.getByRole("dialog", { name: "编辑推送通道" });
  await choose(drawer, "连接安全", "无加密中继", page);
  await activate(page, drawer.getByRole("button", { name: "保存通道" }));
  await expect(drawer).toBeHidden();
  await activate(page, page.getByRole("button", { name: "测试推送 " + channel }));
  await expect(page.getByText("测试消息已送达", { exact: true })).toBeVisible();
  await page.goto(reportPath);
  await activate(page, page.getByRole("button", { name: "重试 " + channel }));
  await expect(page.getByText("已送达", { exact: true })).toBeVisible({ timeout: 30_000 });
  const push = page.getByRole("button", { name: "推送此报告" });
  await activate(page, push);
  drawer = page.getByRole("dialog", { name: "推送此报告" });
  await drawer.getByRole("checkbox", { name: channel }).focus();
  await page.keyboard.press("Space");
  await activate(page, drawer.getByRole("button", { name: "安排推送" }));
  await expect(page.getByText("已送达", { exact: true })).toHaveCount(2, { timeout: 30_000 });

  const routes = [
    { path: "/reports?tab=schedules", title: "定时简报", file: "schedules", open: "编辑 " + plan, dialog: "编辑简报计划" },
    { path: "/reports?tab=channels", title: "推送通道", file: "channels", open: "编辑 " + channel, dialog: "编辑推送通道" },
    { path: reportPath, title: "推送历史", file: "deliveries", open: "推送此报告", dialog: "推送此报告" },
  ];
  for (const [width, height] of VIEWS) {
    await page.setViewportSize({ width, height });
    for (const route of routes) {
      await page.goto(route.path);
      await expect(page.getByRole("heading", { name: route.title, exact: true })).toBeVisible();
      const opener = page.getByRole("button", { name: route.open, exact: true });
      await expect(opener).toBeVisible();
      await layout(page);
      if (width <= 390 && route.file !== "deliveries") {
        await opener.scrollIntoViewIfNeeded();
        await expect(opener).toBeInViewport();
      }
      for (const mode of THEMES) {
        await theme(page, mode);
        await page.getByRole("heading", { name: route.title, exact: true }).scrollIntoViewIfNeeded();
        await screenshot(page, info, `${route.file}-${width}-${mode}`);
        if (width === 1440 || width === 390) {
          await a11y(page);
          await activate(page, opener);
          const panel = page.getByRole("dialog", { name: route.dialog });
          await expect(panel).toBeVisible();
          await page.keyboard.press("Tab");
          await expect.poll(() => panel.evaluate((node) => node.contains(document.activeElement))).toBeTruthy();
          await a11y(page);
          await screenshot(page, info, `${route.file}-${width}-${mode}-drawer`);
          await page.keyboard.press("Escape");
          await expect(panel).toBeHidden();
          await expect(opener).toBeFocused();
        }
      }
    }
  }
  await zoom(page, info, baseURL!, reportPath, plan, channel);
});
