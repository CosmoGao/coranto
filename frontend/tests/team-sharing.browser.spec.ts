import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type APIRequestContext, type Locator, type Page, type TestInfo } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

const founder = {
  username: "editor-admin", display_name: "邸报管理员", email: "admin@example.com", password: "管".repeat(10),
};
const PASSWORD = "local-sharing-browser-fixture";
const PACK = "港口与交通观测资料";
const PUBLIC = "公开港口观察";
const PRIVATE = "个人港口备忘";
const SHARED = "团队趋势研判";
const PERSONAL = "私有提示词备忘";
const SIZES = [
  { width: 1440, height: 900 }, { width: 1024, height: 768 }, { width: 768, height: 1024 },
  { width: 390, height: 844 }, { width: 320, height: 640 },
];
const THEMES = ["light", "dark"] as const;

function localOrigin(baseURL: string | undefined) {
  const url = new URL(baseURL!);
  expect(["localhost", "127.0.0.1", "[::1]"]).toContain(url.hostname);
  return url.origin;
}

async function admin(request: APIRequestContext, origin: string) {
  const status = await request.get("/api/v1/auth/setup-status");
  const headers = { Origin: origin };
  if ((await status.json()).initialized) {
    const login = await request.post("/api/v1/auth/login", {
      headers, data: { identifier: founder.username, password: founder.password },
    });
    expect(login.ok()).toBeTruthy();
  } else {
    expect((await request.post("/api/v1/auth/setup", { headers, data: founder })).status()).toBe(201);
  }
}

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let index = 0; index < 100; index++) {
    if (await target.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function activate(page: Page, target: Locator, key = "Enter") {
  await tabTo(page, target);
  await page.keyboard.press(key);
}

async function typeAt(page: Page, target: Locator, value: string) {
  await tabTo(page, target);
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(value);
  await expect(target).toHaveValue(value);
}

async function choose(page: Page, label: string, value: string) {
  await activate(page, page.getByRole("combobox", { name: label }));
  const option = page.getByRole("option", { name: value, exact: true });
  await expect(option).toBeVisible();
  await option.press("Enter");
}

async function login(page: Page, username: string, route: string) {
  await page.goto(route);
  await expect(page.getByRole("heading", { name: "登录邸报" })).toBeVisible();
  await typeAt(page, page.getByLabel("邮箱或用户名"), username);
  await typeAt(page, page.getByLabel("密码"), PASSWORD);
  await activate(page, page.getByRole("button", { name: "登录", exact: true }));
  await expect.poll(() => new URL(page.url()).pathname + new URL(page.url()).search).toBe(route);
}

async function layout(page: Page) {
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  const state = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const anchor = document.querySelector(innerWidth >= 1200 ? ".sidebar-brand" : ".mobile-header");
    const top = anchor?.getBoundingClientRect().top;
    const scrollTop = main.scrollTop;
    main.scrollTop = main.scrollHeight;
    const anchored = anchor?.getBoundingClientRect().top === top;
    main.scrollTop = scrollTop;
    return {
      anchored,
      appOverflow: document.documentElement.scrollWidth - innerWidth,
      mainOverflow: main.scrollWidth - main.clientWidth,
      bodyScroll: document.body.scrollTop + window.scrollY,
      bodyFont: getComputedStyle(document.body).fontSize,
      lineHeight: getComputedStyle(document.body).lineHeight,
      narrow: innerWidth < 768,
    };
  });
  expect(state.anchored).toBe(true);
  expect(state.appOverflow).toBeLessThanOrEqual(1);
  expect(state.mainOverflow).toBeLessThanOrEqual(1);
  expect(state.bodyScroll).toBe(0);
  expect([state.bodyFont, state.lineHeight]).toEqual(state.narrow ? ["16px", "24px"] : ["14px", "22px"]);
}

async function a11y(page: Page, selector: string) {
  const result = await new AxeBuilder({ page }).include(selector)
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function screenshot(page: Page, info: TestInfo, name: string) {
  await page.screenshot({ path: info.outputPath("screenshots", name + ".png"), animations: "disabled" });
}

async function matrix(page: Page, ready: Locator, name: string, info: TestInfo, audit = false) {
  for (const size of SIZES) {
    await page.setViewportSize(size);
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(ready).toBeVisible();
      await layout(page);
      if (size.width === 1440 || size.width === 390) {
        if (audit) await a11y(page, "main");
        await screenshot(page, info, `${name}-${theme}-${size.width}x${size.height}`);
      }
    }
  }
  await page.setViewportSize(SIZES[0]);
}

