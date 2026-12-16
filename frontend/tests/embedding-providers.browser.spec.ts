import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { EmbeddingProvider, EmbeddingProbeStatus } from "../src/api/ai";
import { FIXTURE_USER, TIME } from "./fixtures/drift";

const path = "/admin?tab=llm-providers";
const vectors = "/api/v1/admin/embedding-providers";
const preset = { id: "openrouter", name: "OpenRouter", base_url: "https://openrouter.ai/api/v1" };
const model = "openai/text-embedding-3-small";
const provider: EmbeddingProvider = {
  id: "vector", name: preset.name, base_url: preset.base_url, embedding_model: model,
  credential_configured: true, credential_updated_at: TIME, is_enabled: true, is_default: true, updated_at: TIME,
};

async function setup(page: Page, { empty = false, name = preset.name } = {}) {
  let saved = empty ? undefined : { ...provider, name };
  const probes: EmbeddingProbeStatus[] = ["ok", "unsupported", "dimension_mismatch", "auth_failed", "rate_limited", "error"];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url()).pathname;
    const method = request.method();
    const json = (data: unknown) => route.fulfill({ json: data });
    if (url.endsWith("/auth/me")) return json(FIXTURE_USER);
    if (url.endsWith("/system-settings")) return json({ auto_enrich_enabled: true });
    if (url.endsWith("/capabilities")) return json({ enabled: false });
    if (url.endsWith("/llm-providers")) {
      expect(method).toBe("GET");
      return json([{ id: "chat", name, base_url: preset.base_url, is_enabled: true, is_default: true,
        provider_type: "openai_compatible", light_model: "fixture-light", reasoning_model: "fixture-reasoning" }]);
    }
    if (url === vectors + "/presets") return json([preset,
      { id: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1" },
      { id: "custom", name: "自定义（OpenAI 兼容）", base_url: "" }]);
    if (url === vectors + "/models") {
      expect(request.postDataJSON().base_url).toBe(preset.base_url);
      return json({ models: [model, "bge-fixture"] });
    }
    if (url === vectors + "/vector/test") {
      const status = probes.shift();
      return json({ ok: status === "ok", status, latency_ms: 15,
        dimensions: status === "ok" ? 1536 : status === "dimension_mismatch" ? 768 : null });
    }
    if (url === vectors && method === "GET") return json(saved ? [saved] : []);
    if (url === vectors + "/vector" && method === "DELETE") {
      saved = undefined;
      return route.fulfill({ status: 204 });
    }
    if ((url === vectors && method === "POST") || (url === vectors + "/vector" && method === "PATCH")) {
      const body = request.postDataJSON();
      expect(Object.keys(body).every((key) => ["name", "base_url", "embedding_model", "is_default", "is_enabled",
        "api_key", "clear_credentials"].includes(key))).toBe(true);
      if (method === "POST") expect(body.api_key).toBeTruthy();
      else expect(body).not.toHaveProperty("api_key");
      const { api_key, clear_credentials, ...fields } = body;
      saved = { ...provider, ...fields, credential_configured: !clear_credentials && !!(api_key || saved?.credential_configured),
        updated_at: new Date().toISOString() };
      return json(saved);
    }
    return json([]);
  });
  await page.goto(path);
}

async function accessibility(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }))).toEqual([]);
}

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`同名服务双区与向量抽屉 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await setup(page);
      await expect(page.getByRole("tab")).toHaveCount(6);
      await expect(page.getByRole("tab", { selected: true })).toHaveText("LLM Provider 配置");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const chat = page.getByRole("list", { name: "对话模型服务列表" });
      const list = page.getByRole("list", { name: "向量模型服务列表" });
      await expect(chat.getByText(/向量/)).toHaveCount(0);
      await expect(list.getByText("向量 · " + model)).toBeVisible();
      expect((await chat.boundingBox())!.y).toBeLessThan((await list.boundingBox())!.y);
      const edit = page.getByRole("button", { name: "编辑向量服务 OpenRouter" });
      const add = page.getByRole("button", { name: "新建向量模型服务" });
      await edit.focus();
      await expect(edit).toBeInViewport();
      if (width < 768) expect((await add.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      const main = page.locator("main");
      expect(await main.evaluate((el) => Math.max(el.scrollWidth - el.clientWidth,
        document.documentElement.scrollWidth - innerWidth))).toBeLessThanOrEqual(1);
      await accessibility(page);
      await page.screenshot({ path: info.outputPath(`providers-${width}-${theme}.png`) });
      await page.keyboard.press("Enter");
      const drawer = page.getByRole("dialog", { name: "编辑向量模型服务" });
      await expect(drawer.getByLabel("API Key", { exact: true })).toHaveValue("");
      await expect(drawer.getByText(/轻量模型|推理模型|CLI 引擎|上下文窗口|思考模式/)).toHaveCount(0);
      await drawer.getByRole("textbox", { name: "向量模型 ID" }).focus();
      const save = drawer.getByRole("button", { name: "保存向量服务" });
      await expect(save).toBeInViewport({ ratio: 1 });
      if (width < 768) expect((await save.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      expect(await drawer.locator(".overlay-body").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      await accessibility(page);
      await page.screenshot({ path: info.outputPath(`editor-${width}-${theme}.png`) });
      await save.focus();
      await page.keyboard.press("Tab");
      await expect(drawer.locator(":focus")).toHaveCount(1);
      await page.keyboard.press("Escape");
      await expect(edit).toBeFocused();
    });
  }
}

for (const [width, height, length] of [[390, 844, 48], [320, 720, 128], [320, 218, 128]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`长名称删除确认可换行并保留键盘操作 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      const name = "A".repeat(length);
      await setup(page, { name });
      for (const [label, title] of [["删除向量服务 ", "删除向量模型服务"], ["删除 ", "删除对话模型服务"]]) {
        const opener = page.getByRole("button", { name: label + name, exact: true });
        await opener.press("Enter");
        const dialog = page.getByRole("dialog", { name: title });
        await expect(dialog.getByRole("button", { name: "取消" })).toBeFocused();
        await expect(dialog).toHaveAccessibleDescription(new RegExp(name));
        const text = dialog.locator(".overlay-header p");
        for (const area of [dialog, text]) {
          expect(await area.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
        }
        if (height >= 720) {
          expect(await text.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
        } else {
          await page.keyboard.press("Shift+Tab");
          await expect(dialog.getByRole("button", { name: "关闭" })).toBeFocused();
          await page.keyboard.press("Shift+Tab");
          await expect(text).toBeFocused();
          await page.keyboard.press("End");
          await expect.poll(() => text.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop))
            .toBeLessThanOrEqual(1);
          await page.keyboard.press("Tab");
          await page.keyboard.press("Tab");
        }
        for (const action of ["关闭", "取消", title]) {
          await expect(dialog.getByRole("button", { name: action, exact: true })).toBeInViewport({ ratio: 1 });
        }
        await page.keyboard.press("Tab");
        await expect(dialog.getByRole("button", { name: title })).toBeFocused();
        await accessibility(page);
        await page.screenshot({ path: info.outputPath(`${title}-${width}x${height}-${theme}.png`) });
        await page.keyboard.press("Escape");
        await expect(opener).toBeFocused();
      }
    });
  }
}

