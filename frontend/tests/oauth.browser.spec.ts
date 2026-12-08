import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

const mock = process.env.CORANTO_E2E_OAUTH_IDP;
const adminAccount = {
  username: "sso-fixture-admin", email: "sso-admin@example.com", display_name: "单点登录验收管理员",
  password: "local-oauth-browser-fixture",
};
const fixtureSecret = "mock-oauth-fixture-only";
const adminPath = "/admin?tab=oauth-providers";
const connectionsPath = "/settings?tab=connections";
const themes = ["light", "dark"] as const;
const sizes = [
  { width: 1440, height: 900 }, { width: 1024, height: 768 }, { width: 768, height: 1024 },
  { width: 390, height: 844 }, { width: 320, height: 640 },
];

test.use({ trace: "off", video: "off", screenshot: "off" });

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let count = 0; count < 75; count++) {
    if (await target.evaluate((element) => element === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function enter(page: Page, target: Locator) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

async function typeAt(page: Page, target: Locator, text: string) {
  await tabTo(page, target);
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(text);
}

async function checkLayout(page: Page) {
  const dimensions = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const fixed = document.querySelector(".public-header")
      ?? document.querySelector(innerWidth >= 1200 ? ".sidebar-brand" : ".mobile-header");
    const top = fixed?.getBoundingClientRect().top;
    const position = main.scrollTop;
    main.scrollTop = main.scrollHeight;
    const results = [
      document.documentElement.scrollWidth - innerWidth,
      main.scrollWidth - main.clientWidth,
      document.body.scrollTop,
    ];
    const anchored = top === fixed?.getBoundingClientRect().top;
    main.scrollTop = position;
    return { anchored, results };
  });
  expect(dimensions.anchored).toBe(true);
  for (const delta of dimensions.results) expect(delta).toBeLessThanOrEqual(1);
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
}

async function a11y(page: Page, selector: string) {
  const result = await new AxeBuilder({ page }).include(selector)
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function matrix(page: Page, evidence: string, name: string, ready: Locator) {
  for (const size of sizes) {
    await page.setViewportSize(size);
    for (const theme of themes) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(ready).toBeVisible();
      await checkLayout(page);
      if (size.width === 1440 || size.width === 390) {
        await a11y(page, "main");
        await page.screenshot({ path: join(evidence, `${name}-${size.width}x${size.height}-${theme}.png`) });
      }
    }
  }
  await page.setViewportSize(sizes[0]);
}

async function zoom(
  context: BrowserContext, origin: string, evidence: string, info: TestInfo, target: string,
) {
  const extension = info.outputPath("oauth-browser-zoom");
  await mkdir(extension, { recursive: true });
  await writeFile(join(extension, "manifest.json"), JSON.stringify({
    manifest_version: 3, name: "Coranto 本地缩放验收", version: "1.0",
    permissions: ["tabs"], background: { service_worker: "worker.js" },
  }));
  await writeFile(join(extension, "worker.js"), "chrome.runtime.onInstalled.addListener(() => {});");
  const chromiumContext = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`, "--window-size=1280,1024"],
  });
  try {
    await chromiumContext.addCookies(await context.cookies());
    const page = chromiumContext.pages()[0];
    await page.goto(origin + target);
    const worker = chromiumContext.serviceWorkers()[0] ?? await chromiumContext.waitForEvent("serviceworker");
    const initial = await page.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ origin, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, zoom: number) => Promise<void>;
        } } };
        const tab = (await chrome.tabs.query({})).find(({ url }) => url?.startsWith(origin + "/"));
        if (!tab) throw new Error("找不到缩放验收页");
        await chrome.tabs.setZoom(tab.id, factor);
      }, { origin, factor });
      await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await page.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      for (const theme of themes) {
        await page.emulateMedia({ colorScheme: theme });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        const action = target === adminPath
          ? page.getByRole("button", { name: "新增提供商" })
          : target === connectionsPath
            ? page.getByRole("button", { name: /解绑 模拟 OIDC/ })
            : page.getByRole("link", { name: "使用模拟 OIDC登录" });
        await checkLayout(page);
        // 缩放会重排已聚焦的控件。再次走键盘焦点顺序，验证布局能滚动到目标。
        await page.keyboard.press("Shift+Tab");
        await tabTo(page, action);
        await expect(action).toBeInViewport();
        const name = target.slice(1).split("?")[0];
        const cdp = await chromiumContext.newCDPSession(page);
        const { data } = await cdp.send("Page.captureScreenshot", { format: "png", fromSurface: true });
        await writeFile(join(evidence, `${name}-${factor * 100}pct-${theme}.png`), Buffer.from(data, "base64"));
        await cdp.detach();
        if (target === adminPath) {
          await enter(page, action);
          const form = page.getByRole("dialog", { name: "新增登录提供商" });
          await tabTo(page, form.getByRole("checkbox", { name: "按已验证邮箱自动绑定现有账号" }));
          await expect(form.getByRole("button", { name: "保存提供商" })).toBeInViewport();
          await page.keyboard.press("Escape");
          await expect(action).toBeFocused();
        }
      }
    }
  } finally {
    await chromiumContext.close();
  }
}

test("飞书与 OIDC 单点登录的真实浏览器闭环", async ({ page, browser, baseURL }, info) => {
  test.skip(!mock, "需启动本地 Mock IdP 并设置 CORANTO_E2E_OAUTH_IDP");
  const origin = new URL(baseURL!).origin;
  for (const value of [origin, mock!]) expect(["localhost", "127.0.0.1"]).toContain(new URL(value).hostname);
  const headers = { Origin: origin };
  const evidence = info.outputPath("screenshots");
  await mkdir(evidence, { recursive: true });
  expect((await (await page.request.get("/api/v1/auth/setup-status")).json()).initialized).toBe(false);
  await page.goto("/setup");
  await expect(page.getByRole("heading", { name: "创建管理员" })).toBeVisible();
  await expect(page.getByRole("group", { name: "外部账号登录" })).toHaveCount(0);
  expect((await page.request.post("/api/v1/auth/setup", { headers, data: adminAccount })).status()).toBe(201);

  const visitor = await browser.newContext({ baseURL: origin });
  const member = await visitor.newPage();
  await member.goto("/login");
  await expect(member.getByRole("group", { name: "外部账号登录" })).toHaveCount(0);
  await matrix(member, evidence, "login-off", member.getByRole("button", { name: "登录", exact: true }));

  await page.goto("/admin");
  await tabTo(page, page.getByRole("tab", { name: "用户与日配额" }));
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "单点登录配置" })).toBeFocused();
  await expect(page).toHaveURL(/tab=oauth-providers$/);
  await expect(page.getByRole("heading", { name: "暂无登录提供商" })).toBeVisible();
  const add = page.getByRole("button", { name: "新增提供商" });
  await enter(page, add);
  const form = page.getByRole("dialog", { name: "新增登录提供商" });
  await expect(form.getByLabel(/^显示名称/)).toBeFocused();
  await typeAt(page, form.getByLabel(/^显示名称/), "模拟 OIDC");
  await typeAt(page, form.getByLabel(/^提供商标识/), "browser-oidc");
  await typeAt(page, form.getByLabel(/^OIDC Issuer URL/), mock + "/oidc");
  await typeAt(page, form.getByLabel(/^Client ID/), "mock-oidc-client");
  const secret = form.getByLabel(/^Client Secret/);
  await expect(secret).toHaveAttribute("type", "password");
  await typeAt(page, secret, fixtureSecret);
  for (const label of ["启用登录", "允许自动注册"]) {
    const checkbox = form.getByRole("checkbox", { name: label });
    await tabTo(page, checkbox);
    await page.keyboard.press("Space");
    await expect(checkbox).toBeChecked();
  }
  await enter(page, form.getByRole("button", { name: "保存提供商" }));
  await expect(form).toHaveCount(0);
  await expect(add).toBeFocused();
  await enter(page, page.getByRole("button", { name: "测试连接 模拟 OIDC" }));
  await expect(page.getByText("已验证提供商端点与 JWKS。")).toBeVisible();

  expect((await page.request.post("/api/v1/admin/oauth-providers", { headers, data: {
    slug: "browser-feishu", provider_type: "feishu", display_name: "模拟飞书",
    client_id: "mock-feishu-client", client_secret: fixtureSecret, is_enabled: true,
    authorize_url: mock + "/feishu/authorize", token_url: mock + "/feishu/token", userinfo_url: mock + "/feishu/userinfo",
  } })).status()).toBe(201);
  await page.reload();
  await matrix(page, evidence, "admin", page.getByRole("heading", { name: "模拟飞书" }));
  for (const [size, theme] of sizes.flatMap((size) => themes.map((theme) => [size, theme] as const))) {
    await page.setViewportSize(size);
    await page.emulateMedia({ colorScheme: theme });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    const edit = page.getByRole("button", { name: "编辑 模拟飞书" });
    await enter(page, edit);
    const drawer = page.getByRole("dialog", { name: "编辑登录提供商" });
    await expect(drawer.getByLabel("显示名称")).toBeFocused();
    await expect(drawer.getByLabel("Client Secret")).toHaveValue("");
    const autoLink = drawer.getByRole("checkbox", { name: "按已验证邮箱自动绑定现有账号" });
    const warning = drawer.getByText(/飞书用户信息接口.*email_verified/);
    await expect(warning).toHaveCount(0);
    await tabTo(page, autoLink);
    await page.keyboard.press("Space");
    await expect(autoLink).toBeChecked();
    await expect(autoLink).toHaveAccessibleDescription(/email_verified.*企业邮箱.*允许的邮箱域名/);
    await warning.scrollIntoViewIfNeeded();
    await expect(warning).toBeInViewport({ ratio: 1 });
    await a11y(page, "[role=dialog]");
    const save = drawer.getByRole("button", { name: "保存提供商" });
    await expect(save).toBeInViewport();
    if (size.width === 1440 || size.width === 390) {
      await page.screenshot({ path: join(evidence, `feishu-drawer-${size.width}x${size.height}-${theme}.png`) });
    }
    await page.keyboard.press("Tab");
    await expect(drawer.getByRole("button", { name: "取消" })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(save).toBeFocused();
    await page.keyboard.press("Tab");
    await expect.poll(() => drawer.evaluate((element) => element.contains(document.activeElement))).toBe(true);
    await page.keyboard.press("Escape");
    const discard = page.getByRole("dialog", { name: "放弃修改？" });
    await expect(discard.getByRole("button", { name: "继续编辑" })).toBeFocused();
    await enter(page, discard.getByRole("button", { name: "放弃修改" }));
    await expect(edit).toBeFocused();
  }
  await page.setViewportSize(sizes[0]);

  await member.goto(connectionsPath);
  await expect(member).toHaveURL(/\/login$/);
  const oidcLogin = member.getByRole("link", { name: "使用模拟 OIDC登录" });
  await matrix(member, evidence, "login-on", oidcLogin);
  await member.setViewportSize(sizes[3]);
  for (const control of [oidcLogin, member.getByRole("button", { name: "登录", exact: true })]) {
    expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
  await oidcLogin.click();
  await expect(member).toHaveURL(/\/oidc\/authorize\?/);
  await enter(member, member.getByRole("button", { name: "批准模拟授权" }));
  await expect(member).toHaveURL(/tab=connections$/);
  const unlinkOidc = member.getByRole("button", { name: "解绑 模拟 OIDC" });
  await enter(member, unlinkOidc);
  let confirm = member.getByRole("dialog", { name: "解绑外部账号？" });
  await expect(confirm.getByRole("button", { name: "取消" })).toBeFocused();
  await enter(member, confirm.getByRole("button", { name: "解绑账号" }));
  await expect(confirm.getByRole("alert")).toContainText("请先设置本地密码");
  await member.keyboard.press("Escape");
  await expect(unlinkOidc).toBeFocused();

  const bindFeishu = member.getByRole("link", { name: "绑定 模拟飞书" });
  expect((await bindFeishu.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await enter(member, bindFeishu);
  await expect(member).toHaveURL(/\/feishu\/authorize\?/);
  await enter(member, member.getByRole("button", { name: "批准模拟授权" }));
  await expect(member.getByText("外部账号已绑定。")).toBeVisible();
  await member.goto(connectionsPath);
  await matrix(member, evidence, "connections", member.getByRole("button", { name: "解绑 模拟飞书" }));

  await zoom(page.context(), origin, evidence, info, adminPath);
  await zoom(visitor, origin, evidence, info, connectionsPath);
  const signedOut = await browser.newContext({ baseURL: origin });
  try { await zoom(signedOut, origin, evidence, info, "/login"); }
  finally { await signedOut.close(); }

  await member.setViewportSize(sizes[3]);
  await tabTo(member, member.getByRole("tab", { name: "外部账号绑定" }));
  await member.keyboard.press("Home");
  await expect(member.getByRole("tab", { name: "个人资料与密码" })).toBeFocused();
  await member.keyboard.press("Enter");
  await expect(member.getByRole("heading", { name: "设置本地密码" })).toBeVisible();
  await expect(member.getByLabel("当前密码")).toHaveCount(0);
  await typeAt(member, member.getByLabel(/^新密码/), adminAccount.password);
  await typeAt(member, member.getByLabel(/^确认新密码/), adminAccount.password);
  await enter(member, member.getByRole("button", { name: "设置本地密码" }));
  await expect(member.getByText("本地密码已设置", { exact: true })).toBeVisible();
  await tabTo(member, member.getByRole("tab", { name: "个人资料与密码" }));
  await member.keyboard.press("End");
  await expect(member.getByRole("tab", { name: "外部账号绑定" })).toBeFocused();
  await member.keyboard.press("Enter");
  await expect(member).toHaveURL(/\/settings\?tab=connections$/);
  await enter(member, unlinkOidc);
  confirm = member.getByRole("dialog", { name: "解绑外部账号？" });
  await enter(member, confirm.getByRole("button", { name: "解绑账号" }));
  await expect(unlinkOidc).toHaveCount(0);
  await expect(member.getByRole("heading", { name: "外部账号绑定" })).toBeFocused();

  await enter(member, member.getByRole("button", { name: "打开导航" }));
  await enter(member, member.getByRole("button", { name: "退出登录" }));
  await expect(member).toHaveURL(/\/login$/);
  const feishuLogin = member.getByRole("link", { name: "使用模拟飞书登录" });
  await enter(member, feishuLogin);
  await enter(member, member.getByRole("button", { name: "批准模拟授权" }));
  await expect(member).toHaveURL(/\/settings\?tab=connections$/);
  const identity = await member.request.get("/api/v1/auth/me");
  expect((await identity.json()).email).toBe("reader@example.com");
  await visitor.close();

  const touch = await browser.newContext({ baseURL: origin, hasTouch: true, isMobile: true, viewport: sizes[3] });
  try {
    const page = await touch.newPage();
    await page.goto("/login");
    expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    const sso = page.getByRole("link", { name: "使用模拟飞书登录" });
    await expect(sso).toBeVisible();
    expect((await sso.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await page.emulateMedia({ forcedColors: "active" });
    await tabTo(page, sso);
    expect(await sso.evaluate((element) => getComputedStyle(element).outlineStyle)).toBe("solid");
    await page.setViewportSize({ width: 390, height: 480 });
    await tabTo(page, page.getByLabel("密码"));
    await expect(page.getByRole("button", { name: "登录", exact: true })).toBeInViewport();
  } finally {
    await touch.close();
  }
});