async function zoom(page: Page, origin: string, info: TestInfo) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(join(extension, "manifest.json"), JSON.stringify({
    manifest_version: 3, name: "Coranto 缩放验收", version: "1.0", permissions: ["tabs"],
    background: { service_worker: "worker.js" },
  }));
  await writeFile(join(extension, "worker.js"), "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`, "--window-size=1280,1024"],
  });
  try {
    await context.addCookies(await page.context().cookies());
    const zoomed = context.pages()[0];
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    for (const [route, label, action] of [
      ["/sources?tab=packs", "packs", "发布源包"], ["/reports?tab=templates", "templates", "新建模板"],
    ]) {
      await zoomed.goto(origin + route);
      for (const factor of [2, 4]) {
        await worker.evaluate(async ({ origin, factor }) => {
          const { chrome } = globalThis as unknown as { chrome: { tabs: {
            query: (options: object) => Promise<{ id?: number; url?: string }[]>;
            setZoom: (id: number, zoomFactor: number) => Promise<void>;
          } } };
          const id = (await chrome.tabs.query({})).find((tab) => tab.url?.startsWith(origin + "/"))?.id;
          if (id === undefined) throw new Error("找不到缩放验收页");
          await chrome.tabs.setZoom(id, factor);
        }, { origin, factor });
        await expect.poll(() => zoomed.evaluate(() => devicePixelRatio)).toBeCloseTo(factor);
        expect(await zoomed.evaluate(() => innerWidth)).toBeLessThanOrEqual(1280 / factor + 3);
        for (const theme of THEMES) {
          await zoomed.emulateMedia({ colorScheme: theme });
          await expect(zoomed.locator("html")).toHaveAttribute("data-theme", theme);
          const button = zoomed.getByRole("button", { name: action, exact: true });
          await layout(zoomed);
          await activate(zoomed, button);
          const dialog = zoomed.getByRole("dialog");
          const field = dialog.getByLabel(label === "packs" ? "源包名称" : "模板名称");
          await expect(field).toBeVisible();
          await tabTo(zoomed, field);
          await expect(field).toBeInViewport();
          await expect(dialog.getByRole("button", { name: "取消", exact: true })).toBeInViewport();
          await screenshot(zoomed, info, `${label}-editor-${theme}-${factor * 100}pct`);
          await zoomed.keyboard.press("Escape");
          await expect(dialog).toBeHidden();
          await expect(button).toBeFocused();
        }
      }
    }
  } finally {
    await context.close();
  }
}

