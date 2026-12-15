import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import type { ArticleDetail } from "../src/api/reader";
import type { BridgeProvider } from "../src/api/wechat";
import { FIXTURE_SOURCE, FIXTURE_USER, SOURCE_ID, TIME } from "./fixtures/drift";

const ADMIN = "/admin?tab=wechat-bridges";
const BRIDGES = "/admin/wechat-bridges";
const SOURCE_EDIT = "/sources/" + SOURCE_ID + "/edit";
const WEWE = "019abc20-2222-7123-a123-444455556666";
const RSSHUB = "019abc21-2222-7123-a123-444455556666";
const ARTICLE_ID = "019abc22-2222-7123-a123-444455556666";
const ARTICLE_TITLE = "轨道观测台的微信周记";
const IMPORT = "导入公众号文章";
const LINK = "https://mp.weixin.qq.com/s/LocalFixture";
const VIEWS = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const bridge: BridgeProvider = {
  id: WEWE, name: "联合观测 · 服务组", provider_type: "wewe_rss", is_default: true, is_enabled: true,
  base_url: "http://wewe-rss:4000", auth_mode: "header_key", auth_header_name: "X-Auth-Code",
  credential_configured: true, credential_updated_at: TIME, config_json: { feed_format: "atom" },
};
const source = {
  ...FIXTURE_SOURCE, source_type: "wechat_bridge", visibility: "private",
  health_status: "healthy", active_alert: null, drift_state: "none", site_url: null,
  config_json: { mode: "provider", bridge_provider_id: WEWE, feed_identifier: "MP_WXS_FIXTURE", feed_format: "atom" },
  job_runs: [],
};
const article: ArticleDetail = {
  can_generate_enrichment: true,
  id: ARTICLE_ID, source_id: SOURCE_ID, source_title: "微信公众号单篇导入", title: ARTICLE_TITLE,
  title_translated: null, one_liner: null, importance_score: null, published_at: TIME, fetched_at: TIME,
  state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null }, tags: [],
  language: "zh-CN", author: "观测通讯", original_url: LINK, content_markdown: "本周记录了测量与复核结果。",
  enrichment: null, translation: { status: "not_requested", target_lang: "zh-CN", segments_json: [],
    translated_markdown: null, completed_parts: 0, error_code: null, error_message: null },
};
const pageOf = (items: unknown[]) => ({ items, total: items.length, page: 1, page_size: 20, has_next: false });
test.use({ actionTimeout: 10_000, navigationTimeout: 15_000 });