test("向量服务可单独发现模型、手填、启停、测试、改址和删除", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await setup(page, { empty: true });
  await expect(page.getByText("尚未配置向量服务")).toBeVisible();
  const add = page.getByRole("button", { name: "新建向量模型服务" });
  await add.press("Enter");
  const drawer = page.getByRole("dialog", { name: /向量模型服务/ });
  const presets = drawer.getByRole("combobox", { name: "提供商预设" });
  for (const name of ["OpenAI", "OpenRouter"]) {
    await presets.press("Enter");
    await page.getByRole("option", { name, exact: true }).press("Enter");
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect(presets).toBeFocused();
    await expect(drawer.getByRole("textbox", { name: "名称" })).toHaveValue(name);
  }
  await drawer.getByLabel("API Key", { exact: true }).fill("fixture-only");
  const fetchModels = drawer.getByRole("button", { name: "获取模型列表" });
  await expect(fetchModels).toBeEnabled();
  await fetchModels.focus();
  await expect(fetchModels).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(drawer.getByRole("status").getByText("已获取 2 个模型。")).toBeVisible();
  const field = drawer.getByRole("combobox", { name: "向量模型 ID", exact: true });
  await field.press("ArrowDown");
  await expect(drawer.getByRole("listbox")).toBeVisible();
  await field.press("Escape");
  await expect(drawer.getByRole("listbox")).toHaveCount(0);
  await expect(field).toBeFocused();
  await field.press("ArrowDown");
  await field.press("Enter");
  await expect(field).toHaveValue(model);
  await field.fill("custom-vector");
  await field.press("Escape");
  const enabled = drawer.getByRole("checkbox", { name: "启用向量服务" });
  const primary = drawer.getByRole("checkbox", { name: "设为全局默认" });
  const save = drawer.getByRole("button", { name: "保存向量服务" });
  await primary.press("Space");
  await save.press("Enter");
  await expect(add).toBeFocused();
  const list = page.getByRole("list", { name: "向量模型服务列表" });
  await expect(list.getByText("向量 · custom-vector")).toBeVisible();
  await expect(list.getByText("全局默认")).toBeVisible();
  const edit = list.getByRole("button", { name: "编辑向量服务 OpenRouter" });
  for (const message of ["1536 维 · 15 ms", "未提供兼容的向量接口", "实测 768 维", "鉴权失败", "限流", "向量测试失败"]) {
    await list.getByRole("button", { name: /测试连接/ }).press("Enter");
    await expect(list.getByRole("status")).toContainText(message);
  }
  await edit.press("Enter");
  await enabled.press("Space");
  await expect(primary).not.toBeChecked();
  await expect(primary).toBeDisabled();
  await save.press("Enter");
  await expect(list.getByText("已停用")).toBeVisible();
  await expect(list.getByRole("status")).toHaveCount(0);
  await edit.press("Enter");
  await enabled.press("Space");
  await primary.press("Space");
  await drawer.getByRole("textbox", { name: "API Base URL" }).fill("https://new.example/v1");
  await save.press("Enter");
  await expect(drawer.getByRole("alert")).toBeFocused();
  await drawer.getByRole("checkbox", { name: "清空已保存的凭据" }).press("Space");
  await save.press("Enter");
  await expect(edit).toBeFocused();
  await expect(list.getByText("凭据未配置")).toBeVisible();
  await expect(list.getByText("全局默认")).toBeVisible();
  await edit.press("Enter");
  await drawer.getByRole("textbox", { name: "名称" }).fill("未保存");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "继续编辑" })).toBeFocused();
  await page.getByRole("button", { name: "放弃修改" }).press("Enter");
  await expect(edit).toBeFocused();
  await list.getByRole("button", { name: "删除向量服务 OpenRouter" }).press("Enter");
  const dialog = page.getByRole("dialog", { name: "删除向量模型服务" });
  await expect(dialog.getByRole("button", { name: "取消" })).toBeFocused();
  await expect(dialog).toContainText("历史用量和已有向量会保留");
  await dialog.getByRole("button", { name: "删除向量模型服务" }).press("Enter");
  await expect(add).toBeFocused();
  await expect(page.getByText("尚未配置向量服务")).toBeVisible();
});
