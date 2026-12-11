import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { FIXTURE_USER } from "./fixtures/drift";

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`原生 CLI 配置 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      let saved: Record<string, unknown> | undefined;
      let authenticated = false;
      let confirmed = false;
      let attempt = 0;
      let requests = 0;
      let failCatalog = false;
      let revoked = false;
      let rejectedByRunner = false;
      const pending = { id: "native", name: "待配置", base_url: "", provider_type: "cli_native",
        cli_engine: "codex", light_model: "", reasoning_model: "", is_enabled: false };
      let reserved = false;
      const retry = width === 1440 && theme === "light";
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
          expect(req.method()).toBe("GET");
          json = [{ id: "vectors", name: "向量服务", provider_type: "openai_compatible",
            embedding_model: "fixture-vector", is_enabled: true },
            ...(retry ? [{ ...pending, id: "other", name: "另一订阅", light_model: "other-fast", reasoning_model: "other-deep" }] : []),
            ...(saved ? [{ ...pending, ...saved, embedding_provider_name: "向量服务" }] : reserved ? [pending] : [])];
        }
        if (path.endsWith("/codex-setup")) {
          expect(reserved).toBe(false);
          reserved = true;
          json = pending;
        }
        if (path.endsWith("/cli-auth/status")) {
          if (path.endsWith("/other/cli-auth/status")) {
            return route.fulfill({ json: { installed: true, authenticated: true, version: "1.2.3" } });
          }
          confirmed = authenticated && !rejectedByRunner;
          json = { installed: true, authenticated: confirmed, version: "1.2.3" };
        }
        if (path.endsWith("/sessions")) {
          if (authenticated && !rejectedByRunner) return route.fulfill({ status: 409, json: {} });
          json = { session_id: String(++attempt) };
        }
        if (path.endsWith("/events")) {
          const status = retry && attempt === 1 ? "active" : retry && attempt === 2 ? "failed" : "authenticated";
          authenticated = status === "authenticated";
          if (authenticated) revoked = rejectedByRunner = false;
          return route.fulfill({ contentType: "text/event-stream", body: `event: status\ndata: ${JSON.stringify({ status })}\n\n` });
        }
        if (path.endsWith("/models")) {
          expect(confirmed).toBe(true);
          expect(req.postDataJSON()).toEqual({ provider_type: "cli_native", cli_engine: "codex", provider_id: "native" });
          requests++;
          if (revoked) {
            // 厂商拒绝凭据时，本地 CLI 的登录记录仍然存在。
            expect(authenticated).toBe(true);
            rejectedByRunner = true;
            return route.fulfill({ status: 401, json: { error: { code: "CLI_AUTH_REQUIRED", message: "请先登录。" } } });
          }
          if (failCatalog) return route.fulfill({ status: 502, json: {} });
          json = { models: requests === 1 ? ["fixture-light", "fixture-reasoning"] : ["fixture-light", "fixture-new"] };
        }
        if (path.endsWith("/native") && req.method() === "PATCH") {
          saved = req.postDataJSON();
          json = { ...saved, id: "native" };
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
      await expect(dialog.getByRole("textbox", { name: "轻量模型", exact: true })).toHaveCount(0);
      await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveCount(0);
      await dialog.getByRole("button", { name: "网页连接登录" }).click();
      const login = page.getByRole("dialog", { name: "网页连接登录" });
      const start = login.getByRole("button", { name: "开始登录" });
      expect(requests).toBe(0);
      if (retry) {
        await start.click();
        await login.getByRole("button", { name: "结束并关闭" }).click();
        await dialog.getByRole("button", { name: "网页连接登录" }).click();
        await start.click();
        await expect(login.getByText("登录未完成，请重新连接。")).toBeVisible();
        expect(requests).toBe(0);
      }
      await start.click();
      await expect(login).toHaveCount(0);
      await expect(dialog.getByRole("textbox", { name: "名称", exact: true })).toBeFocused();
      await dialog.getByRole("textbox", { name: "名称", exact: true }).fill("本地 CLI");
      await dialog.getByRole("button", { name: "显示轻量模型候选" }).click();
      await expect(dialog.getByRole("option")).toHaveText(["fixture-light", "fixture-reasoning"]);
      await dialog.getByRole("option", { name: "fixture-light" }).click();
      await dialog.getByRole("button", { name: "显示推理模型候选" }).click();
      await dialog.getByRole("option", { name: "fixture-reasoning" }).click();
      if (retry) {
        failCatalog = true;
        await dialog.getByRole("button", { name: "刷新模型列表" }).click();
        await expect(dialog.getByText(/可重试或手工输入/)).toBeVisible();
        await dialog.getByRole("textbox", { name: "推理模型", exact: true }).fill("manual-model");
        failCatalog = false;
        await dialog.getByRole("button", { name: "刷新模型列表" }).click();
        await expect(dialog.getByRole("combobox", { name: "推理模型", exact: true })).toHaveValue("manual-model");
        await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("fixture-light");
        await dialog.getByRole("button", { name: "显示推理模型候选" }).click();
        await expect(dialog.getByRole("option")).toHaveText(["fixture-light", "fixture-new"]);
        await dialog.getByRole("option", { name: "fixture-new" }).click();
      }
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
      const edit = row.getByRole("button", { name: "编辑 本地 CLI" });
      await edit.click();
      await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("fixture-light");
      await expect(dialog.getByRole("combobox", { name: "推理模型", exact: true })).toHaveValue(retry ? "fixture-new" : "fixture-reasoning");
      await dialog.getByRole("button", { name: "取消" }).click();
      await row.getByRole("button", { name: "测试连接" }).click();
      await expect(row.getByText("向量模型可用 · 24 ms")).toBeVisible();
      if (retry) {
        const other = page.getByRole("listitem").filter({ hasText: "另一订阅" });
        await expect(row.getByText("已登录", { exact: true })).toBeVisible();
        revoked = true;
        await edit.click();
        await expect(dialog.getByText(/请重新登录 Codex/)).toBeVisible();
        await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveCount(0);
        await dialog.getByRole("button", { name: "取消" }).click();
        await expect(row.getByText("未登录", { exact: true })).toBeVisible();
        await expect(row.getByRole("button", { name: "网页连接登录" })).toBeEnabled();
        await expect(other.getByText("已登录", { exact: true })).toBeVisible();
        await expect(other.getByRole("button", { name: "网页连接登录" })).toBeDisabled();
        await edit.click();
        await expect(dialog.getByText(/请重新登录 Codex/)).toBeVisible();
        const before = requests;
        await dialog.getByRole("button", { name: "网页连接登录" }).click();
        await start.click();
        await expect(login).toHaveCount(0);
        await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("fixture-light");
        expect(requests).toBe(before + 1);
        await dialog.getByRole("button", { name: "保存模型服务" }).click();
        await row.getByRole("button", { name: "测试连接" }).click();
        await expect(row.getByText("向量模型可用 · 24 ms")).toBeVisible();
        await expect(row.getByText("已登录", { exact: true })).toBeVisible();
        await expect(row.getByRole("button", { name: "网页连接登录" })).toBeDisabled();
      }
    });
  }
}
