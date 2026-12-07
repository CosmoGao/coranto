import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import type { Role } from "../src/api/accounts";
import type { DriftAlert } from "../src/api/drift";
import type { ExtractorSpec, SpecVersion } from "../src/api/scraper";
import {
  ALERT_ID, FIXTURE_HEALTH, FIXTURE_SOURCE, FIXTURE_USER, NEW_SELECTOR, OPEN_ALERT, ORIGINAL_VERSION,
  PROPOSAL, SITE_URL, SOURCE_ID, TIME, TITLE,
} from "./fixtures/drift";

const SOURCE = "/sources/" + SOURCE_ID;
const DIAGNOSIS = "/sources?drift=" + SOURCE_ID;
const VIEWS = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 720]] as const;
const dialog = (page: Page) => page.getByRole("dialog", { name: "诊断与修复" });
const wallHealth = (page: Page) => page.getByRole("region", { name: "信息源健康" });
const name = "诊断与修复 " + TITLE;

function sandboxSpec(spec: ExtractorSpec): ExtractorSpec {
  return { ...spec, mode: "playwright_html", render: {
    wait_until: "domcontentloaded", wait_for_selector: "main article", extra_wait_ms: 0,
    timeout_ms: 15000, actions: [{ type: "scroll", times: 1, delay_ms: 250 }],
    xhr_url_pattern: null, detail_render: false,
  } };
}

async function installFixtures(router: Pick<BrowserContext, "route">, role: Role = "admin", ready = false, tier2 = false) {
  const original = tier2 ? { ...ORIGINAL_VERSION, spec_json: sandboxSpec(ORIGINAL_VERSION.spec_json) } : ORIGINAL_VERSION;
  const proposal = tier2 ? { ...PROPOSAL, proposed_spec: sandboxSpec(PROPOSAL.proposed_spec!) } : PROPOSAL;
  let alert: DriftAlert | null = ready ? proposal : OPEN_ALERT;
  let versions = [original];
  const controls = {
    applyConflict: false, healthError: false, rss: false,
    resetAlert: () => { alert = OPEN_ALERT; },
    waitDiagnosis: undefined as Promise<void> | undefined,
    apply: undefined as Record<string, unknown> | undefined,
  };
  function addVersion(origin: SpecVersion["origin"], parent: SpecVersion, spec: SpecVersion["spec_json"]) {
    const next: SpecVersion = {
      ...parent, version: versions[0].version + 1, is_active: true, origin, parent_version: parent.version,
      spec_json: spec,
    };
    versions = [next, ...versions.map((row) => ({ ...row, is_active: false }))];
    return next;
  }
  await router.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.slice("/api/v1".length);
    const json = (data: unknown, status = 200) => route.fulfill({ json: data, status });
    const drift_state = !alert ? "none" : alert.status === "proposal_ready" ? "repair_proposed" : "alerting";
    const source_type = controls.rss ? "rss" : tier2 ? "ai_sandbox" : "ai_declarative";
    const state = {
      source_type, drift_state, last_parse_rate: FIXTURE_HEALTH.last_parse_rate,
      health_status: alert ? "degraded" : "healthy", active_alert: alert,
    };
    if (path === "/auth/me") return json({ ...FIXTURE_USER, role });
    if (path === "/version") return json({ version: "fixture", commit: "fixture" });
    if (path === "/subscription-groups") return json([]);
    if (path === "/basket") return json({ items: [], total: 0 });
    if (path === "/sources") {
      const drift = url.searchParams.get("drift_only") === "true";
      const items = [
        ...(!drift || alert ? [{ ...FIXTURE_SOURCE, ...state }] : []),
        ...(!drift ? [{ ...FIXTURE_SOURCE, id: "fixture-healthy", title: "台站每日运行纪要",
          health_status: "healthy", active_alert: null, drift_state: "none" }] : []),
      ];
      return json({ items, total: items.length, page: 1, page_size: 20, has_next: false });
    }
    if (path === SOURCE + "/health") {
      if (controls.healthError) return json({ error: { code: "FIXTURE", message: "健康数据暂不可用。" } }, 502);
      return json({ ...FIXTURE_HEALTH, ...state, active_spec_version: versions[0].version,
        can_repair: role === "admin", drift_alert: alert });
    }
    if (path === SOURCE + "/drift/diagnose") {
      await controls.waitDiagnosis;
      alert = controls.rss ? {
        ...OPEN_ALERT, diagnosis_summary: "Feed 已下线，请在工作室检查站点页面。", studio_url: SITE_URL,
      } : { ...proposal, proposed_from_version: versions[0].version };
      return json(alert);
    }
    if (path === SOURCE + "/drift/apply") {
      controls.apply = req.postDataJSON();
      if (controls.applyConflict) {
        controls.applyConflict = false;
        addVersion("rollback", original, original.spec_json);
        return json({ error: { code: "CONFLICT", message: "告警或生效规范已变更，请刷新后重新诊断。" } }, 409);
      }
      const next = addVersion("ai_repaired", versions[0], proposal.proposed_spec!);
      alert = null;
      return json({ ...proposal, status: "resolved", applied_spec_version: next.version });
    }
    if (path === SOURCE + "/drift/dismiss") {
      alert = null;
      return json({ ...OPEN_ALERT, status: "dismissed" });
    }
    if (path === SOURCE + "/extractor-specs") return json(versions);
    if (path === SOURCE + "/extractor-specs/1/rollback") {
      return json(addVersion("rollback", original, original.spec_json));
    }
    if (path === "/wall/layout") return json({
      schema_version: 1, is_default: false,
      presentation: { refresh_interval_seconds: 30, show_clock: true, density: "comfortable" },
      widgets: [{ id: "health", type: "source_health", title: null, span: "narrow", visible: true,
        config: { limit: 6, unhealthy_only: false } }],
    });
    if (path === "/wall/source-health") return json([{
      ...state, source_id: SOURCE_ID, title: TITLE, last_success_at: TIME, consecutive_failures: 0,
      last_error_summary: null,
    }]);
    if (path === "/wall/overview") return json({
      ingested_24h: 3, high_importance_24h: 1, unread_total: 4, unhealthy_sources_count: 1,
      window_24h: { start: TIME, end: TIME }, definitions: {},
    });
    if (path === "/wall/columns") return json({ group_by: "source", columns: [] });
    if (path === "/wall/stream") return json({ items: [], next_since: null });
    if (path === "/wall/trending-tags") return json({ items: [] });
    return json({ error: { code: "FIXTURE", message: "未配置验收路由。" } }, 404);
  });
  return controls;
}

