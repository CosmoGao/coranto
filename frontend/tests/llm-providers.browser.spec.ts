import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

const upstream = process.env.CORANTO_E2E_LLM_UPSTREAM;
const apiKey = "local-llm-fixture-credential";
const path = "/admin?tab=llm-providers";
const providers = "/api/v1/admin/llm-providers";
const account = {
  username: "llm-fixture-admin", email: "llm-admin@example.com", display_name: "模型服务验收管理员",
  password: "local-llm-browser-fixture",
};
const themes = ["light", "dark"] as const;
const widths = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 640]] as const;

test.use({ trace: "off", screenshot: "off", video: "off" });

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let step = 0; step < 40; step++) {
    if (await target.evaluate((element) => document.activeElement === element)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function a11y(page: Page, target: string) {
  const { violations } = await new AxeBuilder({ page }).include(target)
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function layout(page: Page, drawer?: Locator) {
  const shell = await page.evaluate(() => {
    const main = document.querySelector("main")!;
    const fixed = document.querySelector(innerWidth >= 1200 ? ".sidebar-brand" : ".mobile-header");
    const top = fixed?.getBoundingClientRect().top;
    const scroll = main.scrollTop;
    main.scrollTop = main.scrollHeight;
    const result = {
      stable: fixed?.getBoundingClientRect().top === top,
      overflow: Math.max(document.documentElement.scrollWidth - innerWidth, main.scrollWidth - main.clientWidth),
      bodyScroll: document.body.scrollTop,
      textSize: getComputedStyle(document.body).fontSize,
      lineHeight: getComputedStyle(document.body).lineHeight,
      narrow: matchMedia("(max-width: 767px), (pointer: coarse)").matches,
    };
    main.scrollTop = scroll;
    return result;
  });
  expect(shell.stable).toBe(true);
  expect(shell.overflow).toBeLessThanOrEqual(1);
  expect(shell.bodyScroll).toBe(0);
  expect([shell.textSize, shell.lineHeight]).toEqual(shell.narrow ? ["16px", "24px"] : ["14px", "22px"]);
  if (!drawer) return;
  await expect(drawer.getByRole("heading")).toBeInViewport({ ratio: 1 });
  expect(await drawer.evaluate((element) => {
    const toasts = document.querySelector(".toast-viewport");
    return !!toasts && Number(getComputedStyle(toasts).zIndex) < Number(getComputedStyle(element).zIndex);
  })).toBe(true);
  const last = drawer.getByRole("checkbox", { name: "设为全局默认" });
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport({ ratio: 1 });
  for (const name of ["取消", "保存模型服务"]) {
    await expect(drawer.getByRole("button", { name, exact: true })).toBeInViewport({ ratio: 1 });
  }
  const form = drawer.locator(".overlay-body");
  expect(await form.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
  const lastBox = (await last.boundingBox())!;
  const actions = (await drawer.locator(".form-actions").boundingBox())!;
  expect(lastBox.y + lastBox.height).toBeLessThanOrEqual(actions.y + 1);
}

async function checkZoom(page: Page, origin: string, info: TestInfo, name: string) {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(join(extension, "manifest.json"), JSON.stringify({
    manifest_version: 3, name: "Coranto 本地缩放验收", version: "1.0",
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
    await zoomPage.goto(origin + path);
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    const initial = await zoomPage.evaluate(() => ({ width: innerWidth, ratio: devicePixelRatio }));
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
      await expect.poll(() => zoomPage.evaluate(() => devicePixelRatio)).toBeCloseTo(initial.ratio * factor);
      expect(Math.abs(await zoomPage.evaluate(() => innerWidth) - initial.width / factor)).toBeLessThan(3);
      for (const theme of themes) {
        await zoomPage.emulateMedia({ colorScheme: theme });
        await zoomPage.getByRole("button", { name: `编辑 ${name}` }).click();
        const drawer = zoomPage.getByRole("dialog", { name: "编辑模型服务" });
        await tabTo(zoomPage, drawer.getByRole("button", { name: "保存模型服务" }));
        await layout(zoomPage, drawer);
        await zoomPage.keyboard.press("Escape");
        await expect(drawer).toHaveCount(0);
      }
    }
  } finally {
    await context.close();
  }
}

test("管理员可以选择模型预设、发现模型并保存两档思考配置", async ({ page, browser, baseURL }, info) => {
  test.skip(!upstream, "需要本地 CORANTO_E2E_LLM_UPSTREAM 和对应的模型主机白名单");
  const origin = new URL(baseURL!).origin;
  const headers = { Origin: origin };
  const status = await page.request.get("/api/v1/auth/setup-status");
  const initialized = (await status.json()).initialized;
  const session = initialized
    ? await page.request.post("/api/v1/auth/login", {
      headers, data: { identifier: account.username, password: account.password },
    })
    : await page.request.post("/api/v1/auth/setup", { headers, data: account });
  expect(session.ok()).toBe(true);

  await page.route("**" + providers, (route) => route.fulfill({ status: 503, json: {} }), { times: 1 });
  await page.route("**" + providers + "/presets", (route) => route.fulfill({ status: 503, json: {} }), { times: 1 });
  await page.goto(path);
  const name = "验收模型服务 " + Date.now().toString().slice(-6);
  const add = page.getByRole("button", { name: "新建模型服务" });
  await expect(page.getByRole("heading", { name: "LLM Provider 配置" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "无法加载模型服务" })).toBeVisible();
  await page.getByRole("button", { name: "重试", exact: true }).click();
  await expect(page.getByRole("heading", { name: "暂无模型服务" })).toBeVisible();
  await tabTo(page, add);
  await page.keyboard.press("Enter");
  const editor = page.getByRole("dialog", { name: "新建模型服务" });
  const preset = editor.getByRole("combobox", { name: "提供商预设" });
  const field = (name: string) => editor.getByRole("textbox", { name, exact: true });
  await expect(editor.getByRole("status").filter({ hasText: "无法加载提供商预设" })).toBeVisible();
  await editor.getByRole("button", { name: "重试加载预设" }).click();
  await expect(editor.getByRole("status").filter({ hasText: "无法加载提供商预设" })).toHaveCount(0);
  await tabTo(page, preset);
  await page.keyboard.press("Enter");
  await page.getByRole("option", { name: "小米 MiMo（按量计费）" }).click();
  await expect(field("API Base URL")).toHaveValue("https://api.xiaomimimo.com/v1");
  await expect(field("名称")).toHaveValue("小米 MiMo（按量计费）");
  await preset.click();
  await page.getByRole("option", { name: "小米 MiMo（Token Plan · 国内）" }).click();
  await expect(field("API Base URL")).toHaveValue("https://token-plan-cn.xiaomimimo.com/v1");
  await expect(field("名称")).toHaveValue("小米 MiMo（Token Plan · 国内）");
  await field("名称").fill(name);
  await preset.click();
  await page.getByRole("option", { name: "OpenAI", exact: true }).click();
  await expect(field("名称")).toHaveValue(name);
  await field("API Base URL").fill(upstream!);
  await expect(preset).toContainText("自定义（OpenAI 兼容）");
  await editor.getByLabel("API Key", { exact: true }).fill(apiKey);
  const fetch = editor.getByRole("button", { name: "获取模型列表" });
  await tabTo(page, fetch);
  await page.keyboard.press("Enter");
  await expect(editor.getByRole("button", { name: "正在获取模型…" })).toBeDisabled();
  await expect(editor.getByRole("status").filter({ hasText: "已获取 4 个模型。" })).toBeVisible();

  const light = editor.getByRole("combobox", { name: "轻量模型", exact: true });
  await tabTo(page, light);
  await page.keyboard.insertText("chat");
  const lightList = editor.getByRole("listbox", { name: "轻量模型候选" });
  await expect(lightList.getByRole("option")).toHaveText("fixture-chat");
  await page.keyboard.press("ArrowDown");
  await expect(light).toHaveAttribute("aria-activedescendant", /models-0$/);
  await a11y(page, '[role="dialog"]');
  await page.screenshot({ path: info.outputPath("llm-model-filter-1440x900-light.png") });
  await page.keyboard.press("Escape");
  await expect(lightList).toHaveCount(0);
  await expect(light).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(light).toHaveValue("fixture-chat");

  const reasoning = editor.getByRole("combobox", { name: "推理模型", exact: true });
  await reasoning.fill("think");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(reasoning).toHaveValue("fixture-think");
  await reasoning.fill("fixture-think-manual");
  await expect(editor.getByText("没有匹配的模型，可以直接使用输入的 ID。")).toBeVisible();
  await editor.getByRole("button", { name: "显示向量模型（Embedding）候选" }).click();
  const vectors = editor.getByRole("listbox", { name: "向量模型（Embedding）候选" });
  await expect(vectors.getByRole("option").first()).toHaveText("bge-fixture");
  await vectors.getByRole("option", { name: "fixture-embedding" }).click();
  await expect(editor.getByRole("combobox", { name: "向量模型（Embedding）", exact: true })).toHaveValue("fixture-embedding");
  for (const [label, option] of [
    ["轻量模型思考模式", "开启思考"], ["轻量模型思考深度", "高"],
    ["推理模型思考模式", "开启思考"], ["推理模型思考深度", "低"], ["推理模型思考模式", "关闭思考"],
  ]) {
    await editor.getByRole("combobox", { name: label }).click();
    await page.getByRole("option", { name: option, exact: true }).click();
    await expect(editor.getByRole("combobox", { name: label })).toContainText(option);
  }
  await expect(editor.getByRole("combobox", { name: "推理模型思考深度" })).toHaveCount(0);
  await tabTo(page, editor.getByRole("button", { name: "保存模型服务" }));
  await page.keyboard.press("Enter");
  await expect(editor).toHaveCount(0);
  await expect(add).toBeFocused();
  const row = page.getByRole("listitem").filter({ hasText: name });
  const edit = row.getByRole("button", { name: `编辑 ${name}` });
  await expect(row.getByText("开启思考 · 高")).toBeVisible();
  await expect(row.getByText("关闭思考")).toBeVisible();
  await row.getByRole("button", { name: "测试连接" }).click();
  await expect(row.getByText(/聊天模型连接成功/)).toBeVisible();
  await expect(row.getByText(/向量模型可用/)).toBeVisible();

  for (const [width, height] of widths) {
    await page.setViewportSize({ width, height });
    for (const theme of themes) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(edit).toBeVisible();
      await layout(page);
      const screenshot = width === 1440 || width === 390;
      if (screenshot) {
        await a11y(page, "main");
        await page.screenshot({ path: info.outputPath(`llm-list-${width}x${height}-${theme}.png`) });
      }
      await edit.click();
      const drawer = page.getByRole("dialog", { name: "编辑模型服务" });
      await expect(drawer.getByLabel("API Key", { exact: true })).toHaveValue("");
      await expect(drawer.getByRole("combobox", { name: "轻量模型思考深度" })).toContainText("高");
      await expect(drawer.getByRole("combobox", { name: "推理模型思考模式" })).toContainText("关闭思考");
      await layout(page, drawer);
      if (screenshot) {
        await a11y(page, '[role="dialog"]');
        await drawer.getByRole("textbox", { name: "轻量模型", exact: true }).evaluate((input) => {
          const body = input.closest(".overlay-body")!;
          const field = input.closest(".field")!;
          body.scrollTop += field.getBoundingClientRect().top - body.getBoundingClientRect().top - 8;
        });
        await expect(drawer.getByRole("heading")).toBeInViewport({ ratio: 1 });
        await page.screenshot({ path: info.outputPath(`llm-drawer-${width}x${height}-${theme}.png`) });
      }
      await tabTo(page, drawer.getByRole("button", { name: "保存模型服务" }));
      await page.keyboard.press("Tab");
      expect(await drawer.evaluate((element) => element.contains(document.activeElement))).toBe(true);
      await page.keyboard.press("Escape");
      await expect(edit).toBeFocused();
    }
  }

  await edit.click();
  const drawer = page.getByRole("dialog", { name: "编辑模型服务" });
  await drawer.getByRole("button", { name: "获取模型列表" }).click();
  await expect(drawer.getByText("已获取 4 个模型。")).toBeVisible();
  await drawer.getByRole("textbox", { name: "API Base URL", exact: true }).fill(upstream! + "/unsupported");
  await expect(drawer.getByText("已获取 4 个模型。")).toHaveCount(0);
  await expect(drawer.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveCount(0);
  await drawer.getByRole("button", { name: "获取模型列表" }).click();
  await expect(drawer.getByRole("status").filter({ hasText: "请填写新地址的 API Key" })).toBeVisible();
  await drawer.getByRole("button", { name: "保存模型服务" }).click();
  await expect(drawer.getByRole("alert")).toBeFocused();
  await expect(drawer.getByLabel("API Key", { exact: true })).toHaveAttribute("aria-invalid", "true");
  await drawer.getByRole("checkbox", { name: "清空已保存的凭据" }).check();
  await drawer.getByRole("button", { name: "获取模型列表" }).click();
  await expect(drawer.getByRole("status").filter({ hasText: "可手工输入模型 ID" })).toBeVisible();
  const manual = drawer.getByRole("textbox", { name: "轻量模型", exact: true });
  await manual.fill("fixture-manual");
  await page.keyboard.press("Escape");
  const confirm = page.getByRole("dialog", { name: "放弃修改？" });
  await expect(confirm.getByRole("button", { name: "继续编辑" })).toBeFocused();
  await confirm.getByRole("button", { name: "继续编辑" }).click();
  await expect(manual).toHaveValue("fixture-manual");
  await page.keyboard.press("Escape");
  await confirm.getByRole("button", { name: "放弃修改" }).click();
  await expect(edit).toBeFocused();

  await checkZoom(page, origin, info, name);
  const touch = await browser.newContext({
    viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, colorScheme: "dark",
    storageState: await page.context().storageState(),
  });
  try {
    const mobile = await touch.newPage();
    await mobile.goto(origin + path);
    await mobile.getByRole("button", { name: `编辑 ${name}` }).tap();
    const mobileDrawer = mobile.getByRole("dialog", { name: "编辑模型服务" });
    const mobileFetch = mobileDrawer.getByRole("button", { name: "获取模型列表" });
    expect((await mobileFetch.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await mobileFetch.tap();
    await expect(mobileDrawer.getByText("已获取 4 个模型。")).toBeVisible();
    await mobileDrawer.getByRole("button", { name: "显示轻量模型候选" }).tap();
    await a11y(mobile, '[role="dialog"]');
    await mobileDrawer.getByRole("option", { name: "fixture-chat" }).tap();
    await expect(mobileDrawer.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("fixture-chat");
    await mobile.setViewportSize({ width: 390, height: 450 });
    await layout(mobile, mobileDrawer);
    const save = mobileDrawer.getByRole("button", { name: "保存模型服务" });
    expect((await save.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  } finally {
    await touch.close();
  }
});