async function fixtures(router: Pick<BrowserContext, "route">) {
  const state = {
    list: [bridge, { ...bridge, id: RSSHUB, name: "资讯桥接", base_url: "https://rsshub.example.test/" + "b".repeat(80),
      provider_type: "rsshub", is_default: false, auth_mode: "none", credential_configured: false }] as BridgeProvider[],
    role: "admin", poll: "running", result: "queued",
    lastSource: undefined as Record<string, unknown> | undefined,
    lastBridge: undefined as Record<string, unknown> | undefined,
    listMode: "normal", holdList: undefined as Promise<void> | undefined,
  };
  await router.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.slice(7);
    const method = request.method();
    const json = (data: unknown, status = 200) => route.fulfill({ json: data, status });
    const error = (message: string, status = 422, fields?: Record<string, string>) =>
      json({ error: { code: "FIXTURE", message, details: { fields } } }, status);
    if (path === "/auth/me") return json({ ...FIXTURE_USER, role: state.role });
    if (path === "/version") return json({ version: "fixture", commit: "fixture" });
    if (path === "/basket") return json({ items: [], total: 0 });
    if (path === "/subscription-groups" || path === "/tags") return json([]);
    if (path === "/admin/users") return json(pageOf([]));
    if (path === BRIDGES) {
      if (method === "POST") {
        const { auth_token, ...data } = request.postDataJSON();
        state.lastBridge = request.postDataJSON();
        const item = { ...bridge, ...data, id: "fixture-new", credential_configured: !!auth_token };
        state.list = [...state.list, item];
        return json(item, 201);
      }
      await state.holdList;
      if (state.listMode === "error") return error("暂时无法读取桥接服务。", 502);
      return json(state.list);
    }
    if (path === BRIDGES + "/" + WEWE + "/test") return json({ ok: true, latency_ms: 18 });
    if (path === BRIDGES + "/" + WEWE && method === "DELETE") return error("仍有信息源引用此桥接服务。", 409);
    if (path === BRIDGES + "/" + WEWE && method === "PATCH") {
      state.lastBridge = request.postDataJSON();
      const { auth_token, clear_credentials, ...data } = request.postDataJSON();
      void auth_token;
      const item = { ...bridge, ...data, credential_configured: !clear_credentials };
      state.list = state.list.map((value) => value.id === WEWE ? item : value);
      return json(item);
    }
    if (path === "/sources/wechat-bridges") {
      return json(state.list.map(({ id, name, provider_type, is_default }) => ({ id, name, provider_type, is_default })));
    }
    if ((path === "/sources" && method === "POST") || (path === "/sources/" + SOURCE_ID && method === "PATCH")) {
      state.lastSource = request.postDataJSON();
      return json(source, method === "POST" ? 201 : 200);
    }
    if (path === "/sources") return json(pageOf([source]));
    if (path === "/sources/" + SOURCE_ID) return json(source);
    if (path === "/articles") return json(pageOf([]));
    if (path === "/articles/" + ARTICLE_ID) return json(article);
    if (path === "/wechat/import") {
      if (state.result === "invalid") return error("链接格式无效。", 422, { url: "请输入单篇公众号分享链接。" });
      if (state.result === "duplicate") return json({ status: "duplicate", duplicate: true, article_id: ARTICLE_ID });
      return json({ job_id: "fixture-job", status: "queued", duplicate: false }, 202);
    }
    if (path === "/wechat/imports/fixture-job") {
      if (state.poll === "error") return error("暂时无法读取导入进度。", 502);
      if (state.poll === "failed") return json({ status: "failed", error_summary: "微信要求进行访问验证。" });
      return json({ status: state.poll, duplicate: false, article_id: state.poll === "succeeded" ? ARTICLE_ID : null });
    }
    return error("夹具路由不存在。", 404);
  });
  return state;
}

async function tabTo(page: Page, target: Locator) {
  for (let attempt = 0; attempt < 55; attempt++) {
    if (await target.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function select(page: Page, name: string, option: string | RegExp) {
  await page.getByRole("combobox", { name, exact: true }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
}

async function layout(page: Page, target: Locator, scroller = "main") {
  await expect(target).toBeVisible();
  const geometry = await page.evaluate((selector) => {
    const content = document.querySelector<HTMLElement>(selector)!;
    const brand = document.querySelector(".sidebar-brand:not([aria-hidden]), .mobile-header")!;
    const top = brand.getBoundingClientRect().top;
    const previous = content.scrollTop;
    content.scrollTop = content.scrollHeight;
    const shift = brand.getBoundingClientRect().top - top;
    content.scrollTop = previous;
    return { width: innerWidth, page: document.documentElement.scrollWidth, bodyScroll: document.scrollingElement!.scrollTop,
      content: content.scrollWidth, available: content.clientWidth, shift,
      font: getComputedStyle(document.body).fontSize, line: getComputedStyle(document.body).lineHeight };
  }, scroller);
  expect(geometry.page).toBeLessThanOrEqual(geometry.width);
  expect(geometry.content).toBeLessThanOrEqual(geometry.available + 1);
  expect(geometry.bodyScroll).toBe(0);
  expect(geometry.shift).toBe(0);
  expect((await target.boundingBox())?.height).toBeGreaterThanOrEqual(geometry.width < 768 ? 44 : 36);
  expect(geometry.font).toBe(geometry.width < 768 ? "16px" : "14px");
  expect(geometry.line).toBe(geometry.width < 768 ? "24px" : "22px");
}

async function axe(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(({ target }) => target) }))).toEqual([]);
}

