import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

const themes = ["light", "dark"] as const;
const founder = {
  username: "editor-admin", email: "admin@example.com", display_name: "邸报管理员", password: "管".repeat(10),
};

test.use({ screenshot: "off", trace: "off", video: "off" });

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let step = 0; step < 70; step++) {
    if (await target.evaluate((element) => element === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function activate(page: Page, target: Locator) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

async function typeAt(page: Page, target: Locator, text: string) {
  await tabTo(page, target);
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(text);
}

async function saveImage(page: Page, evidence: string, name: string, mask: Locator[] = []) {
  await page.screenshot({
    path: join(evidence, `${name}.png`), animations: "disabled", mask,
    maskColor: await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--color-bg").trim()),
  });
}

async function saveZoomImage(page: Page, evidence: string, name: string) {
  const session = await page.context().newCDPSession(page);
  try {
    const { data } = await session.send("Page.captureScreenshot", { format: "png", fromSurface: true });
    const png = Buffer.from(data, "base64");
    const { width, height } = await page.evaluate(() => ({
      width: innerWidth * devicePixelRatio, height: innerHeight * devicePixelRatio,
    }));
    expect(Math.abs(png.readUInt32BE(16) - width)).toBeLessThanOrEqual(4);
    expect(Math.abs(png.readUInt32BE(20) - height)).toBeLessThanOrEqual(4);
    await writeFile(join(evidence, `${name}.png`), png);
  } finally {
    await session.detach();
  }
}

async function scan(page: Page, selector: string) {
  const result = await new AxeBuilder({ page }).include(selector)
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function checkLayout(page: Page) {
  const state = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const anchor = document.querySelector(innerWidth >= 1200 ? ".sidebar-brand" : ".mobile-header")!;
    const before = anchor.getBoundingClientRect().top;
    main.scrollTop = main.scrollHeight;
    const result = {
      fixed: before === anchor.getBoundingClientRect().top,
      pageWidth: document.documentElement.scrollWidth - innerWidth,
      mainWidth: main.scrollWidth - main.clientWidth,
      pageScroll: window.scrollY + document.body.scrollTop,
      mainScroll: main.scrollTop,
    };
    main.scrollTop = 0;
    return result;
  });
  expect(state.fixed).toBe(true);
  expect(state.pageWidth).toBeLessThanOrEqual(1);
  expect(state.mainWidth).toBeLessThanOrEqual(1);
  expect(state.pageScroll).toBe(0);
  return state.mainScroll;
}

async function checkZoom(page: Page, origin: string, evidence: string, info: TestInfo) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(join(extension, "manifest.json"), JSON.stringify({
    manifest_version: 3, name: "Coranto 缩放验收", version: "1.0",
    permissions: ["tabs"], background: { service_worker: "worker.js" },
  }));
  await writeFile(join(extension, "worker.js"), "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`, "--window-size=1280,1024"],
  });
  try {
    await context.addCookies(await page.context().cookies());
    const zoomPage = context.pages()[0];
    await zoomPage.goto(`${origin}/settings`);
    await expect(zoomPage.getByRole("heading", { name: "修改密码" })).toBeVisible();
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    const initial = await zoomPage.evaluate(() => ({ width: innerWidth, factor: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ host, zoom }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (tabId: number, factor: number) => Promise<void>;
        } } };
        const tab = (await chrome.tabs.query({})).find(({ url }) => url?.startsWith(`${host}/`));
        if (!tab) throw new Error("未找到设置页缩放验收标签");
        await chrome.tabs.setZoom(tab.id, zoom);
      }, { host: origin, zoom: factor });
      await expect.poll(() => zoomPage.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.factor * factor);
      expect(Math.abs(await zoomPage.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      for (const theme of themes) {
        await zoomPage.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
        await zoomPage.getByRole("tab", { name: "个人资料与密码" }).click();
        expect(await checkLayout(zoomPage)).toBeGreaterThan(0);
        const savePassword = zoomPage.getByRole("button", { name: "修改密码" });
        await savePassword.focus();
        await expect(savePassword).toBeInViewport({ ratio: 1 });
        await saveZoomImage(zoomPage, evidence, `profile-${factor * 100}pct-${theme}`);
        await zoomPage.getByRole("tab", { name: "API Key 与接入" }).click();
        await checkLayout(zoomPage);
        const create = zoomPage.getByRole("button", { name: "创建 API Key" });
        await activate(zoomPage, create);
        const dialog = zoomPage.getByRole("dialog", { name: "创建 API Key" });
        const last = dialog.getByRole("checkbox", { name: "连接 MCP" });
        await tabTo(zoomPage, last);
        await expect(last).toBeInViewport();
        const submit = dialog.getByRole("button", { name: "创建密钥" });
        await expect(submit).toBeInViewport({ ratio: 1 });
        await saveZoomImage(zoomPage, evidence, `api-keys-create-${factor * 100}pct-${theme}`);
        await zoomPage.keyboard.press("Escape");
        await expect(create).toBeFocused();
      }
    }
  } finally {
    await context.close();
  }
}

