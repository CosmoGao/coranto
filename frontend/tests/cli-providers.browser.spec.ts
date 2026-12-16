import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { FIXTURE_USER } from "./fixtures/drift";

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`原生 CLI 配置 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      const engine = width === 1024 ? "agy" : width === 768 ? "codebuddy" : width === 390 ? "grok_build" : "codex";
      const label = { codex: "OpenAI Codex", agy: "Google Antigravity (agy)", codebuddy: "腾讯 CodeBuddy", grok_build: "xAI Grok Build" }[engine];
      let saved: Record<string, unknown> | undefined;
      let authenticated = false;
      let confirmed = false;
      let attempt = 0;
      let requests = 0;
      let failCatalog = false;
      let revoked = false;
      let rejectedByRunner = false;
      const pending = { id: "native", name: "待配置", base_url: "", provider_type: "cli_native",
        cli_engine: engine, light_model: "", reasoning_model: "", is_enabled: false };
      let reserved = false;
      const retry = width === 1440 && theme === "light";
      const pageErrors: string[] = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.route("**/api/v1/**", (route) => {
        const req = route.request();
        const path = new URL(req.url()).pathname;
        let json: unknown = [];
        if (path.endsWith("/auth/me")) json = FIXTURE_USER;
        if (path.endsWith("/system-settings")) json = { auto_enrich_enabled: false };
        if (path.endsWith("/capabilities")) json = { enabled: true, healthy: true, max_concurrency: 2, engines: [
          { engine, installed: true, version: "1.2.3" },
        ] };
        if (path.endsWith("/updates")) json = { enabled: true, healthy: true, engines: [{
          engine, current_version: "1.2.3", target_version: "1.2.3", update_available: false, check_error: null,
          upgrade: { status: "idle" },
        }] };
        if (path.endsWith("/llm-providers")) {
          expect(req.method()).toBe("GET");
          json = [
            ...(retry ? [{ ...pending, id: "other", name: "另一订阅", light_model: "other-fast", reasoning_model: "other-deep" }] : []),
            ...(saved ? [{ ...pending, ...saved }] : reserved ? [pending] : [])];
        }
        if (path.endsWith("/cli-setup")) {
          expect(req.postDataJSON()).toEqual({ cli_engine: engine });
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
          expect(req.postDataJSON()).toEqual({ provider_type: "cli_native", cli_engine: engine, provider_id: "native" });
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
          if (failCatalog) return route.fulfill({ status: 502, json: {
            error: { code: "CLI_EXECUTION_FAILED", message: "账号目录暂时不可用。" },
          } });
          if (revoked) {
            rejectedByRunner = true;
            return route.fulfill({ status: 401, json: {
              error: { code: "CLI_AUTH_REQUIRED", message: "请先登录。" },
            } });
          }
          saved = req.postDataJSON();
          json = { ...saved, id: "native" };
        }
        if (path.endsWith("/test")) json = { ok: true, latency_ms: 12 };
        return route.fulfill({ json });
      });
      await page.goto("/admin?tab=llm-providers");
      const runtimeCard = page.getByRole("region", { name: "原生 CLI 运行环境" });
      await expect(runtimeCard).toContainText("当前 Runner 全局并发上限：2");
      await expect(runtimeCard).toContainText("CORANTO_CLI_RUNNER_MAX_CONCURRENCY");
      const add = page.getByRole("button", { name: "新建对话模型服务" });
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
      if (engine !== "codex") {
        await dialog.getByRole("combobox", { name: "CLI 引擎" }).click();
        await page.getByRole("option", { name: label, exact: true }).click();
      }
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
      await expect(dialog.getByText(/向量/)).toHaveCount(0);
      const concurrency = dialog.getByRole("spinbutton", { name: "并发上限" });
      await expect(dialog.getByText(/当前 Runner 全局并发上限为 2/)).toBeVisible();
      await concurrency.fill("4");
      const concurrencyNotice = dialog.getByRole("status").filter({ hasText: "CORANTO_CLI_RUNNER_MAX_CONCURRENCY" });
      await expect(concurrencyNotice).toBeVisible();
      await expect(concurrency).not.toHaveAttribute("aria-invalid", "true");
      await expect(dialog.getByRole("button", { name: "保存对话模型服务" })).toBeEnabled();
      await dialog.getByRole("spinbutton", { name: /每日调用上限/ }).fill("12");
      expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      const { violations } = await new AxeBuilder({ page }).include('[role="dialog"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(violations.map((v) => v.id)).toEqual([]);
      await page.screenshot({ path: info.outputPath("cli-editor.png") });
      await concurrency.fill("1");
      await expect(concurrencyNotice).toHaveCount(0);
      const save = dialog.getByRole("button", { name: "保存对话模型服务" });
      if (retry) {
        failCatalog = true;
        await save.click();
        await expect(dialog.getByText("账号目录暂时不可用。")).toBeVisible();
        await expect(dialog.getByRole("textbox", { name: "名称", exact: true })).toHaveValue("本地 CLI");
        await expect(dialog.getByRole("combobox", { name: "推理模型", exact: true })).toHaveValue("fixture-new");
        failCatalog = false;
        revoked = true;
        await save.click();
        await expect(save).toHaveCount(0);
        await dialog.getByRole("button", { name: "网页连接登录" }).click();
        await start.click();
        await expect(login).toHaveCount(0);
        await expect(dialog.getByRole("combobox", { name: "推理模型", exact: true })).toHaveValue("fixture-new");
      }
      await save.focus();
      await page.keyboard.press("Enter");
      await expect(add).toBeFocused();
      expect(saved).toMatchObject({ provider_type: "cli_native", cli_engine: engine,
        cli_config: { max_concurrency: 1, timeout_seconds: 180, daily_call_limit: 12 } });
      expect(saved).not.toHaveProperty("base_url");
      expect(saved).not.toHaveProperty("api_key");
      const row = page.getByRole("listitem").filter({ hasText: "本地 CLI" });
      await expect(row.getByText(/向量/)).toHaveCount(0);
      expect(saved).not.toHaveProperty("embedding_provider_id");
      const edit = row.getByRole("button", { name: "编辑 本地 CLI" });
      await edit.click();
      await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("fixture-light");
      await expect(dialog.getByRole("combobox", { name: "推理模型", exact: true })).toHaveValue(retry ? "fixture-new" : "fixture-reasoning");
      await dialog.getByRole("button", { name: "取消" }).click();
      await row.getByRole("button", { name: "测试连接" }).click();
      await expect(row.getByText("聊天模型连接成功 · 12 ms")).toBeVisible();
      if (retry) {
        const other = page.getByRole("listitem").filter({ hasText: "另一订阅" });
        await expect(row.getByText("已登录", { exact: true })).toBeVisible();
        revoked = true;
        await edit.click();
        await expect(dialog.getByText(/请重新登录 OpenAI Codex/)).toBeVisible();
        await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveCount(0);
        await dialog.getByRole("button", { name: "取消" }).click();
        await expect(row.getByText("未登录", { exact: true })).toBeVisible();
        await expect(row.getByRole("button", { name: "网页连接登录" })).toBeEnabled();
        await expect(other.getByText("已登录", { exact: true })).toBeVisible();
        await expect(other.getByRole("button", { name: "网页连接登录" })).toBeDisabled();
        await edit.click();
        await expect(dialog.getByText(/请重新登录 OpenAI Codex/)).toBeVisible();
        const before = requests;
        await dialog.getByRole("button", { name: "网页连接登录" }).click();
        await start.click();
        await expect(login).toHaveCount(0);
        await expect(dialog.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("fixture-light");
        expect(requests).toBe(before + 1);
        await dialog.getByRole("button", { name: "保存对话模型服务" }).click();
        await row.getByRole("button", { name: "测试连接" }).click();
        await expect(row.getByText("聊天模型连接成功 · 12 ms")).toBeVisible();
        await expect(row.getByText("已登录", { exact: true })).toBeVisible();
        await expect(row.getByRole("button", { name: "网页连接登录" })).toBeDisabled();
      }
      expect(pageErrors).toEqual([]);
    });
  }
}

for (const [source, save] of [
  ["new", false], ["openai_compatible", false], ["cli_native", false],
  ["openai_compatible", true], ["cli_native", true],
] as const) {
  test((save ? "保存新登录并切回 HTTP · " : "更换接入类型和放弃临时登录 · ") + source, async ({ page }) => {
    const original = { id: "original", name: "原服务", provider_type: source, cli_engine: source === "cli_native" ? "codex" : null,
      base_url: source === "openai_compatible" ? "https://fixture.invalid/v1" : "", light_model: "old-light", reasoning_model: "old-deep", is_enabled: true };
    let stored = { ...original };
    let patches = 0;
    const draft = { id: "draft", name: "待配置", provider_type: "cli_native", cli_engine: "agy", light_model: "", reasoning_model: "" };
    let pending = false, authenticated = false, modelCalls = 0, cleanupCalls = 0;
    const editing = source !== "new";
    await page.route("**/api/v1/**", (route) => {
      const req = route.request();
      const url = new URL(req.url());
      const path = url.pathname;
      if (path.endsWith("/auth/me")) return route.fulfill({ json: FIXTURE_USER });
      if (path.endsWith("/llm-providers")) return route.fulfill({ json: [...(editing ? [stored] : []), ...(pending ? [draft] : [])] });
      if (path.endsWith("/capabilities")) return route.fulfill({ json: { enabled: true, healthy: true, engines: [] } });
      if (path.endsWith("/system-settings")) return route.fulfill({ json: { auto_enrich_enabled: true } });
      if (path.endsWith("/cli-setup")) {
        expect(editing).toBe(false); pending = true;
        return route.fulfill({ json: draft });
      }
      if (path.endsWith("/staging")) {
        expect(editing).toBe(true);
        expect(req.postDataJSON()).toEqual({ cli_engine: "agy" });
        return route.fulfill({ json: { staging_id: "temp", provider_id: original.id, cli_engine: "agy" } });
      }
      if (path.endsWith("/cli-auth/status")) {
        const live = editing && !url.searchParams.has("staging_id");
        return route.fulfill({ json: { authenticated: live || authenticated, installed: true } });
      }
      if (path.endsWith("/models")) {
        const body = req.postDataJSON();
        if (body.cli_engine === "agy" && !patches) {
          expect(authenticated).toBe(true);
          expect(body.provider_id).toBe(editing ? original.id : draft.id);
          expect(body.staging_id).toBe(editing ? "temp" : undefined);
          modelCalls++;
        }
        return route.fulfill({ json: { models: ["account-model"] } });
      }
      if (path.endsWith("/sessions") || path.includes("/sessions/")) {
        expect(url.searchParams.get("staging_id")).toBe(editing ? "temp" : null);
        if (path.endsWith("/events")) {
          authenticated = true;
          return route.fulfill({ contentType: "text/event-stream", body: 'event: status\ndata: {"status":"authenticated"}\n\n' });
        }
        return route.fulfill({ json: { session_id: "session" } });
      }
      if (req.method() === "PATCH") {
        expect(path.endsWith("/original")).toBe(true);
        const body = req.postDataJSON();
        if (!patches++) {
          expect(body).toMatchObject({ cli_staging_id: "temp", cli_engine: "agy", light_model: "account-model" });
          expect(authenticated).toBe(true);
        } else {
          expect(body.provider_type).toBe("openai_compatible");
          expect(body).not.toHaveProperty("cli_staging_id");
        }
        stored = { ...stored, ...body, cli_engine: body.cli_engine ?? null, base_url: body.base_url ?? "" };
        if (source === "cli_native" && patches === 2) return route.fulfill({ status: 502,
          json: { error: { code: "CLI_HANDOFF_PENDING", message: "模型服务配置已保存，凭据清理待重试。" } } });
        return route.fulfill({ json: stored });
      }
      if (req.method() === "DELETE") {
        expect(path.endsWith(editing ? "/original/cli-auth/staging/temp" : "/draft")).toBe(true);
        if (!cleanupCalls++) return route.fulfill({ status: 502, json: { error: { message: "清理失败，请重试。" } } });
        pending = false;
        return route.fulfill({ status: 204 });
      }
      expect(req.method()).toBe("GET");
      return route.fulfill({ json: [] });
    });
    await page.goto("/admin?tab=llm-providers");
    await page.getByRole("button", { name: editing ? "编辑 原服务" : "新建对话模型服务" }).click();
    const editor = page.getByRole("dialog", { name: editing ? "编辑对话模型服务" : "新建对话模型服务" });
    if (source !== "cli_native") {
      await editor.getByRole("combobox", { name: "接入类型" }).click();
      await page.getByRole("option", { name: "原生 CLI 订阅直调" }).click();
    }
    const engines = editor.getByRole("combobox", { name: "CLI 引擎" });
    await engines.click();
    await page.getByRole("option", { name: "Google Antigravity (agy)" }).click();
    await expect(editor.getByRole("button", { name: "保存对话模型服务" })).toHaveCount(0);
    await editor.getByRole("button", { name: "网页连接登录" }).click();
    expect(modelCalls).toBe(0);
    await page.getByRole("button", { name: "开始登录" }).click();
    await expect(editor.getByRole("button", { name: "刷新模型列表" })).toBeVisible();
    expect(modelCalls).toBe(1);
    if (save) {
      for (const tier of ["轻量", "推理"]) {
        await editor.getByRole("button", { name: "显示" + tier + "模型候选" }).click();
        await editor.getByRole("option", { name: "account-model", exact: true }).click();
      }
      await editor.getByRole("button", { name: "保存对话模型服务" }).click();
      const row = page.getByRole("listitem").filter({ hasText: "原服务" });
      await expect(row.getByText("原生 CLI · agy")).toBeVisible();
      await expect(row.getByText("已登录", { exact: true })).toBeVisible();
      await row.getByRole("button", { name: "编辑 原服务" }).click();
      await expect(editor.getByRole("combobox", { name: "轻量模型", exact: true })).toHaveValue("account-model");
      await editor.getByRole("combobox", { name: "接入类型" }).click();
      await page.getByRole("option", { name: "OpenAI 兼容 HTTP" }).click();
      await editor.getByRole("textbox", { name: "API Base URL" }).fill("https://after.fixture.example/v1");
      for (const tier of ["轻量", "推理"]) await editor.getByRole("textbox", { name: tier + "模型", exact: true }).fill("http-model");
      await editor.getByRole("button", { name: "保存对话模型服务" }).click();
      await expect(row.getByText("https://after.fixture.example/v1")).toBeVisible();
      expect(patches).toBe(2);
      expect(cleanupCalls).toBe(0);
      return;
    }
    const changeBack = async () => {
      if (source === "cli_native") {
        await engines.click();
        await page.getByRole("option", { name: "OpenAI Codex" }).click();
      } else {
        await editor.getByRole("combobox", { name: "接入类型" }).click();
        await page.getByRole("option", { name: "OpenAI 兼容 HTTP" }).click();
      }
    };
    await changeBack();
    await expect(editor.getByText("清理失败，请重试。")).toBeVisible();
    await expect(engines).toHaveText(/Antigravity/);
    if (source === "openai_compatible") {
      await editor.getByRole("button", { name: "取消" }).click();
      await page.getByRole("button", { name: "放弃修改" }).click();
      await page.getByRole("button", { name: "编辑 原服务" }).click();
    } else if (source === "new") {
      await engines.click();
      await page.getByRole("option", { name: "xAI Grok Build" }).click();
      await expect(engines).toHaveText(/Grok Build/);
      await expect(editor.getByRole("button", { name: "保存对话模型服务" })).toHaveCount(0);
      expect(pending).toBe(false);
      await changeBack();
    } else await changeBack();
    const light = editor.getByRole(source === "cli_native" ? "combobox" : "textbox", { name: "轻量模型", exact: true });
    await expect(light).toHaveValue(editing ? "old-light" : "");
    expect(cleanupCalls).toBe(2);
  });
}

test("保存时临时登录过期后，重新绑定后能选模并保存", async ({ page }) => {
  const original = {
    id: "original", name: "原服务", provider_type: "openai_compatible", cli_engine: null,
    base_url: "https://fixture.invalid/v1", light_model: "old", reasoning_model: "old", is_enabled: true,
  };
  let expired = false, authenticated = false, created = 0;
  let saved: Record<string, unknown> | undefined;
  const sessionTargets: string[] = [];
  const rejection = { status: 401, json: { error: { code: "CLI_AUTH_REQUIRED", message: "临时登录已过期，请重新连接。" } } };
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const sid = url.searchParams.get("staging_id");
    if (path.endsWith("/auth/me")) return route.fulfill({ json: FIXTURE_USER });
    if (path.endsWith("/llm-providers")) return route.fulfill({ json: [{ ...original, ...saved }] });
    if (path.endsWith("/capabilities")) return route.fulfill({ json: { enabled: true, healthy: true, engines: [] } });
    if (path.endsWith("/system-settings")) return route.fulfill({ json: { auto_enrich_enabled: true } });
    if (path.endsWith("/staging")) {
      authenticated = false;
      return route.fulfill({ json: { staging_id: String(++created), provider_id: original.id, cli_engine: "codex" } });
    }
    if (path.endsWith("/sessions")) sessionTargets.push(sid ?? "");
    if (expired && sid === "1") return route.fulfill(rejection);
    if (path.endsWith("/status")) return route.fulfill({ json: { authenticated, installed: true } });
    if (path.endsWith("/sessions")) return route.fulfill({ json: { session_id: "session" } });
    if (path.endsWith("/events")) {
      authenticated = true;
      return route.fulfill({ contentType: "text/event-stream", body: 'event: status\ndata: {"status":"authenticated"}\n\n' });
    }
    if (path.endsWith("/models")) {
      expect(authenticated).toBe(true);
      const binding = route.request().postDataJSON().staging_id;
      return route.fulfill({ json: { models: [binding === "2" ? "renewed-model" : "account-model"] } });
    }
    if (route.request().method() === "PATCH") {
      const body = route.request().postDataJSON();
      if (body.cli_staging_id === "1") {
        expired = true;
        return route.fulfill(rejection);
      }
      expect(body).toMatchObject({ cli_staging_id: "2", light_model: "renewed-model" });
      saved = body;
      return route.fulfill({ json: { ...original, ...body } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto("/admin?tab=llm-providers");
  await page.getByRole("button", { name: "编辑 原服务" }).click();
  const editor = page.getByRole("dialog", { name: "编辑对话模型服务" });
  await editor.getByRole("combobox", { name: "接入类型" }).click();
  await page.getByRole("option", { name: "原生 CLI 订阅直调" }).click();
  async function login() {
    await editor.getByRole("button", { name: "网页连接登录" }).click();
    await page.getByRole("button", { name: "开始登录" }).click();
  }
  await login();
  for (const tier of ["轻量", "推理"]) {
    await editor.getByRole("button", { name: "显示" + tier + "模型候选" }).click();
    await editor.getByRole("option", { name: "account-model", exact: true }).click();
  }
  await editor.getByRole("button", { name: "保存对话模型服务" }).click();
  await login();
  await expect.poll(() => sessionTargets.length).toBe(2);
  expect(sessionTargets[1]).not.toBe(sessionTargets[0]);
  await expect(editor.getByRole("button", { name: "刷新模型列表" })).toBeVisible();
  await editor.getByRole("button", { name: "显示轻量模型候选" }).click();
  await editor.getByRole("option", { name: "renewed-model", exact: true }).click();
  await editor.getByRole("button", { name: "保存对话模型服务" }).click();
  await expect(editor).toHaveCount(0);
  await expect(page.getByText("轻量 · renewed-model")).toBeVisible();
});

for (const [width, height] of [[1440, 900], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`已有并发 8 配置回显、非阻断提示保存与旧版降级 · ${width} × ${height} · ${theme}`, async ({ page }) => {
      let runnerMax: number | null | undefined = 2;
      let stored = {
        id: "existing", name: "高并发订阅", provider_type: "cli_native", cli_engine: "codex",
        base_url: "", light_model: "fixture-light", reasoning_model: "fixture-reasoning",
        is_enabled: true, is_default: false,
        cli_config: { max_concurrency: 8, timeout_seconds: 180, daily_call_limit: null },
      };
      const patches: Record<string, unknown>[] = [];
      const consoleErrors: string[] = [];
      page.on("pageerror", (error) => consoleErrors.push(error.message));
      page.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.route("**/api/v1/**", (route) => {
        const req = route.request();
        const path = new URL(req.url()).pathname;
        if (path.endsWith("/auth/me")) return route.fulfill({ json: FIXTURE_USER });
        if (path.endsWith("/system-settings")) return route.fulfill({ json: { auto_enrich_enabled: true } });
        if (path.endsWith("/capabilities")) {
          const payload: Record<string, unknown> = {
            enabled: true, healthy: true,
            engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
          };
          if (runnerMax !== undefined) payload.max_concurrency = runnerMax;
          return route.fulfill({ json: payload });
        }
        if (path.endsWith("/updates")) {
          return route.fulfill({ json: {
            healthy: true,
            engines: [{
              engine: "codex", current_version: "1.2.3", target_version: "1.2.3",
              update_available: false, check_error: null, upgrade: { status: "idle" },
            }],
          } });
        }
        if (path.endsWith("/llm-providers")) return route.fulfill({ json: [stored] });
        if (path.endsWith("/cli-auth/status")) return route.fulfill({ json: { installed: true, authenticated: true, version: "1.2.3" } });
        if (path.endsWith("/models")) return route.fulfill({ json: { models: ["fixture-light", "fixture-reasoning"] } });
        if (req.method() === "PATCH" && path.endsWith("/existing")) {
          const body = req.postDataJSON();
          patches.push(body);
          stored = { ...stored, ...body };
          return route.fulfill({ json: stored });
        }
        return route.fulfill({ json: [] });
      });

      await page.goto("/admin?tab=llm-providers");
      const card = page.getByRole("region", { name: "原生 CLI 运行环境" });
      await expect(card).toContainText("当前 Runner 全局并发上限：2");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);

      await page.getByRole("button", { name: "编辑 高并发订阅" }).click();
      const dialog = page.getByRole("dialog", { name: "编辑对话模型服务" });
      const input = dialog.getByRole("spinbutton", { name: "并发上限" });
      await expect(input).toHaveValue("8");
      const notice = dialog.getByRole("status").filter({ hasText: "CORANTO_CLI_RUNNER_MAX_CONCURRENCY" });
      await expect(notice).toBeVisible();
      await expect(input).not.toHaveAttribute("aria-invalid", "true");
      expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      expect((await new AxeBuilder({ page }).include('[role="dialog"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.map((v) => v.id)).toEqual([]);

      await dialog.getByRole("button", { name: "保存对话模型服务" }).click();
      await expect(dialog).toHaveCount(0);
      expect(patches[0]).toMatchObject({ cli_config: { max_concurrency: 8 } });

      await page.getByRole("button", { name: "编辑 高并发订阅" }).click();
      await input.fill("2");
      await expect(notice).toHaveCount(0);
      await dialog.getByRole("button", { name: "保存对话模型服务" }).click();
      await expect(dialog).toHaveCount(0);
      expect(patches[1]).toMatchObject({ cli_config: { max_concurrency: 2 } });

      // 旧版 Runner 响应缺少 max_concurrency 字段时优雅隐藏且无控制台报错。
      runnerMax = undefined;
      await page.reload();
      await expect(card).toContainText("已是最新");
      await expect(card).not.toContainText("当前 Runner 全局并发上限");
      expect(await card.textContent()).not.toMatch(/undefined|NaN/);
      await page.getByRole("button", { name: "编辑 高并发订阅" }).click();
      await expect(dialog.getByText("单服务范围 1–8；实际执行并发同时受 Runner 全局并发上限约束。")).toBeVisible();
      await expect(dialog.getByRole("status").filter({ hasText: "CORANTO_CLI_RUNNER_MAX_CONCURRENCY" })).toHaveCount(0);
      expect(consoleErrors).toEqual([]);
    });
  }
}

for (const [width, height] of [[1440, 900], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`原生 CLI 状态语义分级、重试加载态与超时恢复 · ${width} × ${height} · ${theme}`, async ({ page }, info) => {
      let runnerTimeout = false;
      let capabilityCalls = 0;
      let busyRecovered = false;
      let timeoutRecovered = false;
      let unavailableRecovered = false;
      let releaseBusyRetry: (() => void) | null = null;
      const busyRetryStarted = new Promise<void>((resolve) => {
        releaseBusyRetry = resolve;
      });
      let busyRetryGate: Promise<void> | null = null;
      let resolveBusyRetryGate: (() => void) | null = null;

      const providers = [
        {
          id: "p-busy", name: "繁忙订阅", provider_type: "cli_native", cli_engine: "codex",
          base_url: "", light_model: "m-fast", reasoning_model: "m-deep", is_enabled: true, is_default: true,
          cli_config: { max_concurrency: 2, timeout_seconds: 180, daily_call_limit: null },
        },
        {
          id: "p-timeout", name: "超时订阅", provider_type: "cli_native", cli_engine: "agy",
          base_url: "", light_model: "m-fast", reasoning_model: "m-deep", is_enabled: true, is_default: false,
          cli_config: { max_concurrency: 1, timeout_seconds: 180, daily_call_limit: null },
        },
        {
          id: "p-failed", name: "失败订阅", provider_type: "cli_native", cli_engine: "codebuddy",
          base_url: "", light_model: "m-fast", reasoning_model: "m-deep", is_enabled: true, is_default: false,
          cli_config: { max_concurrency: 1, timeout_seconds: 180, daily_call_limit: null },
        },
        {
          id: "p-unavail", name: "离线订阅", provider_type: "cli_native", cli_engine: "grok_build",
          base_url: "", light_model: "m-fast", reasoning_model: "m-deep", is_enabled: true, is_default: false,
          cli_config: { max_concurrency: 1, timeout_seconds: 180, daily_call_limit: null },
        },
        {
          id: "p-online", name: "在线订阅", provider_type: "cli_native", cli_engine: "codex",
          base_url: "", light_model: "m-fast", reasoning_model: "m-deep", is_enabled: true, is_default: false,
          cli_config: { max_concurrency: 2, timeout_seconds: 180, daily_call_limit: null },
        },
      ];

      const pageErrors: string[] = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.route("**/api/v1/**", async (route) => {
        const path = new URL(route.request().url()).pathname;
        if (path.endsWith("/auth/me")) return route.fulfill({ json: FIXTURE_USER });
        if (path.endsWith("/system-settings")) return route.fulfill({ json: { auto_enrich_enabled: true } });
        if (path.endsWith("/capabilities")) {
          capabilityCalls++;
          if (runnerTimeout) {
            return route.fulfill({
              json: { enabled: true, healthy: false, max_concurrency: null, code: "CLI_RUNNER_TIMEOUT", engines: [] },
            });
          }
          return route.fulfill({
            json: {
              enabled: true, healthy: true, max_concurrency: 4,
              engines: [
                { engine: "codex", installed: true, version: "1.2.4" },
                { engine: "agy", installed: true, version: "2.0.0" },
              ],
            },
          });
        }
        if (path.endsWith("/updates")) {
          if (runnerTimeout) {
            return route.fulfill({
              json: { enabled: true, healthy: false, code: "CLI_RUNNER_TIMEOUT", engines: [] },
            });
          }
          return route.fulfill({
            json: {
              enabled: true, healthy: true,
              engines: [{
                engine: "codex", current_version: "1.2.4", target_version: "1.2.4",
                update_available: false, check_error: null, upgrade: { status: "idle" },
              }],
            },
          });
        }
        if (path.endsWith("/llm-providers")) return route.fulfill({ json: providers });
        if (path.includes("/p-busy/cli-auth/status")) {
          if (busyRetryGate) {
            releaseBusyRetry?.();
            await busyRetryGate;
          }
          if (busyRecovered) {
            return route.fulfill({ json: { installed: true, version: "1.2.4", authenticated: true } });
          }
          return route.fulfill({
            status: 503,
            json: { error: { code: "CLI_RUNNER_BUSY", message: "CLI Runner 正忙，请稍后重试。" } },
          });
        }
        if (path.includes("/p-timeout/cli-auth/status")) {
          if (timeoutRecovered) {
            return route.fulfill({ json: { installed: true, version: "2.0.0", authenticated: false } });
          }
          return route.fulfill({
            status: 504,
            json: { error: { code: "CLI_RUNNER_TIMEOUT", message: "原生 CLI 调用超时。" } },
          });
        }
        if (path.includes("/p-failed/cli-auth/status")) {
          return route.fulfill({
            status: 502,
            json: { error: { code: "CLI_EXECUTION_FAILED", message: "原生 CLI 未能完成调用。" } },
          });
        }
        if (path.includes("/p-unavail/cli-auth/status")) {
          if (unavailableRecovered) {
            return route.fulfill({ json: { installed: true, version: "0.9.1", authenticated: true } });
          }
          return route.fulfill({
            status: 503,
            json: { error: { code: "CLI_RUNNER_UNAVAILABLE", message: "无法连接 CLI Runner，请检查内部服务配置。" } },
          });
        }
        if (path.includes("/p-online/cli-auth/status")) {
          return route.fulfill({ json: { installed: true, version: "1.2.4", authenticated: true } });
        }
        if (path.endsWith("/models")) {
          return route.fulfill({
            status: 503,
            json: { error: { code: "CLI_RUNNER_BUSY", message: "CLI Runner 正忙，请稍后重试。" } },
          });
        }
        return route.fulfill({ json: [] });
      });

      await page.goto("/admin?tab=llm-providers");
      const list = page.getByRole("list", { name: "对话模型服务列表" });
      const busyRow = list.getByRole("listitem").filter({ hasText: "繁忙订阅" });
      const timeoutRow = list.getByRole("listitem").filter({ hasText: "超时订阅" });
      const failedRow = list.getByRole("listitem").filter({ hasText: "失败订阅" });
      const unavailRow = list.getByRole("listitem").filter({ hasText: "离线订阅" });
      const onlineRow = list.getByRole("listitem").filter({ hasText: "在线订阅" });

      await expect(busyRow.getByText("Runner 正忙", { exact: true })).toBeVisible();
      await expect(busyRow.getByText("CLI Runner 正忙，请稍后重试。")).toBeVisible();
      await expect(busyRow.getByText("Runner 未连接", { exact: true })).toHaveCount(0);
      await expect(busyRow.getByRole("button", { name: "网页连接登录" })).toBeDisabled();
      await expect(busyRow.getByRole("button", { name: "注销凭据" })).toBeDisabled();

      await expect(timeoutRow.getByText("检测超时", { exact: true })).toBeVisible();
      await expect(timeoutRow.getByText("原生 CLI 调用超时。")).toBeVisible();
      await expect(timeoutRow.getByText("Runner 未连接", { exact: true })).toHaveCount(0);
      await expect(timeoutRow.getByRole("button", { name: "网页连接登录" })).toBeDisabled();
      await expect(timeoutRow.getByRole("button", { name: "注销凭据" })).toBeDisabled();

      await expect(failedRow.getByText("检测失败", { exact: true })).toBeVisible();
      await expect(failedRow.getByText("原生 CLI 未能完成调用。")).toBeVisible();
      await expect(failedRow.getByText("Runner 未连接", { exact: true })).toHaveCount(0);

      await expect(unavailRow.getByText("Runner 未连接", { exact: true })).toBeVisible();
      await expect(unavailRow.getByText("无法连接 CLI Runner，请检查内部服务配置。")).toBeVisible();

      await expect(onlineRow.getByText("已登录", { exact: true })).toBeVisible();
      await expect(onlineRow.getByText("codex 1.2.4", { exact: true })).toBeVisible();

      // 校验桌面与移动端视口无横向滚动条、状态列不溢出、触控/紧凑高度与 WCAG 2.1 AA 零违规。
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      const authOverflow = await list.evaluate((el) => {
        const listRect = el.getBoundingClientRect();
        return Array.from(el.querySelectorAll<HTMLElement>(".llm-provider-auth, .cli-connection-detail")).map((node) => ({
          scrollOverflow: node.scrollWidth - node.clientWidth,
          rightOverflow: node.getBoundingClientRect().right - listRect.right,
        }));
      });
      for (const metric of authOverflow) {
        expect(metric.scrollOverflow).toBeLessThanOrEqual(1);
        expect(metric.rightOverflow).toBeLessThanOrEqual(1);
      }
      const retryBox = await busyRow.getByRole("button", { name: "重新检测" }).boundingBox();
      expect(retryBox).not.toBeNull();
      expect(retryBox!.height).toBeGreaterThanOrEqual(width <= 767 ? 44 : 32);

      const axeMain = await new AxeBuilder({ page }).include("main")
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(axeMain.violations.map((v) => v.id)).toEqual([]);

      await list.scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath(`cli-status-matrix-${width}-${theme}.png`) });

      // 键盘触发「重新检测」呈现加载态并在恢复后切换为「已登录」与「未登录」。
      busyRetryGate = new Promise<void>((resolve) => { resolveBusyRetryGate = resolve; });
      busyRecovered = true;
      const busyRetryBtn = busyRow.getByRole("button", { name: "重新检测" });
      await busyRetryBtn.focus();
      await page.keyboard.press("Enter");
      await busyRetryStarted;
      const loadingBtn = busyRow.getByRole("button", { name: "正在检测…" });
      await expect(loadingBtn).toBeDisabled();
      await expect(loadingBtn).toHaveAttribute("aria-busy", "true");
      resolveBusyRetryGate!();
      busyRetryGate = null;
      await expect(busyRow.getByText("已登录", { exact: true })).toBeVisible();
      await expect(busyRow.getByText("codex 1.2.4", { exact: true })).toBeVisible();
      await expect(busyRow.getByRole("button", { name: "注销凭据" })).toBeEnabled();

      timeoutRecovered = true;
      await timeoutRow.getByRole("button", { name: "重新检测" }).click();
      await expect(timeoutRow.getByText("未登录", { exact: true })).toBeVisible();
      await expect(timeoutRow.getByRole("button", { name: "网页连接登录" })).toBeEnabled();
      await expect(timeoutRow.getByRole("button", { name: "注销凭据" })).toBeEnabled();

      const capsBefore = capabilityCalls;
      unavailableRecovered = true;
      await unavailRow.getByRole("button", { name: "重新检测" }).click();
      await expect(unavailRow.getByText("已登录", { exact: true })).toBeVisible();
      await expect.poll(() => capabilityCalls).toBeGreaterThan(capsBefore);

      // 满载推理场景下（/status 200 + /models 503）点击「编辑」仍正常展开配置表单。
      await onlineRow.getByRole("button", { name: "编辑 在线订阅" }).click();
      const editor = page.getByRole("dialog", { name: "编辑对话模型服务" });
      await expect(editor.getByText(/CLI Runner 正忙，请稍后重试。 可重试或手工输入模型 ID。/)).toBeVisible();
      await expect(editor.getByRole("textbox", { name: "轻量模型", exact: true })).toHaveValue("m-fast");
      expect(await editor.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      const axeDialog = await new AxeBuilder({ page }).include('[role="dialog"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(axeDialog.violations.map((v) => v.id)).toEqual([]);
      await editor.getByRole("button", { name: "取消" }).click();
      await expect(editor).toHaveCount(0);

      // Runner 级超时场景：运行环境卡片与列表行均展示超时语义，不误报「Runner 未连接」。
      runnerTimeout = true;
      await page.reload();
      const runtimeCard = page.getByRole("region", { name: "原生 CLI 运行环境" });
      await expect(runtimeCard.getByText("Runner 响应超时，请重新检测。")).toBeVisible();
      await expect(runtimeCard.getByText("无法连接 Runner，请重新检测。")).toHaveCount(0);
      await expect(onlineRow.getByText("检测超时", { exact: true })).toBeVisible();
      await expect(onlineRow.getByText("Runner 响应超时，请稍后重新检测。")).toBeVisible();
      await expect(onlineRow.getByText("Runner 未连接", { exact: true })).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      const axeTimeout = await new AxeBuilder({ page }).include("main")
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(axeTimeout.violations.map((v) => v.id)).toEqual([]);

      expect(pageErrors).toEqual([]);
    });
  }
}