test("管理页键盘切换、连通测试、只写凭据、保存和删除冲突", async ({ page }) => {
  const state = await fixtures(page);
  await page.goto(ADMIN);
  const tab = page.getByRole("tab", { name: "公众号桥接配置" });
  await tabTo(page, tab);
  await page.keyboard.press("Home");
  await expect(page.getByRole("tab", { name: "用户与日配额" })).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "单点登录配置" })).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(tab).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("tab", { name: "Token 用量审计" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(tab).toHaveAttribute("aria-selected", "true");
  const testButton = page.getByRole("button", { name: "测试连接 " + bridge.name });
  await tabTo(page, testButton);
  await page.keyboard.press("Enter");
  await expect(page.getByText("连接成功 · 18 ms")).toBeVisible();
  const edit = page.getByRole("button", { name: "编辑 " + bridge.name });
  await tabTo(page, edit);
  await page.keyboard.press("Enter");
  const editor = page.getByRole("dialog", { name: "编辑桥接服务" });
  const token = editor.getByLabel("认证凭据", { exact: true });
  await expect(token).toHaveValue("");
  await expect(token).toHaveAttribute("type", "password");
  await expect(token).toHaveAttribute("autocomplete", "new-password");
  await page.keyboard.press("Escape");
  await expect(edit).toBeFocused();
  await page.keyboard.press("Enter");
  await editor.getByRole("checkbox", { name: "清空已保存的凭据" }).click();
  await expect(token).toBeDisabled();
  await editor.getByRole("button", { name: "保存" }).click();
  await expect(page.getByText("桥接服务已保存")).toBeVisible();
  expect(state.lastBridge).toMatchObject({ clear_credentials: true });
  expect(state.lastBridge).not.toHaveProperty("auth_token");
  await page.getByRole("button", { name: "删除 " + bridge.name }).click();
  const removal = page.getByRole("dialog", { name: "删除桥接服务？" });
  await expect(removal.getByRole("button", { name: "取消" })).toBeFocused();
  await removal.getByRole("button", { name: "删除服务" }).click();
  await expect(removal.getByRole("alert")).toHaveText("仍有信息源引用此桥接服务。");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "新增桥接服务" }).click();
  const create = page.getByRole("dialog", { name: "新增桥接服务" });
  await create.getByLabel("服务名称").fill("样例桥接");
  await create.getByLabel("服务根地址").fill("https://news.example.test");
  await create.getByRole("button", { name: "保存" }).click();
  await expect(page.getByRole("heading", { name: "样例桥接" })).toBeVisible();
});

test("托管 WeWe-RSS 建源、RSSHub 编辑与公开 Feed 建源", async ({ page }) => {
  const state = await fixtures(page);
  await page.goto("/sources/new");
  await select(page, "来源类型", "微信公众号");
  await page.getByRole("textbox", { name: "名称", exact: true }).fill("气象周报");
  await page.getByLabel("WeWe-RSS Feed ID").fill("MP_WXS_FIXTURE");
  await select(page, "Feed 格式", "JSON Feed");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/sources$/);
  expect(state.lastSource?.wechat_config).toEqual({
    mode: "provider", bridge_provider_id: WEWE, feed_identifier: "MP_WXS_FIXTURE", feed_format: "json",
  });
  await page.goto(SOURCE_EDIT);
  await select(page, "桥接服务", /资讯桥接/);
  await page.getByLabel("RSSHub 路由").fill("wechat/mp/album");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/sources$/);
  expect(state.lastSource?.wechat_config).toEqual({
    mode: "provider", bridge_provider_id: RSSHUB, route_path: "wechat/mp/album",
  });
  await page.goto("/sources/new");
  await select(page, "来源类型", "微信公众号");
  await select(page, "接入方式", "直填公开桥接地址");
  await page.getByRole("textbox", { name: "名称", exact: true }).fill("公开订阅");
  await page.getByLabel("桥接 Feed 地址").fill("https://feeds.example.test/wechat");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/sources$/);
  expect(state.lastSource).toMatchObject({ feed_url: "https://feeds.example.test/wechat", wechat_config: { mode: "direct_url" } });
});

