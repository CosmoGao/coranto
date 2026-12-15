import AxeBuilder from "@axe-core/playwright";
import { chromium, devices, expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { formatBuildVersion } from "../src/api/system";

const founder = {
  display_name: "邸报管理员",
  username: "editor-admin",
  email: "admin@example.com",
  password: "管".repeat(10),
};

const member = {
  display_name: "值班编辑",
  username: "duty-editor",
  email: "duty@example.com",
  password: "fixture-member-password",
};

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let i = 0; i < 60; i++) {
    if (await target.evaluate((element) => document.activeElement === element)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function typeAt(page: Page, field: Locator, text: string) {
  await tabTo(page, field);
  await page.keyboard.insertText(text);
  await expect(field).toHaveValue(text);
}

async function choose(page: Page, control: Locator, name: string) {
  await tabTo(page, control);
  await page.keyboard.press("Enter");
  const option = page.getByRole("option", { name, exact: true });
  await expect(option).toBeVisible();
  await option.press("Enter");
}

async function theme(page: Page, value: "light" | "dark") {
  const narrow = await page.evaluate(() => innerWidth < 1200);
  if (narrow) await page.getByRole("button", { name: "打开导航" }).click();
  await page.getByRole("combobox", { name: "界面主题" }).click();
  const saved = page.waitForResponse((response) =>
    response.url().endsWith("/api/v1/auth/me/preferences") && response.request().method() === "PATCH",
  );
  await page.getByRole("option", { name: value === "light" ? "浅色" : "深色", exact: true }).click();
  expect((await saved).ok()).toBeTruthy();
  await expect(page.locator("html")).toHaveAttribute("data-theme", value);
  if (narrow) await page.getByRole("dialog").getByRole("button", { name: "关闭", exact: true }).click();
}

async function publicTheme(page: Page, value: "light" | "dark") {
  await page.getByRole("combobox", { name: "界面主题" }).click();
  await page.getByRole("option", { name: value === "light" ? "浅色" : "深色", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", value);
}

async function saveImage(page: Page, info: TestInfo, name: string) {
  const screenshots = info.outputPath("screenshots");
  await mkdir(screenshots, { recursive: true });
  await page.screenshot({ path: join(screenshots, `${name}.png`), animations: "disabled" });
}

async function saveZoomImage(page: Page, info: TestInfo, name: string) {
  const session = await page.context().newCDPSession(page);
  try {
    const { data } = await session.send("Page.captureScreenshot", {
      format: "png", fromSurface: true, captureBeyondViewport: false,
    });
    const png = Buffer.from(data, "base64");
    const screen = await page.evaluate(() => ({ w: innerWidth * devicePixelRatio, h: innerHeight * devicePixelRatio }));
    expect(Math.abs(png.readUInt32BE(16) - screen.w)).toBeLessThanOrEqual(4);
    expect(Math.abs(png.readUInt32BE(20) - screen.h)).toBeLessThanOrEqual(4);
    await writeFile(info.outputPath("screenshots", `${name}.png`), png);
  } finally {
    await session.detach();
  }
}

async function verifyLayout(page: Page) {
  const state = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const anchor = document.querySelector(
      innerWidth >= 1200 ? ".sidebar-brand" : ".mobile-header",
    )!;
    const initial = anchor.getBoundingClientRect().top;
    main.scrollTop = main.scrollHeight;
    const result = {
      bodyHeight: document.body.scrollHeight,
      bodyTop: document.body.scrollTop,
      appWidth: document.documentElement.scrollWidth,
      mainTop: main.scrollTop,
      mainLeft: main.scrollWidth - main.clientWidth,
      bodyOverflow: getComputedStyle(document.body).overflowY,
      windowTop: window.scrollY,
      viewportWidth: innerWidth,
      viewportHeight: innerHeight,
      initial,
      final: anchor.getBoundingClientRect().top,
    };
    main.scrollTop = 0;
    return result;
  });
  // 浏览器缩放时 100dvh 与 innerHeight 可能相差一个取整后的 CSS 像素。
  expect(Math.abs(state.bodyHeight - state.viewportHeight)).toBeLessThanOrEqual(1);
  expect(state.bodyOverflow).toBe("hidden");
  expect(state.windowTop).toBe(0);
  expect(state.bodyTop).toBe(0);
  expect(Math.abs(state.appWidth - state.viewportWidth)).toBeLessThanOrEqual(1);
  expect(state.mainTop).toBeGreaterThan(0);
  expect(state.mainLeft).toBe(0);
  expect(state.final).toBe(state.initial);
}

async function verifyFooter(page: Page, scope: Locator, lastField: Locator, save: Locator) {
  await lastField.focus();
  await lastField.scrollIntoViewIfNeeded();
  const field = (await lastField.boundingBox())!;
  const footer = (await scope.locator(".form-actions").boundingBox())!;
  const button = (await save.boundingBox())!;
  const height = await page.evaluate(() => innerHeight);
  expect(field.y + field.height).toBeLessThanOrEqual(footer.y);
  expect(button.y + button.height).toBeLessThanOrEqual(height);
  expect(button.x).toBeGreaterThanOrEqual(0);
}

async function verifyVersion(page: Page, label: Locator, expected: string) {
  await expect(label).toHaveText(expected);
  await expect(label).toBeInViewport({ ratio: 1 });
  const overflow = await page.evaluate(() => {
    const shell = document.querySelector(".app-shell, .public-shell")!;
    return {
      x: document.documentElement.scrollWidth - innerWidth,
      y: shell.scrollHeight - shell.clientHeight,
      scroll: window.scrollY + document.body.scrollTop,
    };
  });
  expect(overflow.x).toBeLessThanOrEqual(1);
  expect(overflow.y).toBeLessThanOrEqual(1);
  expect(overflow.scroll).toBe(0);
  expect(await label.evaluate((element) => element.scrollWidth - element.clientWidth)).toBe(0);
}

async function publicVersion(page: Page, expected: string) {
  const label = page.getByTestId("public-build-version");
  await verifyVersion(page, label, expected);
  const footer = (await label.boundingBox())!;
  const submit = page.locator(".auth-actions button[type=submit]");
  await expect(submit).toBeInViewport({ ratio: 1 });
  const button = (await submit.boundingBox())!;
  expect(button.y + button.height).toBeLessThanOrEqual(footer.y);
}

async function publicVersionOnMobile(page: Page, info: TestInfo, route: string, expected: string) {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const value of ["light", "dark"] as const) {
    await publicTheme(page, value);
    await publicVersion(page, expected);
    await scan(page);
    await saveImage(page, info, `${route}-${value}-390x844`);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

async function scan(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(results.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }))).toEqual([]);
}