test("个人设置键盘全流程、触控目标、浅深主题与浏览器缩放", async ({ page, baseURL }, info) => {
  const origin = new URL(baseURL!).origin;
  expect(["localhost", "127.0.0.1", "[::1]"]).toContain(new URL(origin).hostname);
  const evidence = info.outputPath("screenshots");
  await mkdir(evidence, { recursive: true });
  const status = await page.request.get("/api/v1/auth/setup-status");
  const browserHeaders = { Origin: origin };
  if (!(await status.json()).initialized) {
    expect((await page.request.post("/api/v1/auth/setup", { data: founder, headers: browserHeaders })).ok()).toBe(true);
  } else {
    expect((await page.request.post("/api/v1/auth/login", {
      data: { identifier: founder.username, password: founder.password }, headers: browserHeaders,
    })).ok()).toBe(true);
  }
  const username = "settings-" + randomUUID().slice(0, 8);
  const originalPassword = "settings-fixture-old";
  const newPassword = "settings-fixture-new";
  expect((await page.request.post("/api/v1/admin/users", {
    headers: browserHeaders,
    data: { username, email: `${username}@example.com`, display_name: "设置验收", password: originalPassword, role: "admin" },
  })).ok()).toBe(true);
  await page.context().clearCookies();
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin });
  await page.goto("/settings?tab=profile");
  await expect(page).toHaveURL(/\/login$/);
  await typeAt(page, page.getByLabel("邮箱或用户名"), username);
  await typeAt(page, page.getByLabel(/^密码/), originalPassword);
  await activate(page, page.getByRole("button", { name: "登录", exact: true }));
  await expect(page).toHaveURL(/\/settings\?tab=profile$/);
  await expect(page.getByRole("heading", { name: "个人设置" })).toBeVisible();

  await page.goto("/reader");
  await expect(page.getByRole("navigation", { name: "主导航" }).getByRole("link")).toHaveCount(6);
  await activate(page, page.getByRole("link", { name: /设置验收.*个人设置/ }));
  await expect(page.getByRole("link", { name: /设置验收.*个人设置/ })).toHaveAttribute("aria-current", "page");
  await typeAt(page, page.getByLabel("显示名称"), "等待保存的资料");
  await activate(page, page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "阅读器" }));
  await activate(page, page.getByRole("dialog", { name: "离开个人设置" }).getByRole("button", { name: "继续编辑" }));
  await expect(page.getByLabel("显示名称")).toHaveValue("等待保存的资料");

  await page.setViewportSize({ width: 390, height: 844 });
  await activate(page, page.getByRole("button", { name: "打开导航" }));
  const account = page.getByRole("dialog", { name: "主导航" }).getByRole("link", { name: /设置验收.*个人设置/ });
  expect((await account.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await activate(page, account);
  await expect(page.getByRole("main")).toBeFocused();

  const name = page.getByLabel("显示名称");
  expect(await name.evaluate((element) => getComputedStyle(element).fontSize)).toBe("16px");
  await typeAt(page, name, "轮值编辑与 API 验收");
  await activate(page, page.getByRole("button", { name: "保存资料" }));
  await expect(page.getByText("个人资料已保存", { exact: true })).toBeVisible();
  const current = page.getByLabel(/^当前密码/);
  const password = page.getByLabel(/^新密码/);
  const confirmation = page.getByLabel(/^确认新密码/);
  await typeAt(page, current, originalPassword);
  await typeAt(page, password, newPassword);
  await typeAt(page, confirmation, originalPassword);
  await activate(page, page.getByRole("button", { name: "修改密码" }));
  await expect(page.getByRole("alert")).toContainText("两次输入的新密码须一致");
  await expect(confirmation).toHaveAttribute("aria-invalid", "true");
  await typeAt(page, confirmation, newPassword);
  await activate(page, page.getByRole("button", { name: "修改密码" }));
  await expect(page.getByText("密码已修改", { exact: true })).toBeVisible();
  await expect(current).toBeEmpty();
  await page.getByRole("button", { name: "关闭提示" }).click();

  await tabTo(page, page.getByRole("tab", { name: "个人资料与密码" }));
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "API Key 与接入" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/settings\?tab=api-keys$/);
  await expect(page.getByRole("heading", { name: "暂无 API Key" })).toBeVisible();
  const create = page.getByRole("button", { name: "创建 API Key" });
  expect((await create.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await activate(page, create);
  const newDialog = page.getByRole("dialog", { name: "创建 API Key" });
  await expect(newDialog.getByLabel("密钥名称")).toBeFocused();
  await typeAt(page, newDialog.getByLabel("密钥名称"), "观测报告的本地接入客户端".repeat(4));
  await activate(page, newDialog.getByRole("button", { name: "创建密钥" }));
  await expect(newDialog.getByRole("alert")).toBeFocused();
  await tabTo(page, newDialog.getByRole("checkbox", { name: "读取文章" }));
  await page.keyboard.press("Space");
  await tabTo(page, newDialog.getByRole("checkbox", { name: "读取报告" }));
  await page.keyboard.press("Space");
  await scan(page, ".dialog");
  try {
    await activate(page, newDialog.getByRole("button", { name: "创建密钥" }));
    const singleUse = page.getByRole("dialog", { name: "API Key 已创建" });
    const copy = singleUse.getByRole("button", { name: "复制密钥" });
    await expect(copy).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(singleUse.getByRole("status")).toHaveText("已复制密钥。");
    // 只将比较结果带出页面，浏览器验收的日志与截图均不含密钥内容。
    expect(await page.evaluate(async () => {
      const field = document.querySelector<HTMLTextAreaElement>(".settings-secret");
      const key = await navigator.clipboard.readText();
      await navigator.clipboard.writeText("");
      return field?.value === key && key.startsWith("crk_") && key.length === 56;
    })).toBe(true);
    for (const theme of themes) {
      await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
      await saveImage(page, evidence, `one-time-390x844-${theme}`, [singleUse.getByLabel("完整密钥")]);
    }
    await page.keyboard.press("Escape");
    const discard = page.getByRole("dialog", { name: "关闭密钥展示" });
    await expect(discard.getByRole("button", { name: "返回密钥" })).toBeFocused();
    await activate(page, discard.getByRole("button", { name: "关闭并清除密钥" }));
    await expect(create).toBeFocused();
  } finally {
    // 失败时也清除仍在 DOM 中的表单值，避免诊断附件保留密钥。
    await page.evaluate(() => {
      const field = document.querySelector<HTMLTextAreaElement>(".settings-secret");
      if (field) { field.value = ""; field.textContent = ""; }
    });
  }
  await expect(page.getByLabel("完整密钥")).toHaveCount(0);

  for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 740]]) {
    await page.setViewportSize({ width, height });
    for (const theme of themes) {
      await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
      for (const tab of ["profile", "api-keys"]) {
        await page.getByRole("tab", { name: tab === "profile" ? "个人资料与密码" : "API Key 与接入" }).click();
        await checkLayout(page);
        if (width === 1440 || width === 390) await scan(page, "main");
        await saveImage(page, evidence, `${tab}-${width}x${height}-${theme}`);
        if (width === 390) {
          const bottom = tab === "profile" ? page.getByRole("button", { name: "修改密码" })
            : page.getByRole("heading", { name: "MCP", exact: true });
          await bottom.scrollIntoViewIfNeeded();
          await expect(bottom).toBeInViewport({ ratio: 1 });
          await saveImage(page, evidence, `${tab}-${width}x${height}-${theme}-bottom`);
        }
      }
    }
  }

  await checkZoom(page, origin, evidence, info);
  await page.setViewportSize({ width: 390, height: 844 });
  const revoke = page.getByRole("button", { name: /^吊销 观测报告/ });
  await activate(page, revoke);
  const revokeDialog = page.getByRole("dialog", { name: "吊销 API Key" });
  await expect(revokeDialog.getByRole("button", { name: "取消" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(revoke).toBeFocused();
  await activate(page, revoke);
  await activate(page, revokeDialog.getByRole("button", { name: "确认吊销" }));
  await expect(page.getByText("已吊销", { exact: true })).toBeVisible();

  await activate(page, page.getByRole("button", { name: "打开导航" }));
  await activate(page, page.getByRole("button", { name: "退出登录" }));
  await expect(page).toHaveURL(/\/login$/);
  await typeAt(page, page.getByLabel("邮箱或用户名"), username);
  await typeAt(page, page.getByLabel(/^密码/), newPassword);
  await activate(page, page.getByRole("button", { name: "登录", exact: true }));
  await expect(page).toHaveURL(/\/settings\?tab=api-keys$/);
  await expect(page.getByText("已吊销", { exact: true })).toBeVisible();
});