test("导入键盘、失败恢复、进度、去重与阅读器直达", async ({ page }) => {
  const state = await fixtures(page);
  await page.goto("/sources");
  const trigger = page.getByRole("button", { name: "更多操作", exact: true });
  await tabTo(page, trigger);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "订阅分组" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: IMPORT, exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: IMPORT });
  const input = dialog.getByRole("textbox", { name: "公众号文章链接" });
  await expect(input).toBeFocused();
  state.result = "invalid";
  await page.keyboard.insertText(LINK);
  await page.keyboard.press("Enter");
  await expect(input).toHaveAttribute("aria-invalid", "true");
  await expect(input).toHaveValue(LINK);
  await expect(input).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "订阅分组" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: IMPORT, exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(input).toBeFocused();
  state.result = "queued";
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("status")).toHaveText("正在抓取并提取正文…");
  await expect(dialog.getByRole("button", { name: "导入文章" })).toBeDisabled();
  state.poll = "error";
  await expect(dialog.getByRole("alert")).toHaveText("暂时无法读取导入进度。");
  state.poll = "succeeded";
  await tabTo(page, dialog.getByRole("button", { name: "重试进度" }));
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("status")).toContainText("导入完成");
  const link = dialog.getByRole("link", { name: "前往阅读器查看" });
  await tabTo(page, link);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp("/reader\\?article=" + ARTICLE_ID));
  await expect(page.getByRole("heading", { name: ARTICLE_TITLE })).toBeVisible();
  state.result = "duplicate";
  await page.getByRole("button", { name: IMPORT, exact: true }).click();
  await page.getByRole("textbox", { name: "公众号文章链接" }).fill(LINK);
  await page.getByRole("button", { name: "导入文章" }).click();
  await expect(dialog.getByRole("status")).toHaveText("这篇文章已导入。");
});

test("管理列表读取、出错重试、空状态和成员权限", async ({ page }) => {
  const state = await fixtures(page);
  let release!: () => void;
  state.holdList = new Promise<void>((resolve) => { release = resolve; });
  state.listMode = "error";
  await page.goto(ADMIN);
  await expect(page.getByText("正在读取桥接服务…")).toBeVisible();
  release();
  await expect(page.getByRole("heading", { name: "无法读取桥接服务" })).toBeVisible();
  state.listMode = "normal";
  state.list = [];
  await page.getByRole("button", { name: "重试", exact: true }).click();
  await expect(page.getByText("暂无桥接服务")).toBeVisible();
  state.role = "member";
  await page.reload();
  await expect(page.getByText(/需要管理员权限/)).toBeVisible();
});