type Tabs = {
  query: (options: object) => Promise<{ id: number; url?: string }[]>;
  setZoom: (id: number, zoom: number) => Promise<void>;
};

async function checkBrowserZoom(page: Page, origin: string, info: TestInfo, expectedVersion: string) {
  const path = info.outputPath("zoom-extension");
  await mkdir(path, { recursive: true });
  await writeFile(join(path, "manifest.json"), JSON.stringify({
    name: "Coranto 浏览器缩放验收",
    version: "1.0",
    manifest_version: 3,
    permissions: ["tabs"],
    background: { service_worker: "worker.js" },
  }));
  await writeFile(join(path, "worker.js"), "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    viewport: null,
    args: [`--disable-extensions-except=${path}`, `--load-extension=${path}`, "--window-size=1440,960"],
  });
  try {
    await context.addCookies(await page.context().cookies());
    const zoomPage = context.pages()[0];
    await zoomPage.goto(`${origin}/admin`);
    await expect(zoomPage.getByRole("heading", { name: "用户与日配额" })).toBeVisible();
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    const initial = await zoomPage.evaluate(() => ({ width: innerWidth, scale: devicePixelRatio }));
    for (const zoom of [2, 4]) {
      await worker.evaluate(async ({ address, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: Tabs } };
        const tab = (await chrome.tabs.query({})).find((item) => item.url?.startsWith(`${address}/`));
        if (!tab) throw new Error("未找到缩放验收页面");
        await chrome.tabs.setZoom(tab.id, factor);
      }, { address: origin, factor: zoom });
      await expect.poll(() => zoomPage.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.scale * zoom);
      expect(Math.abs(await zoomPage.evaluate(() => innerWidth) - initial.width / zoom)).toBeLessThan(3);
      await zoomPage.getByRole("button", { name: "打开导航" }).click();
      const current = zoomPage.getByRole("link", { name: "系统管理" });
      await expect(current).toHaveAttribute("aria-current", "page");
      await current.focus();
      await expect(current).toBeInViewport({ ratio: 1 });
      await verifyVersion(zoomPage, zoomPage.getByTestId("mobile-build-version"), expectedVersion);
      await zoomPage.keyboard.press("Escape");
      await expect(zoomPage.getByRole("button", { name: "打开导航" })).toBeFocused();
      await zoomPage.getByRole("button", { name: "新建用户" }).click();
      for (const value of ["light", "dark"] as const) {
        // 缩放页共用同一个账号和表单内容，保留其当前焦点与编辑状态。
        await zoomPage.evaluate((value) => { document.documentElement.dataset.theme = value; }, value);
        const editor = zoomPage.getByRole("dialog", { name: "新建用户" });
        await verifyFooter(zoomPage, editor, editor.getByLabel("初始密码"), editor.getByRole("button", { name: "创建用户" }));
        await saveZoomImage(zoomPage, info, `drawer-${value}-${zoom * 100}pct`);
      }
      await zoomPage.keyboard.press("Escape");
      await expect(zoomPage.getByRole("button", { name: "新建用户" })).toBeFocused();
      await verifyLayout(zoomPage);
    }
  } finally {
    await context.close();
  }
}

