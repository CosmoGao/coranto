import AxeBuilder from "@axe-core/playwright";
import { createServer, type ServerResponse } from "node:http";
import { once } from "node:events";
import { expect, test as base } from "@playwright/test";
import { FIXTURE_USER } from "./fixtures/drift";

type Feed = { url: string; finish: () => void; cursor: () => string };
const test = base.extend<{ feed: Feed }>({
  feed: async ({ baseURL }, provideFeed) => {
    let stream: ServerResponse | undefined;
    let cursor = "";
    const server = createServer((req, res) => {
      res.setHeader("Access-Control-Allow-Origin", baseURL!);
      res.setHeader("Access-Control-Allow-Headers", "Last-Event-ID");
      if (req.method === "OPTIONS") { res.writeHead(204).end(); return; }
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-store" });
      stream = res;
      cursor = String(req.headers["last-event-id"] ?? "");
      if (cursor) { res.write("event: heartbeat\ndata: {}\n\n"); return; }
      const device = req.url === "/codex";
      res.end('retry: 100\nid: 1\nevent: status\ndata: {"status":"active"}\n\nid: 2\nevent: output\ndata: {"text":"请打开授权链接。"}\n\nid: 3\nevent: auth_prompt\ndata: ' +
        JSON.stringify({ url: "https://example.org/authorize", device_code: device ? "ABCD-EFGH" : undefined }) + "\n\n");
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const address = server.address();
    if (!address || typeof address === "string") throw new Error("无法启动 SSE 夹具");
    try {
      await provideFeed({ url: "http://127.0.0.1:" + address.port, cursor: () => cursor,
        finish: () => stream?.end('id: 4\nevent: status\ndata: {"status":"authenticated"}\n\n') });
    } finally { server.closeAllConnections(); await new Promise<void>((resolve) => server.close(() => resolve())); }
  },
});

for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]]) {
  for (const theme of ["light", "dark"] as const) {
    test(`网页登录 · ${width} × ${height} · ${theme}`, async ({ page, feed }, info) => {
      test.setTimeout(30000);
      let authenticated = false;

      let ended = false;
      const engine = width === 768 ? "codebuddy" : width === 1024 ? "agy" : "codex";
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.route("**/api/v1/**", (route) => {
        const req = route.request();
        const path = new URL(req.url()).pathname;
        let json: unknown = [];
        if (path.endsWith("/auth/me")) json = FIXTURE_USER;
        if (path.endsWith("/llm-providers")) json = [{ id: "native", name: "订阅模型", provider_type: "cli_native",
          cli_engine: engine, is_enabled: true, light_model: "fixture", reasoning_model: "fixture" }];
        if (path.endsWith("/status")) json = { installed: true, authenticated, version: "1.2.3" };
        if (path.endsWith("/sessions")) json = { session_id: "one" };
        if (path.endsWith("/one") && req.method() === "DELETE") ended = true;
        if (path.endsWith("/logout")) { authenticated = false; json = { installed: true, authenticated, version: "1.2.3" }; }
        if (path.endsWith("/test")) json = { latency_ms: 12, embedding_status: "not_configured" };
        if (path.endsWith("/input") || path.endsWith("/callback")) {
          const key = engine === "agy" ? "text" : "callback_url";
          expect(req.postDataJSON()[key]).toBe(engine === "agy" ? "fixture-code" : "http://localhost:12345/callback");
          authenticated = true; feed.finish();
          json = { ok: true, status_code: 200 };
        }
        if (path.endsWith("/events")) return route.continue({ url: feed.url + "/" + engine });
        return route.fulfill({ json });
      });
      await page.goto("/admin?tab=llm-providers");
      const open = page.getByRole("button", { name: "网页连接登录" });
      await open.focus(); await page.keyboard.press("Enter");
      const drawer = page.getByRole("dialog");
      await drawer.getByRole("button", { name: "开始登录" }).focus(); await page.keyboard.press("Enter");
      await expect(drawer.getByRole("link", { name: /厂商授权页/ })).toBeVisible();
      await expect(drawer.getByRole("log")).toContainText("请打开授权链接");
      await expect(page.getByRole("heading", { level: 1, includeHidden: true })).toHaveCount(1);
      await expect(drawer).toHaveAccessibleName("网页连接登录");
      await page.keyboard.press("Tab");
      expect(await drawer.evaluate(el => el.contains(document.activeElement))).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      expect(await drawer.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      const results = await new AxeBuilder({ page }).include('[role="dialog"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(results.violations.map((v) => v.id)).toEqual([]);
      await expect.poll(feed.cursor).toBe("3");
      await expect(drawer.getByText(/连接中断/)).toHaveCount(0);
      await page.screenshot({ path: info.outputPath("cli-login.png") });
      if (width === 320) {
        await page.emulateMedia({ forcedColors: "active" });
        await drawer.getByRole("link").focus();
        await expect(drawer.getByRole("link")).toBeFocused();
        await page.emulateMedia({ forcedColors: "none" });
      }
      if (engine === "codex") { await expect(drawer.getByText("ABCD-EFGH")).toBeVisible(); authenticated = true; feed.finish(); }
      else {
        const input = drawer.getByLabel(engine === "agy" ? "粘贴授权码" : "粘贴完整回调地址");
        await input.fill(engine === "agy" ? "fixture-code" : "http://localhost:12345/callback");
        await input.press("Enter");
      }
      await drawer.getByRole("button", { name: "执行原生 CLI 探针测试" }).click();
      await expect(drawer.getByText("聊天模型连接成功 · 12 ms")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("button", { name: "注销凭据" })).toBeFocused();
      expect(ended).toBeTruthy();
      await page.keyboard.press("Enter");
      await expect(page.getByRole("button", { name: "取消" })).toBeFocused();
      await page.getByRole("button", { name: "确认注销" }).click();
      await expect(open).toBeFocused();
      await expect(page.getByText("未登录", { exact: true })).toBeVisible();
    });
  }
}

test("未登录时可确认清理残留凭据", async ({ page }) => {
  let cleanups = 0;
  const status = { installed: true, authenticated: false, version: "1.2.3" };
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown = [];
    if (path.endsWith("/auth/me")) json = FIXTURE_USER;
    if (path.endsWith("/llm-providers")) json = [{ id: "native", name: "本地订阅", provider_type: "cli_native",
      cli_engine: "codex", is_enabled: true, light_model: "fixture", reasoning_model: "fixture" }];
    if (path.endsWith("/status")) json = status;
    if (path.endsWith("/cli-auth/logout") && route.request().method() === "POST") {
      cleanups++;
      json = status;
    }
    return route.fulfill({ json });
  });
  await page.goto("/admin?tab=llm-providers");
  await expect(page.getByText("未登录", { exact: true })).toBeVisible();
  const cleanup = page.getByRole("button", { name: "注销凭据" });
  const dialog = page.getByRole("dialog", { name: "注销凭据？" });
  await cleanup.focus();
  for (const key of ["Escape", "Enter"]) {
    await page.keyboard.press("Enter");
    await expect(dialog.getByRole("button", { name: "取消" })).toBeFocused();
    await page.keyboard.press(key);
    await expect(dialog).toHaveCount(0);
    await expect(cleanup).toBeFocused();
    expect(cleanups).toBe(0);
  }
  await page.keyboard.press("Enter");
  await dialog.getByRole("button", { name: "确认注销" }).click();
  await expect(dialog).toHaveCount(0);
  expect(cleanups).toBe(1);
  await expect(page.getByRole("button", { name: "网页连接登录" })).toBeFocused();
});
