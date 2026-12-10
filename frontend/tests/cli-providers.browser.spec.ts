import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { FIXTURE_USER } from "./fixtures/drift";

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`原生 CLI 配置 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      let saved: Record<string, unknown> | undefined;
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.route("**/api/v1/**", (route) => {
        const req = route.request();
        const path = new URL(req.url()).pathname;
        let json: unknown = [];
        if (path.endsWith("/auth/me")) json = FIXTURE_USER;
        if (path.endsWith("/system-settings")) json = { auto_enrich_enabled: false };
        if (path.endsWith("/capabilities")) json = { enabled: true, healthy: true, engines: [
          { engine: "codex", installed: true, version: "1.2.3" },
        ] };
        if (path.endsWith("/llm-providers")) {
          if (req.method() === "POST") saved = req.postDataJSON();
          json = [{ id: "vectors", name: "向量服务", provider_type: "openai_compatible",
            embedding_model: "fixture-vector", is_enabled: true },
            ...(saved ? [{ ...saved, id: "native", embedding_provider_name: "向量服务" }] : [])];
        }
        if (path.endsWith("/test")) json = { ok: true, latency_ms: 12, embedding_status: "ok", embedding_latency_ms: 24 };
        return route.fulfill({ json });
      });
      await page.goto("/admin?tab=llm-providers");
      const add = page.getByRole("button", { name: "新建模型服务" });
      await add.focus();
      await page.keyboard.press("Enter");
      const dialog = page.getByRole("dialog");
      const transport = dialog.getByRole("combobox", { name: "接入类型" });
      await transport.focus();
      await page.keyboard.press("Enter");
      await expect(page.getByRole("option", { name: "OpenAI 兼容 HTTP" })).toBeFocused();
      await page.keyboard.press("ArrowDown");
      await expect(page.getByRole("option", { name: "原生 CLI 订阅直调" })).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(dialog.getByText(/已安装 · 1.2.3/)).toBeVisible();
      await expect(dialog.getByLabel("API Key", { exact: true })).toHaveCount(0);
      await dialog.getByRole("textbox", { name: "名称", exact: true }).fill("本地 CLI");
      await dialog.getByRole("textbox", { name: "轻量模型", exact: true }).fill("fixture-light");
      await dialog.getByRole("textbox", { name: "推理模型", exact: true }).fill("fixture-reasoning");
      await dialog.getByRole("combobox", { name: "独立向量服务" }).click();
      await page.getByRole("option", { name: "向量服务" }).click();
      await dialog.getByRole("spinbutton", { name: /每日调用上限/ }).fill("12");
      expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      const { violations } = await new AxeBuilder({ page }).include('[role="dialog"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(violations.map((v) => v.id)).toEqual([]);
      await page.screenshot({ path: info.outputPath("cli-editor.png") });
      const save = dialog.getByRole("button", { name: "保存模型服务" });
      await save.focus();
      await page.keyboard.press("Enter");
      await expect(add).toBeFocused();
      expect(saved).toMatchObject({ provider_type: "cli_native", cli_engine: "codex",
        embedding_provider_id: "vectors", cli_config: { max_concurrency: 1, timeout_seconds: 180, daily_call_limit: 12 } });
      expect(saved).not.toHaveProperty("base_url");
      expect(saved).not.toHaveProperty("api_key");
      const row = page.getByRole("listitem").filter({ hasText: "本地 CLI" });
      await expect(row.getByText("向量 · 向量服务")).toBeVisible();
      await row.getByRole("button", { name: "测试连接" }).click();
      await expect(row.getByText("向量模型可用 · 24 ms")).toBeVisible();
    });
  }
}