test("从首次初始化到成员越权拒绝，覆盖主题、视口、滚动和键盘", async ({ page, baseURL }, info) => {
  const origin = new URL(baseURL!).origin;
  expect(["localhost", "127.0.0.1", "[::1]"]).toContain(new URL(origin).hostname);
  const version = await page.request.get("/api/v1/version");
  expect(version.ok()).toBeTruthy();
  expect(version.headers()["cache-control"]).toBe("no-store");
  const expectedVersion = formatBuildVersion(await version.json());
  expect(expectedVersion).not.toBe("Coranto");

  const browserErrors: string[] = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && /content security policy/i.test(message.text())) {
      browserErrors.push(message.text());
    }
  });

  await test.step("在空实例只用键盘创建首位管理员", async () => {
    const status = await page.request.get("/api/v1/auth/setup-status");
    expect(await status.json(), "浏览器验收需连接新建的本地测试实例").toEqual({ initialized: false });
    await page.goto("/");
    await expect(page).toHaveURL(/\/setup$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("创建管理员");
    await publicVersion(page, expectedVersion);
    await expect(page.getByLabel("密码")).toHaveAccessibleDescription("至少 10 个字符。");
    await saveImage(page, info, "setup-light-1440x900");
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "跳到主内容" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("main")).toBeFocused();
    await scan(page);
    await publicTheme(page, "dark");
    await publicVersion(page, expectedVersion);
    await saveImage(page, info, "setup-dark-1440x900");
    await scan(page);
    await publicVersionOnMobile(page, info, "setup", expectedVersion);
    await publicTheme(page, "light");
    const submit = page.getByRole("button", { name: "创建管理员" });
    await tabTo(page, submit);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert")).toBeFocused();
    await expect(page.getByLabel("邮箱")).toHaveAttribute("aria-invalid", "true");
    await typeAt(page, page.getByLabel("显示名称"), founder.display_name);
    await typeAt(page, page.getByLabel("用户名"), founder.username);
    await typeAt(page, page.getByLabel("邮箱"), founder.email);
    await typeAt(page, page.getByLabel("密码"), founder.password);
    await tabTo(page, submit);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/admin$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("系统管理");
    await expect(page.getByRole("heading", { level: 2, name: "用户与日配额" })).toBeVisible();

    const repeated = await page.request.post("/api/v1/auth/setup", { headers: { Origin: origin }, data: founder });
    expect(repeated.status()).toBe(403);
  });

  await test.step("键盘创建成员、设置配额并验证抽屉回焦", async () => {
    const add = page.getByRole("button", { name: "新建用户" });
    await tabTo(page, add);
    await page.keyboard.press("Enter");
    const editor = page.getByRole("dialog", { name: "新建用户" });
    const name = editor.getByLabel("显示名称");
    await expect(name).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(editor.getByRole("button", { name: "关闭", exact: true })).toBeFocused();
    await typeAt(page, name, member.display_name);
    await page.keyboard.press("Escape");
    const discard = page.getByRole("dialog", { name: "放弃未保存的修改？" });
    await expect(discard.getByRole("button", { name: "继续编辑" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(name).toBeFocused();
    await expect(name).toHaveValue(member.display_name);
    await typeAt(page, editor.getByLabel("用户名"), member.username);
    await typeAt(page, editor.getByLabel("邮箱"), member.email);
    await choose(page, editor.getByRole("combobox", { name: "角色" }), "成员");
    await typeAt(page, editor.getByLabel("日配额（Token）"), "150000");
    await expect(editor.getByLabel("初始密码")).toHaveAccessibleDescription("至少 10 个字符。");
    await typeAt(page, editor.getByLabel("初始密码"), member.password);
    const submit = editor.getByRole("button", { name: "创建用户" });
    await tabTo(page, submit);
    await page.keyboard.press("Enter");
    await expect(editor).toBeHidden();
    await expect(add).toBeFocused();
    await expect(page.getByRole("row", { name: /值班编辑.*150,000/ })).toBeVisible();
    await expect(page.getByText("用户已创建", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "关闭提示" }).click();
  });

  await test.step("核对搜索、排序、分页、权限及五档浅深主题截图", async () => {
    const names = [
      "周报编辑", "市场观察", "来源校验", "产业研究资料整理与中英文信息源维护协作成员长名称",
      "运营协作", "策略编辑", "区域观察", "质量审阅", "快讯核对", "信息检索", "晨报校对",
      "宏观观察", "科技编辑", "专栏协作", "知识整理", "数据核验", "夜间值班", "研究编辑",
      "政策观察", "晨报编辑", "行业分析", "内容审阅",
    ];
    for (const [i, display_name] of names.entries()) {
      const username = i === 3 ? "editor-with-a-long-account-for-wrapping-check" : `editor-${i + 1}`;
      const created = await page.request.post("/api/v1/admin/users", {
        headers: { Origin: origin },
        data: {
          display_name, username, email: `${username}@example.com`, password: "fixture-password",
          role: i === 20 ? "admin" : "member", daily_token_quota: i % 4 ? (i + 1) * 10000 : 0,
        },
      });
      expect(created.status()).toBe(201);
      if (i === 21) {
        const user = await created.json();
        const disable = await page.request.patch(`/api/v1/admin/users/${user.id}`, {
          headers: { Origin: origin }, data: { is_active: false },
        });
        expect(disable.status()).toBe(200);
      }
    }
    await page.reload();
    await expect(page.getByText("共 24 位用户")).toBeVisible();
    await page.getByRole("button", { name: "下一页" }).click();
    await expect(page.getByText("第 2 页")).toBeVisible();
    await page.getByRole("button", { name: "上一页" }).click();
    await expect(page.getByText("第 1 页")).toBeVisible();
    await page.getByRole("columnheader", { name: "用户", exact: true }).getByRole("button").click();
    await expect(page.getByRole("columnheader", { name: "用户", exact: true })).toHaveAttribute("aria-sort", "ascending");
    const search = page.getByRole("textbox", { name: "搜索用户" });
    await search.fill("无匹配的记录");
    await search.press("Enter");
    await expect(page.getByRole("heading", { name: "没有匹配的用户" })).toBeVisible();
    await page.getByRole("button", { name: "清除筛选" }).click();
    await expect(page.getByText("共 24 位用户")).toBeVisible();
    await search.fill(member.username);
    await search.press("Enter");
    await expect(page.getByText("共 1 位用户")).toBeVisible();
    const edit = page.getByRole("button", { name: `编辑 ${member.display_name}`, exact: true });
    await edit.click();
    const editor = page.getByRole("dialog", { name: "编辑用户" });
    await editor.getByLabel("日配额（Token）").fill("175000");
    await editor.getByRole("button", { name: "保存修改" }).click();
    await expect(editor).toBeHidden();
    await expect(edit).toBeFocused();
    await expect(page.getByRole("row", { name: /值班编辑.*175,000/ })).toBeVisible();
    await page.getByRole("button", { name: "关闭提示" }).click();
    await page.getByRole("button", { name: "重置", exact: true }).click();
    await expect(page.getByText("共 24 位用户")).toBeVisible();

    for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 640]]) {
      await page.setViewportSize({ width, height });
      await verifyLayout(page);
      for (const value of ["light", "dark"] as const) {
        await theme(page, value);
        await saveImage(page, info, `admin-${value}-${width}x${height}`);
        if (width >= 1200) {
          await verifyVersion(page, page.getByTestId("sidebar-build-version"), expectedVersion);
        } else {
          const trigger = page.getByRole("button", { name: "打开导航" });
          await trigger.press("Enter");
          await verifyVersion(page, page.getByTestId("mobile-build-version"), expectedVersion);
          if (width === 390) await scan(page);
          await saveImage(page, info, `navigation-${value}-${width}x${height}`);
          await page.keyboard.press("Escape");
          await expect(trigger).toBeFocused();
        }
        if (width === 1440 || width === 390) {
          await scan(page);
          await page.getByRole("button", { name: "新建用户" }).click();
          const drawer = page.getByRole("dialog", { name: "新建用户" });
          await verifyFooter(page, drawer, drawer.getByLabel("初始密码"), drawer.getByRole("button", { name: "创建用户" }));
          await scan(page);
          await saveImage(page, info, `drawer-${value}-${width}x${height}`);
          await page.keyboard.press("Escape");
          await expect(drawer).toBeHidden();
        }
      }
    }
    await checkBrowserZoom(page, origin, info, expectedVersion);
  });

  await test.step("检查粗指针尺寸与键盘占用空间时的表单", async () => {
    const touchContext = await page.context().browser()!.newContext({
      ...devices["Pixel 7"],
      baseURL: origin,
      storageState: await page.context().storageState(),
    });
    try {
      const touch = await touchContext.newPage();
      await touch.goto("/admin");
      await expect(touch.getByRole("heading", { name: "用户与日配额" })).toBeVisible();
      expect(await touch.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBeTruthy();
      const create = touch.getByRole("button", { name: "新建用户" });
      expect((await create.boundingBox())?.height).toBeGreaterThanOrEqual(44);
      await create.tap();
      await touch.setViewportSize({ width: 390, height: 400 });
      const editor = touch.getByRole("dialog", { name: "新建用户" });
      await verifyFooter(touch, editor, editor.getByLabel("初始密码"), editor.getByRole("button", { name: "创建用户" }));
      await saveImage(touch, info, "drawer-coarse-390x400");
    } finally {
      await touchContext.close();
    }
  });

  await test.step("以成员身份登录并验证受保护页面与接口", async () => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await tabTo(page, page.getByRole("button", { name: "退出登录" }));
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: "登录邸报" })).toBeVisible();
    await publicVersion(page, expectedVersion);
    await saveImage(page, info, "login-dark-1440x900");
    await scan(page);
    await publicTheme(page, "light");
    await publicVersion(page, expectedVersion);
    await saveImage(page, info, "login-light-1440x900");
    await scan(page);
    await publicVersionOnMobile(page, info, "login", expectedVersion);
    await publicTheme(page, "light");
    await typeAt(page, page.getByLabel("邮箱或用户名"), member.username);
    await typeAt(page, page.getByLabel("密码"), member.password);
    await tabTo(page, page.getByRole("button", { name: "登录", exact: true }));
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/admin$/);
    await expect(page.getByRole("heading", { name: "没有访问权限" })).toBeVisible();
    await expect(page.getByRole("link", { name: "系统管理" })).toHaveCount(0);
    expect((await page.request.get("/api/v1/admin/users")).status()).toBe(403);
    await saveImage(page, info, "member-forbidden-light-1440x900");
    await theme(page, "dark");
    await saveImage(page, info, "member-forbidden-dark-1440x900");
    await scan(page);
  });

  expect(browserErrors).toEqual([]);
});