async function tabTo(page: Page, target: Locator, backwards = false) {
  for (let i = 0; i < 55; i++) {
    if (await target.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press(backwards ? "Shift+Tab" : "Tab");
  }
  await expect(target).toBeFocused();
}

async function layout(page: Page) {
  const geometry = await page.evaluate(() => {
    const region = document.querySelector<HTMLElement>(".drift-body") ?? document.querySelector<HTMLElement>("main")!;
    return { page: document.documentElement.scrollWidth, width: innerWidth,
      content: region.scrollWidth, available: region.clientWidth, bodyTop: document.scrollingElement!.scrollTop };
  });
  expect(geometry.page).toBeLessThanOrEqual(geometry.width);
  expect(geometry.content).toBeLessThanOrEqual(geometry.available + 1);
  expect(geometry.bodyTop).toBe(0);
}

async function axe(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map((node) => node.target) }))).toEqual([]);
}

async function screenshot(page: Page, info: TestInfo, name: string) {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  await page.screenshot({ path: info.outputPath("screenshots", name + ".png"), animations: "disabled" });
}

test("键盘筛选、诊断、并发冲突、确认应用和历史回滚", async ({ page }) => {
  const controls = await installFixtures(page);
  await page.goto("/sources");
  const driftOnly = page.getByRole("checkbox", { name: "仅看漂移告警" });
  await expect(driftOnly).toBeVisible();
  await tabTo(page, driftOnly);
  await page.keyboard.press("Space");
  await tabTo(page, page.getByRole("button", { name: "应用", exact: true }));
  await page.keyboard.press("Enter");
  await expect(page.getByText("台站每日运行纪要")).toHaveCount(0);
  const trigger = page.getByRole("button", { name, exact: true });
  await tabTo(page, trigger);
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toBeVisible();
  const close = dialog(page).getByRole("button", { name: "关闭", exact: true });
  await expect(dialog(page).getByRole("region", { name: "近期采集记录" })).toBeVisible();
  await expect(close).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(dialog(page).getByRole("region", { name: "近期采集记录" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  let finish!: () => void;
  controls.waitDiagnosis = new Promise<void>((resolve) => { finish = resolve; });
  const diagnose = dialog(page).getByRole("button", { name: "发起 AI 诊断" });
  await tabTo(page, diagnose);
  await page.keyboard.press("Enter");
  try {
    await expect(dialog(page).getByRole("button", { name: "正在诊断…" })).toBeDisabled();
    await expect(dialog(page).getByRole("status")).toHaveText(/正在探测/);
  } finally {
    finish();
  }
  const diff = dialog(page).getByRole("table", { name: "修复前后抓取规范的字段差异" });
  await expect(diff.getByText(JSON.stringify(NEW_SELECTOR))).toBeVisible();
  await expect(dialog(page).getByRole("heading", { name: PROPOSAL.preview_samples[0].title })).toBeVisible();
  const apply = dialog(page).getByRole("button", { name: "确认应用" });
  controls.applyConflict = true;
  await tabTo(page, apply);
  await page.keyboard.press("Enter");
  await expect(dialog(page).getByRole("alert")).toHaveText(/重新诊断/);
  await expect(apply).toBeDisabled();
  await tabTo(page, dialog(page).getByRole("button", { name: "重新诊断", exact: true }));
  await page.keyboard.press("Enter");
  await expect(apply).toBeEnabled();
  await tabTo(page, apply);
  await page.keyboard.press("Enter");
  await expect(dialog(page).getByRole("status")).toHaveText(/已应用 v3/);
  expect(controls.apply).toEqual({ alert_id: ALERT_ID, expected_from_version: 2, expected_diagnosed_at: TIME });
  await tabTo(page, dialog(page).getByRole("button", { name: "版本历史与回滚" }));
  await page.keyboard.press("Enter");
  const history = page.getByRole("dialog", { name: "抓取规范版本历史" });
  await expect(history.getByRole("heading", { name: "v3" })).toBeVisible();
  await tabTo(page, history.getByRole("button", { name: "回滚至 v1" }));
  await page.keyboard.press("Enter");
  await tabTo(page, history.getByRole("button", { name: "确认回滚至 v1" }));
  await page.keyboard.press("Enter");
  await expect(history.getByRole("status")).toHaveText(/新建 v4/);
  await page.keyboard.press("Escape");
  await expect(dialog(page).getByRole("button", { name: "版本历史与回滚" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(page.getByRole("link", { name: "新增信息源" })).toBeFocused();
});

test("大屏直达共享源只读诊断，可从读取失败恢复", async ({ page }) => {
  const controls = await installFixtures(page, "member", true);
  controls.healthError = true;
  await page.goto("/wall");
  await expect(wallHealth(page).getByText("修复提议就绪")).toBeVisible();
  await expect(wallHealth(page).getByText("20%")).toBeVisible();
  const link = wallHealth(page).getByRole("link", { name });
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(DIAGNOSIS.replace("?", "\\?") + "$"));
  await expect(dialog(page).getByText("健康数据暂不可用。")).toBeVisible();
  controls.healthError = false;
  await dialog(page).getByRole("button", { name: "重试" }).click();
  await expect(dialog(page).getByText("公共源由管理员执行诊断与修复。")).toBeVisible();
  await expect(dialog(page).getByRole("button", { name: "确认应用" })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(page.getByRole("link", { name: "新增信息源" })).toBeFocused();
});

test("RSS 诊断建议预填工作室地址，告警忽略后筛选可重置", async ({ page }) => {
  const controls = await installFixtures(page);
  controls.rss = true;
  await page.goto(DIAGNOSIS);
  await dialog(page).getByRole("button", { name: "发起诊断", exact: true }).click();
  const studio = dialog(page).getByRole("link", { name: "前往抓取器工作室" });
  await expect(studio).toHaveAttribute("href", "/sources/studio?" + new URLSearchParams({ url: SITE_URL }));
  await studio.click();
  await expect(page.getByLabel("目标网址")).toHaveValue(SITE_URL);
  await page.goto(DIAGNOSIS);
  await dialog(page).getByRole("button", { name: "忽略告警" }).click();
  await expect(dialog(page).getByRole("status")).toHaveText(/已忽略/);
  await page.keyboard.press("Escape");
  await page.getByRole("checkbox", { name: "仅看漂移告警" }).click();
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await expect(page.getByText("没有符合筛选条件的订阅")).toBeVisible();
  await page.getByRole("button", { name: "清除筛选" }).click();
  await expect(page.getByRole("region", { name: "信息源列表" }).getByText(TITLE, { exact: true })).toBeVisible();
});

test("Tier 2 漂移抽屉浅深同数据五档视口、局部横滚、键盘与 axe", async ({ page }, info) => {
  const controls = await installFixtures(page, "admin", false, true);
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    for (const [width, height] of VIEWS) {
      await page.setViewportSize({ width, height });
      controls.resetAlert();
      await page.goto("/sources");
      await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
      const trigger = page.getByRole("button", { name, exact: true });
      await expect(trigger).toBeVisible();
      await layout(page);
      const capture = width === 1440 || width === 390;
      if (capture) {
        await axe(page);
        await screenshot(page, info, `sources-${colorScheme}-${width}`);
      }
      await trigger.focus();
      await page.keyboard.press("Enter");
      await dialog(page).getByRole("button", { name: "发起 AI 诊断" }).click();
      await expect(dialog(page).getByRole("heading", { name: "沙箱试跑样本" })).toBeVisible();
      await expect(dialog(page).getByText("查看 1 项渲染动作")).toBeVisible();
      await layout(page);
      const comparison = dialog(page).getByRole("region", { name: "抓取规范差异" });
      if (width <= 390) {
        await comparison.focus();
        await page.keyboard.press("End");
        await comparison.evaluate((node) => { node.scrollLeft = node.scrollWidth; });
        expect(await comparison.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0);
        await comparison.evaluate((node) => { node.scrollLeft = 0; });
        const apply = dialog(page).getByRole("button", { name: "确认应用" });
        await apply.scrollIntoViewIfNeeded();
        expect((await apply.boundingBox())?.height).toBeGreaterThanOrEqual(44);
        if (capture) await screenshot(page, info, `drift-actions-${colorScheme}-${width}`);
        await dialog(page).locator(".overlay-body").evaluate((node) => { node.scrollTop = 0; });
      }
      if (capture) {
        await axe(page);
        await screenshot(page, info, `drift-drawer-${colorScheme}-${width}`);
      }
      await page.keyboard.press("Escape");
      await expect(trigger).toBeFocused();
      controls.resetAlert();
      await page.goto("/wall");
      const wallLink = wallHealth(page).getByRole("link", { name });
      await expect(wallLink).toBeVisible();
      await layout(page);
      if (capture) {
        await axe(page);
        await wallLink.scrollIntoViewIfNeeded();
        await screenshot(page, info, `wall-health-${colorScheme}-${width}`);
      }
    }
  }
});

test("原生浏览器缩放 200% 和 400% 时诊断仍可达", async ({ baseURL }, info) => {
  const extension = info.outputPath("zoom");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    name: "Coranto 验收缩放", version: "1.0", manifest_version: 3,
    permissions: ["tabs"], background: { service_worker: "worker.js" },
  }));
  await writeFile(extension + "/worker.js", "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension, "--window-size=1280,960"],
  });
  try {
    await installFixtures(context, "admin", true, true);
    const page = context.pages()[0];
    await page.goto(baseURL + "/sources");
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
        await page.emulateMedia({ colorScheme, forcedColors: "active" });
        const trigger = page.getByRole("button", { name, exact: true });
        await trigger.focus();
        await page.keyboard.press("Enter");
        const apply = dialog(page).getByRole("button", { name: "确认应用" });
        await expect(apply).toBeEnabled();
        await tabTo(page, apply);
        await layout(page);
        await page.keyboard.press("Escape");
        await expect(trigger).toBeFocused();
      }
    }
  } finally {
    await context.close();
  }
});
