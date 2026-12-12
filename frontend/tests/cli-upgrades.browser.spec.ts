import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { FIXTURE_USER } from "./fixtures/drift";

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`运行环境升级 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      const engines = ["codex", "agy", "codebuddy", "grok_build"];
      let offline = false;
      let status = "idle";
      let attempts = 0;
      let polls = 0;
      let refreshes = 0;
      const version = () => status === "succeeded" ? "2.0.0" : "1.0.0";
      const job = () => ({ status, previous_version: "1.0.0", target_version: "2.0.0", current_version: version(),
        error_message: status === "failed" ? "安装包完整性校验失败，请重新下载。" : null });
      const rows = () => engines.map(engine => ({ engine, current_version: engine === "codex" ? version() : "2.0.0",
        target_version: "2.0.0", update_available: engine === "codex" && version() !== "2.0.0", check_error: null,
        upgrade: engine === "codex" ? job() : { status: "idle" } }));
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.route("**/api/v1/**", route => {
        const url = new URL(route.request().url());
        let json: unknown = [];
        if (url.pathname.endsWith("/auth/me")) json = FIXTURE_USER;
        if (url.pathname.endsWith("/system-settings")) json = { auto_enrich_enabled: true };
        if (url.pathname.endsWith("/capabilities")) json = { enabled: true, healthy: !offline, engines: [] };
        if (url.pathname.endsWith("/updates")) {
          if (url.searchParams.get("refresh") === "true") refreshes++;
          json = { enabled: true, healthy: !offline, engines: offline ? [] : rows() };
        }
        if (url.pathname.endsWith("/codex/upgrade")) {
          expect(route.request().method()).toBe("POST");
          attempts++;
          status = "running";
          return route.fulfill({ status: 202, json: job() });
        }
        if (url.pathname.endsWith("/upgrades")) {
          polls++;
          status = attempts === 1 ? "failed" : "succeeded";
          json = { healthy: true, engines: rows() };
        }
        if (url.pathname.endsWith("/llm-providers")) json = [{ id: "saved", name: "已保存的订阅", provider_type: "cli_native",
          cli_engine: "codex", light_model: "alpha", reasoning_model: "beta", is_enabled: true }];
        if (url.pathname.endsWith("/cli-auth/status")) json = { installed: true, version: version(), authenticated: true };
        return route.fulfill({ json });
      });
      await page.goto("/admin?tab=llm-providers");
      const card = page.getByRole("region", { name: "原生 CLI 运行环境" });
      const row = card.getByRole("group", { name: "OpenAI Codex" });
      await expect(row).toContainText("可升级");
      await expect(card.getByText("已是最新")).toHaveCount(3);
      await expect(card.getByRole("button", { name: /升级 CLI（腾讯/ })).toBeDisabled();
      const upgrade = row.getByRole("button", { name: "升级 CLI（OpenAI Codex）" });
      await upgrade.focus();
      await page.keyboard.press("Enter");
      await expect(row.getByRole("button")).toBeDisabled();
      await expect(row).toContainText("升级中");
      await expect(row).toContainText("安装包完整性校验失败");
      await row.getByRole("button", { name: "重试升级（OpenAI Codex）" }).click();
      await expect(row).toContainText("已从 1.0.0 升级至 2.0.0");
      await expect(page.getByText("codex 2.0.0", { exact: true })).toBeVisible();
      await expect(row.getByRole("button")).toBeDisabled();
      expect(attempts).toBe(2);
      expect(polls).toBe(2);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      expect((await new AxeBuilder({ page }).include('[aria-label="原生 CLI 运行环境"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map(v => v.id)).toEqual([]);
      await card.scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath("cli-runtime.png") });
      offline = true;
      await card.getByRole("button", { name: "检查更新" }).click();
      await expect(card.getByText("无法连接 Runner，请重新检测。")).toBeVisible();
      offline = false;
      await card.getByRole("button", { name: "重新检测" }).click();
      await expect(row).toContainText("升级成功");
      expect(refreshes).toBe(2);
    });
  }
}