test("从公开订阅发布源包、按分组订阅、共享模板和派生副本", async ({ page, browser, baseURL }, info) => {
  const origin = localOrigin(baseURL);
  const suffix = randomUUID().slice(0, 8);
  const headers = { Origin: origin };
  const errors: string[] = [];
  await admin(page.request, origin);
  const authorName = "sharing-author-" + suffix;
  const peerName = "sharing-peer-" + suffix;
  const packName = PACK + " " + suffix;
  const sharedName = SHARED + " " + suffix;
  for (const [username, display_name] of [[authorName, "源包发布者"], [peerName, "源包订阅者"]]) {
    expect((await page.request.post("/api/v1/admin/users", {
      headers, data: { username, email: username + "@example.com", display_name, role: "member", password: PASSWORD },
    })).status()).toBe(201);
  }
  page.on("pageerror", (error) => errors.push(error.message));
  const ctx = await browser.newContext({ baseURL: origin });
  try {
    const author = await ctx.newPage();
    author.on("pageerror", (error) => errors.push(error.message));
    await login(author, authorName, "/sources");
    for (const [index, title] of [PUBLIC, PRIVATE].entries()) {
      expect((await author.request.post("/api/v1/sources", {
        headers, data: { title, source_type: "rss", visibility: index ? "private" : "shared",
          feed_url: `https://coranto-fixture.invalid/${suffix}/${index}.xml` },
      })).status()).toBe(201);
    }
    await tabTo(author, author.getByRole("tab", { name: "我的订阅" }));
    await author.keyboard.press("ArrowRight");
    await expect(author.getByRole("tab", { name: "团队共享源包" })).toBeFocused();
    await author.keyboard.press("Enter");
    await expect(author).toHaveURL(/\/sources\?tab=packs$/);

    const publish = author.getByRole("button", { name: "发布源包", exact: true });
    await activate(author, publish);
    const editor = author.getByRole("dialog", { name: "发布源包" });
    await typeAt(author, editor.getByLabel("源包名称"), packName);
    await typeAt(author, editor.getByLabel("分类"), "运输");
    await expect(editor.getByRole("checkbox", { name: PRIVATE })).toHaveCount(0);
    await expect(editor.getByRole("checkbox", { name: "设为官方推荐" })).toHaveCount(0);
    await activate(author, editor.getByRole("checkbox", { name: PUBLIC }), "Space");
    const note = editor.getByLabel("推荐说明");
    await typeAt(author, note, "追踪港口班次和公开数据。");
    for (const size of [SIZES[0], SIZES[3]]) {
      await author.setViewportSize(size);
      for (const theme of THEMES) {
        await author.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await expect(author.locator("html")).toHaveAttribute("data-theme", theme);
        await note.focus();
        await note.scrollIntoViewIfNeeded();
        const fieldBottom = await note.evaluate((node) => node.getBoundingClientRect().bottom);
        const footerTop = await editor.locator(".form-actions").evaluate((node) => node.getBoundingClientRect().top);
        expect(fieldBottom).toBeLessThanOrEqual(footerTop);
        await a11y(author, "[role=dialog]");
        await screenshot(author, info, `publish-editor-${theme}-${size.width}x${size.height}`);
      }
    }
    await author.keyboard.press("Escape");
    await expect(editor.getByRole("button", { name: "继续编辑" })).toBeFocused();
    await author.keyboard.press("Enter");
    await expect(note).toHaveValue("追踪港口班次和公开数据。");
    await activate(author, editor.getByRole("button", { name: "发布源包", exact: true }));
    await expect(editor).toBeHidden();
    await expect(publish).toBeFocused();
    const ownPack = author.getByRole("button", { name: "查看源包 " + packName });
    await expect(ownPack).toBeVisible();

    await author.goto("/reports?tab=templates");
    await activate(author, author.getByRole("button", { name: "新建模板" }));
    const form = author.getByRole("dialog", { name: "新建提示词模板" });
    await typeAt(author, form.getByLabel("模板名称"), sharedName);
    await choose(author, "可见范围", "团队共享");
    await typeAt(author, form.getByLabel("系统提示词"), "从原始资料提取趋势。");
    await typeAt(author, form.getByLabel("用户提示词"), "用中文汇总 {{article_count}} 篇材料。");
    await activate(author, form.getByRole("button", { name: "保存模板" }));
    await expect(author.getByRole("heading", { name: sharedName })).toBeVisible();
    const hidden = await author.request.post("/api/v1/report-templates", {
      headers, data: { name: PERSONAL, system_prompt: "仅个人使用。", user_prompt_template: "整理。" },
    });
    expect(hidden.status()).toBe(201);

    const visitor = await browser.newContext({ baseURL: origin, viewport: SIZES[3] });
    try {
      const peer = await visitor.newPage();
      peer.on("pageerror", (error) => errors.push(error.message));
      await login(peer, peerName, "/sources?tab=packs");
      const pack = peer.getByRole("button", { name: "查看源包 " + packName });
      await matrix(peer, pack, "packs", info, true);
      await peer.setViewportSize(SIZES[3]);
      await activate(peer, pack);
      const detail = peer.getByRole("dialog", { name: packName });
      await expect(detail.getByText("追踪港口班次和公开数据。")).toBeVisible();
      await expect(detail.getByRole("button", { name: "编辑源包" })).toHaveCount(0);
      await peer.keyboard.press("Escape");
      await expect(pack).toBeFocused();
      await activate(peer, pack);
      const subscribe = detail.getByRole("button", { name: "订阅源包" });
      expect((await subscribe.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await activate(peer, subscribe);
      const dialog = peer.getByRole("dialog", { name: "订阅源包" });
      await choose(peer, "订阅分组", "新建分组");
      await typeAt(peer, dialog.getByLabel("新分组名称"), "团队运输");
      for (const size of [SIZES[0], SIZES[3]]) {
        await peer.setViewportSize(size);
        for (const theme of THEMES) {
          await peer.emulateMedia({ colorScheme: theme });
          await expect(peer.locator("html")).toHaveAttribute("data-theme", theme);
          await a11y(peer, "[role=dialog]");
          await screenshot(peer, info, `pack-subscribe-${theme}-${size.width}x${size.height}`);
        }
      }
      await activate(peer, dialog.getByRole("button", { name: "订阅 1 个源" }));
      await expect(dialog).toBeHidden();
      await expect(pack).toBeFocused();
      await expect(peer.getByText("新增 1 个订阅", { exact: true })).toBeVisible();
      await activate(peer, pack);
      await expect(detail.getByText("你已订阅包内所有可用源。")).toBeVisible();
      await peer.keyboard.press("Escape");
      await peer.setViewportSize(SIZES[0]);
      await peer.goto("/sources");
      await expect(peer.getByRole("cell", { name: "团队运输", exact: true })).toBeVisible();

      await peer.goto("/reports?tab=templates");
      const shared = peer.getByRole("region", { name: "团队共享模板", exact: true });
      const card = shared.getByRole("listitem").filter({ hasText: sharedName });
      await expect(peer.getByRole("heading", { name: PERSONAL })).toHaveCount(0);
      await expect(card.getByRole("button", { name: "编辑模板" })).toHaveCount(0);
      await matrix(peer, card.getByRole("heading", { name: sharedName }), "templates", info, true);
      await activate(peer, card.getByRole("button", { name: "复制为个人模板" }));
      const fork = peer.getByRole("dialog", { name: "复制为个人模板" });
      await expect(fork.getByLabel("模板名称")).toHaveValue(sharedName + " 副本");
      await typeAt(peer, fork.getByLabel("模板名称"), "我的派生模板");
      await activate(peer, fork.getByRole("button", { name: "保存模板" }));
      await expect(peer.getByRole("region", { name: "个人模板", exact: true })
        .getByRole("heading", { name: "我的派生模板" })).toBeVisible();
      await zoom(peer, origin, info);
    } finally {
      await visitor.close();
    }
    await author.goto("/reports?tab=templates");
    const ownShared = author.getByRole("region", { name: "团队共享模板", exact: true })
      .getByRole("listitem").filter({ hasText: sharedName });
    await activate(author, ownShared.getByRole("button", { name: "编辑模板" }));
    await choose(author, "可见范围", "个人私有");
    await activate(author, author.getByRole("button", { name: "保存模板" }));
    await expect(author.getByRole("region", { name: "个人模板", exact: true })
      .getByRole("heading", { name: sharedName })).toBeVisible();
    await author.goto("/sources?tab=packs");
    await activate(author, ownPack);
    await activate(author, author.getByRole("button", { name: "删除源包", exact: true }));
    const remove = author.getByRole("dialog", { name: "删除源包" });
    await expect(remove.getByRole("button", { name: "取消" })).toBeFocused();
    await activate(author, remove.getByRole("button", { name: "删除源包", exact: true }));
    await expect(ownPack).toHaveCount(0);
  } finally {
    await ctx.close();
  }
  expect(errors).toEqual([]);
});

test("实际渲染核心路由并检查窄屏导航和键盘焦点", async ({ page, baseURL }, info) => {
  const origin = localOrigin(baseURL);
  await admin(page.request, origin);
  expect((await page.request.patch("/api/v1/auth/me/preferences", {
    headers: { Origin: origin }, data: { theme_preference: "system" },
  })).ok()).toBe(true);
  const routes = [
    ["/reader", "reader"], ["/wall", "wall"], ["/tags", "tags"],
    ["/sources", "subscriptions"], ["/sources/new", "new-source"], ["/sources/studio", "studio"],
    ["/reports", "report-workbench"], ["/reports?tab=history", "history"],
    ["/reports?tab=schedules", "schedules"], ["/reports?tab=channels", "channels"],
    ["/settings?tab=profile", "profile"], ["/settings?tab=api-keys", "api-keys"],
    ["/settings?tab=connections", "external-accounts"], ["/admin?tab=oauth-providers", "oauth-admin"],
  ];
  for (const [route, name] of routes) {
    await page.goto(route);
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible();
    await expect(page).toHaveURL(origin + route);
    await matrix(page, heading, name, info);
  }
  await page.setViewportSize(SIZES[3]);
  await page.goto("/reader");
  const trigger = page.getByRole("button", { name: "打开导航" });
  await activate(page, trigger);
  const navigation = page.getByRole("dialog", { name: "主导航" });
  const wall = navigation.getByRole("link", { name: "情报大屏" });
  await activate(page, wall);
  await expect(page).toHaveURL(origin + "/wall");
  await expect(page.locator("main")).toBeFocused();
  await page.emulateMedia({ forcedColors: "active" });
  await tabTo(page, trigger);
  expect(await trigger.evaluate((button) => getComputedStyle(button).outlineStyle)).toBe("solid");
});