test("浅深主题五档视口的渲染、触控、焦点及 axe", async ({ page }, info) => {
  await fixtures(page);
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    for (const [width, height] of VIEWS) {
      const evidence = width === 1440 || width === 390;
      await page.setViewportSize({ width, height });
      const capture = async (name: string) => {
        if (evidence) {
          await axe(page);
          await page.screenshot({ path: info.outputPath("screenshots", `${name}-${colorScheme}-${width}.png`), animations: "disabled" });
        }
      };
      await page.goto(ADMIN);
      await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
      const add = page.getByRole("button", { name: "新增桥接服务" });
      await expect(page.getByRole("heading", { name: bridge.name })).toBeVisible();
      await layout(page, add);
      await capture("admin-list");
      const edit = page.getByRole("button", { name: "编辑 " + bridge.name });
      await edit.click();
      const drawer = page.getByRole("dialog", { name: "编辑桥接服务" });
      await tabTo(page, drawer.getByRole("button", { name: "保存" }));
      await layout(page, drawer.getByRole("button", { name: "保存" }), ".overlay-body");
      await capture("admin-editor");
      await page.keyboard.press("Escape");
      await expect(edit).toBeFocused();

      await page.goto("/sources/new");
      await select(page, "来源类型", "微信公众号");
      await page.getByRole("textbox", { name: "名称", exact: true }).fill("气象周报");
      const feed = page.getByLabel("WeWe-RSS Feed ID");
      await feed.fill("MP_WXS_FIXTURE");
      const save = page.getByRole("button", { name: "保存", exact: true });
      await tabTo(page, save);
      await layout(page, save, ".source-form-scroll");
      await capture("sources-new");
      await page.keyboard.press("Shift+Tab");
      await expect(page.getByRole("link", { name: "取消", exact: true })).toBeFocused();
      if (width === 390) {
        await page.setViewportSize({ width, height: 440 });
        await expect(save).toBeInViewport();
        await feed.focus();
        await expect(feed).toBeInViewport();
        await page.setViewportSize({ width, height });
      }

      for (const route of ["/sources", "/reader"]) {
        await page.goto(route);
        const fromMenu = route === "/sources";
        const trigger = page.getByRole("button", { name: fromMenu ? "更多操作" : IMPORT, exact: true });
        await layout(page, trigger);
        await trigger.focus();
        await page.keyboard.press("Enter");
        if (fromMenu) {
          await page.keyboard.press("ArrowDown");
          await expect(page.getByRole("menuitem", { name: IMPORT, exact: true })).toBeFocused();
          await page.keyboard.press("Enter");
        }
        const dialog = page.getByRole("dialog", { name: IMPORT });
        const input = dialog.getByRole("textbox", { name: "公众号文章链接" });
        await expect(input).toBeFocused();
        await input.fill(LINK);
        const submit = dialog.getByRole("button", { name: "导入文章" });
        await tabTo(page, submit);
        await layout(page, submit, ".overlay-body");
        await page.keyboard.press("Tab");
        await expect(dialog.getByRole("button", { name: "关闭" })).toBeFocused();
        await capture(route.slice(1) + "-import");
        await page.keyboard.press("Escape");
        await expect(trigger).toBeFocused();
      }
    }
  }
});

test("原生 Chromium 缩放及高对比模式下仍可操作", async ({ baseURL }, info) => {
  const extension = info.outputPath("zoom");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "Coranto 公众号缩放验收", version: "1.0", manifest_version: 3,
    permissions: ["tabs"], background: { service_worker: "worker.js" },
  }));
  await writeFile(extension + "/worker.js", "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", { channel: "chromium", viewport: null,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension, "--window-size=1440,960"] });
  try {
    await fixtures(context);
    const page = context.pages()[0];
    await page.goto(baseURL + ADMIN);
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    const ratio = await page.evaluate(() => devicePixelRatio);
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ baseURL, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const tab = (await chrome.tabs.query({})).find(({ url }) => url?.startsWith(baseURL ?? ""));
        await chrome.tabs.setZoom(tab!.id, factor);
      }, { baseURL, factor });
      await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBeCloseTo(ratio * factor);
      for (const colorScheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme, forcedColors: "active", reducedMotion: "reduce" });
        await page.goto(baseURL + ADMIN);
        await page.getByRole("button", { name: "新增桥接服务" }).click();
        const save = page.getByRole("button", { name: "保存", exact: true });
        await tabTo(page, save);
        await layout(page, save, ".overlay-body");
        await page.goto(baseURL + "/sources/new");
        await select(page, "来源类型", "微信公众号");
        await page.getByLabel("WeWe-RSS Feed ID").fill("MP_WXS_FIXTURE");
        await tabTo(page, save);
        await layout(page, save, ".source-form-scroll");
        for (const route of ["/sources", "/reader"]) {
          await page.goto(baseURL + route);
          if (route === "/sources") {
            await page.getByRole("button", { name: "更多操作", exact: true }).click();
            await page.getByRole("menuitem", { name: IMPORT, exact: true }).click();
          } else {
            await page.getByRole("button", { name: IMPORT, exact: true }).click();
          }
          await page.getByRole("textbox", { name: "公众号文章链接" }).fill(LINK);
          const submit = page.getByRole("button", { name: "导入文章" });
          await tabTo(page, submit);
          await layout(page, submit, ".overlay-body");
          expect(await submit.evaluate((node) => getComputedStyle(node).outlineStyle)).toBe("solid");
        }
      }
    }
  } finally {
    await context.close();
  }
});
