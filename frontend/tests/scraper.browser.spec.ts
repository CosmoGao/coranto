import AxeBuilder from "@axe-core/playwright";
import { chromium, expect, test, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import type { Role, User } from "../src/api/accounts";
import type { ExtractorSpec, PreviewSample, SpecVersion, StudioSession } from "../src/api/scraper";
import type { Source } from "../src/api/sources";

const SITE = "https://fixture.test";
const SID = "019abc01-2222-7123-a123-444455556666";
const SOURCE = "019abc02-2222-7123-a123-444455556666";
const STUDIO = "/sources/studio";
const SESSION = STUDIO + "?session=" + SID;
const API_SESSION = STUDIO + "/sessions";
const SOURCE_PATH = "/sources/" + SOURCE;
const VERSIONS = SOURCE_PATH + "/extractor-specs";
const FIXED_TIME = "2026-12-07T04:30:00Z";
const SECRET = "browser-fixture-write-only";
const LONG = "观测台发布新一轮数据与方法公告";
const SPECS = {
  schema_version: 1 as const,
  mode: "html_list" as const,
  entry_url: SITE + "/news",
  fields: { title: { selector: "h2 a", attr: "text" }, link: { selector: "h2 a", attr: "href" } },
  list_selector: "main article",
};
const SANDBOX_SPEC: ExtractorSpec = {
  ...SPECS, mode: "playwright_html",
  render: {
    wait_until: "domcontentloaded", wait_for_selector: "main article", extra_wait_ms: 0,
    timeout_ms: 15000, detail_render: false, xhr_url_pattern: null,
    actions: [{ type: "click", selector: "button.load-more", wait_after_ms: 200 }],
  },
};
const CAPABILITIES = STUDIO + "/capabilities";
const XHR_SAMPLES = '[{"url":"https://fixture.test/items","structure":{"length":2}}]';
test.use({ actionTimeout: 10_000, navigationTimeout: 15_000 });
const SAMPLES: PreviewSample[] = [
  { title: "天文观测数据开放", published_at: FIXED_TIME, link: SITE + "/news/observations",
    body_excerpt: "观测小组公开了样本说明和校准记录。" },
  { title: LONG.repeat(3), published_at: null, link: SITE + "/news/" + "a".repeat(110), body_excerpt: "" },
];

type FixtureFlags = { role?: Role; source?: boolean; auth?: boolean; failHistory?: boolean;
  emptyVersions?: boolean; deniedHistory?: boolean; deniedSession?: boolean; emptyPreview?: boolean;
  sandbox?: "healthy" | "unavailable" | "disabled"; tier2?: boolean };
type Router = Pick<BrowserContext, "route">;

function deferred() {
  let release!: () => void;
  const hold = new Promise<void>((resolve) => { release = resolve; });
  return { hold, release };
}

async function fixtures(router: Router, initial: FixtureFlags = {}) {
  const flags = { role: "admin", source: true, auth: true, sandbox: "disabled", tier2: false, ...initial } as Required<FixtureFlags>;
  let user: User = {
    id: "019abc03-2222-7123-a123-444455556666",
    email: "studio@example.test", username: "studio", display_name: "观测台编辑",
    role: flags.role, is_active: true, has_local_password: true, daily_token_quota: 200_000, used_today: 0,
    theme_preference: "system", preferred_lang: "zh-CN", tag_auto_create_mode: "match_only",
    created_at: FIXED_TIME, updated_at: FIXED_TIME, last_login_at: null,
  };
  const source: Source = {
    auto_enrich_mode: "inherit", effective_auto_enrich: true,
    id: SOURCE, source_type: flags.tier2 ? "ai_sandbox" : "ai_declarative", visibility: "shared", title: "观测简报",
    site_url: SITE + "/news", feed_url: null, config_json: {}, fetch_interval_minutes: 30,
    health_status: "healthy", credential_configured: false, credential_updated_at: null,
    consecutive_empty_runs: 0, drift_state: "none", last_parse_rate: null, active_alert: null,
    last_fetched_at: null, last_success_at: null, last_error_summary: null,
    article_count: 0, unread_count: 0,
    subscription: { id: SID, source_id: SOURCE, group_id: null, custom_title: null, auto_translate_full: false, is_muted: false },
  };
  const first: SpecVersion = {
    version: 1, is_active: false, origin: "ai_generated", parent_version: null, change_summary: "识别新闻标题与链接",
    spec_json: flags.tier2 ? SANDBOX_SPEC : SPECS, created_at: FIXED_TIME, sample_preview_json: SAMPLES,
  };
  let versions: SpecVersion[] = [
    { ...first, version: 2, parent_version: 1, is_active: true, origin: "manual_edited",
      change_summary: "增加条目样式限定", spec_json: { ...first.spec_json, list_selector: ".news article" } },
    first,
  ];
  const session: StudioSession = {
    id: SID, target_url: SITE + "/news", visibility: "shared", forced_private: false, scraper_tier: flags.tier2 ? "sandbox_t2" : "declarative_t1", status: "draft",
    probe_result: { detected_kind: "html_dom", status_code: 200, discovery: { candidates: [], hidden_candidates: 0 },
      xhr_structure: flags.tier2 ? XHR_SAMPLES : null },
    current_spec: flags.tier2 ? SANDBOX_SPEC : SPECS, messages: [{ instruction: null, summary: "已生成文章列表规范。" }],
    last_preview: { samples: initial.emptyPreview ? [] : SAMPLES,
      diagnostics: { items_matched: initial.emptyPreview ? 0 : 2, items_parsed: initial.emptyPreview ? 0 : 1,
        duration_ms: 84, warnings: [] } },
    suggested_title: "观测简报", saved_source_id: null, expires_at: "2026-12-08T04:30:00Z",
  };
  const controls = { generation: undefined as Promise<void> | undefined, history: undefined as Promise<void> | undefined,
    instructions: [] as string[], save: undefined as unknown, probes: [] as string[], filteredTypes: [] as string[] };
  await router.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.slice("/api/v1".length);
    const method = req.method();
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body });
    const error = (status: number, message: string, code = "REQUEST_ERROR") => json({ error: { code, message } }, status);
    if (path === "/auth/me") return flags.auth ? json(user) : error(401, "请先登录。");
    if (path === "/auth/setup-status") return json({ initialized: true });
    if (path === "/auth/login") { flags.auth = true; return json(user); }
    if (path === "/auth/me/preferences") { user = { ...user, ...req.postDataJSON() }; return json(user); }
    if (path === "/version") return json({ version: "fixture", commit: "abc1234" });
    if (path === "/basket") return json({ items: [], total: 0 });
    if (path === "/subscription-groups") return json([]);
    if (path === CAPABILITIES) return json({
      sandbox_enabled: flags.sandbox !== "disabled", sandbox_healthy: flags.sandbox === "healthy",
    });
    if (path === "/sources") {
      const filter = new URL(req.url()).searchParams.get("source_type");
      if (filter) controls.filteredTypes.push(filter);
      const items = flags.source && (!filter || filter === source.source_type) ? [source] : [];
      return json({ items, total: items.length, page: 1, page_size: 20, has_next: false });
    }
    if (path === SOURCE_PATH) return json({ ...source, job_runs: [] });
    if (path === API_SESSION && method === "POST") {
      const body = req.postDataJSON();
      if (body.url.includes("127.0.0.1")) return error(400, "此网络目标不在允许访问的范围内。", "SSRF_BLOCKED");
      controls.probes.push(body.tier);
      session.scraper_tier = body.tier;
      session.current_spec = session.last_preview = session.suggested_title = null;
      session.messages = [];
      session.forced_private = Boolean(body.credentials);
      session.visibility = session.forced_private ? "private" : body.visibility;
      session.target_url = session.forced_private ? null : SITE + "/news";
      if (body.url.endsWith("/rss")) {
        session.probe_result.detected_kind = "rss_available";
        session.probe_result.discovery.candidates = [{
          title: "观测 RSS", format: "rss", use_input_url: false, feed_url: SITE + "/feed.xml",
        }];
      } else {
        session.probe_result.detected_kind = body.tier === "sandbox_t2" ? "html_dom" : "js_render_likely";
        session.probe_result.xhr_structure = body.tier === "sandbox_t2" ? XHR_SAMPLES : null;
      }
      return json(session, 201);
    }
    const draftPath = API_SESSION + "/" + SID;
    if (path === draftPath) {
      return flags.deniedSession ? error(404, "找不到该草稿，会话可能已过期。", "NOT_FOUND") : json(session);
    }
    if (path === draftPath + "/probe-sandbox" && method === "POST") {
      session.scraper_tier = "sandbox_t2";
      session.probe_result.detected_kind = "html_dom";
      session.probe_result.xhr_structure = XHR_SAMPLES;
      return json(session);
    }
    if (path === draftPath + "/generate") {
      await controls.generation;
      session.current_spec = session.scraper_tier === "sandbox_t2" ? SANDBOX_SPEC : SPECS;
      session.suggested_title = "观测简报";
      session.messages = [{ instruction: null, summary: "已生成文章列表规范。" }];
      session.last_preview = { samples: SAMPLES, diagnostics: { items_matched: 2, items_parsed: 1, duration_ms: 84, warnings: [] } };
      return json(session);
    }
    if (path === draftPath + "/refine") {
      const { instruction } = req.postDataJSON();
      controls.instructions.push(instruction);
      session.messages.push({ instruction, summary: "已收窄列表范围。" });
      session.last_preview!.samples = SAMPLES.slice(0, 1);
      return json(session);
    }
    if (path === draftPath + "/preview") return json(session.last_preview);
    if (path === draftPath + "/save") {
      controls.save = req.postDataJSON();
      flags.source = true;
      source.visibility = session.visibility;
      if (session.scraper_tier === "sandbox_t2") {
        source.source_type = "ai_sandbox";
        first.spec_json = SANDBOX_SPEC;
        versions[0].spec_json = SANDBOX_SPEC;
      }
      return json(source, 201);
    }
    if (path === VERSIONS) {
      await controls.history;
      if (flags.deniedHistory) return error(403, "当前账号无权读取该信息源的历史规范。", "FORBIDDEN");
      if (flags.failHistory) return error(502, "暂时无法读取历史规范。");
      return json(flags.emptyVersions ? [] : versions);
    }
    if (path === VERSIONS + "/1/rollback") {
      const latest: SpecVersion = { ...first, version: 3, is_active: true, origin: "rollback", parent_version: 1, change_summary: "回滚至 v1" };
      versions = [latest, ...versions.map((item) => ({ ...item, is_active: false }))];
      return json(latest);
    }
    return error(404, "未定义的夹具请求");
  });
  return { flags, controls };
}

async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let i = 0; i < 100; i++) {
    if (await target.evaluate((node) => document.activeElement === node)) return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

async function scan(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(({ target }) => target) }))).toEqual([]);
}

async function photo(page: Page, info: TestInfo, name: string) {
  await mkdir(info.outputPath("screenshots"), { recursive: true });
  await page.screenshot({ path: info.outputPath("screenshots", name + ".png"), animations: "disabled" });
}

async function layout(page: Page) {
  const geometry = await page.evaluate(() => {
    const scroll = document.querySelector<HTMLElement>(".source-form-scroll")!;
    const footer = document.querySelector(".studio-footer")!.getBoundingClientRect();
    const fixed = document.querySelector(innerWidth < 1200 ? ".mobile-header" : ".sidebar-brand")!;
    const before = fixed.getBoundingClientRect().top;
    scroll.scrollTop = scroll.scrollHeight;
    const after = fixed.getBoundingClientRect().top;
    return { before, after, scrolled: scroll.scrollTop, outer: document.documentElement.scrollWidth,
      width: innerWidth, footer: footer.bottom, height: innerHeight, body: getComputedStyle(document.body).overflowY };
  });
  expect(geometry.before).toBe(geometry.after);
  expect(geometry.outer).toBeLessThanOrEqual(geometry.width + 1);
  expect(geometry.footer).toBeLessThanOrEqual(geometry.height + 1);
  expect(geometry.body).toBe("hidden");
  expect(geometry.scrolled).toBeGreaterThan(0);
  const save = page.getByRole("button", { name: "保存为信息源" });
  if (geometry.width < 768) expect((await save.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  const end = page.getByRole("combobox", { name: "保存可见性" });
  await end.focus();
  expect((await end.boundingBox())!.y + (await end.boundingBox())!.height)
    .toBeLessThanOrEqual((await save.boundingBox())!.y);
}

test("仅用键盘完成嗅探、生成、多轮微调、建源和版本回滚", async ({ page }) => {
  const { controls } = await fixtures(page, { source: false });
  const generation = deferred();
  controls.generation = generation.hold;
  await page.goto("/sources");
  const enter = page.getByRole("link", { name: "AI 抓取器工作室" });
  await tabTo(page, enter);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "暂无试跑样本" })).toBeVisible();

  const url = page.getByLabel("目标网址");
  const requirement = page.getByLabel("采集需求");
  await tabTo(page, url);
  await page.keyboard.insertText("http://127.0.0.1/news");
  await tabTo(page, requirement);
  await page.keyboard.insertText("提取观测标题和正文");
  const probe = page.getByRole("button", { name: "嗅探页面" });
  await tabTo(page, probe);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toContainText("此网络目标不在允许访问");
  await expect(requirement).toHaveValue("提取观测标题和正文");
  await tabTo(page, url);
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText(SITE + "/news");
  const expand = page.getByText("私有访问凭据（只写）", { exact: true });
  await tabTo(page, expand);
  await page.keyboard.press("Enter");
  const header = page.getByLabel("自定义请求头");
  await tabTo(page, header);
  await expect(header).toHaveAttribute("type", "password");
  await page.keyboard.insertText(JSON.stringify({ "X-Access": SECRET }));
  await tabTo(page, probe);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\?session=/);
  await expect(page.getByText("页面可能依赖脚本渲染")).toBeVisible();
  expect(await page.locator("main").innerText()).not.toContain(SECRET);
  await expect(page.getByLabel("自定义请求头")).toHaveCount(0);

  const generate = page.getByRole("button", { name: "生成抓取规范并试跑" });
  await tabTo(page, generate);
  await page.keyboard.press("Enter");
  await expect(page.getByText("正在准备试跑预览…")).toBeVisible();
  await expect(page.getByRole("button", { name: "保存为信息源" })).toBeDisabled();
  generation.release();
  await expect(page.getByRole("heading", { name: "天文观测数据开放" })).toBeVisible();
  const refine = page.getByLabel("微调意见");
  await tabTo(page, refine);
  await page.keyboard.insertText("排除置顶");
  await page.keyboard.press("Shift+Enter");
  await page.keyboard.insertText("只保留公告");
  await page.keyboard.press("Enter");
  await expect(page.getByText("已收窄列表范围。")).toBeVisible();
  await tabTo(page, refine);
  await page.keyboard.insertText("仅保留近期记录");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/已微调 2/)).toBeVisible();
  expect(controls.instructions).toEqual(["排除置顶\n只保留公告", "仅保留近期记录"]);

  const leave = page.getByRole("link", { name: "取消", exact: true });
  await tabTo(page, leave);
  await page.keyboard.press("Enter");
  const leaveDialog = page.getByRole("dialog", { name: "离开抓取器工作室？" });
  await expect(leaveDialog.getByRole("button", { name: "继续编辑" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(leaveDialog).toHaveCount(0);
  const save = page.getByRole("button", { name: "保存为信息源" });
  await tabTo(page, save);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/sources$/);
  expect(controls.save).toMatchObject({ title: "观测简报", visibility: "private" });

  const open = page.getByRole("button", { name: "更多操作 观测简报" });
  await tabTo(page, open);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "编辑 观测简报" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "版本历史 观测简报" })).toBeFocused();
  await page.keyboard.press("Enter");
  const drawer = page.getByRole("dialog", { name: "抓取规范版本历史" });
  const rollback = drawer.getByRole("button", { name: "回滚至 v1" });
  await tabTo(page, rollback);
  await page.keyboard.press("Enter");
  await expect(drawer.getByRole("button", { name: "取消回滚" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(drawer.getByRole("button", { name: "确认回滚至 v1" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(drawer.getByRole("heading", { name: "v3" })).toBeFocused();
  await expect(drawer.getByRole("paragraph").filter({ hasText: /^回滚至 v1$/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();

  await open.click();
  await page.getByRole("menuitem", { name: "编辑 观测简报" }).click();
  await page.getByRole("button", { name: "版本历史", exact: true }).click();
  await expect(drawer.getByRole("heading", { name: "v3" })).toBeVisible();
  await expect(drawer.getByRole("button", { name: "关闭", exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "版本历史", exact: true })).toBeFocused();
});

test("同数据浅深主题、五档宽度、固定底栏和 axe 检查", async ({ page }, info) => {
  await fixtures(page);
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 760]]) {
      await page.setViewportSize({ width, height });
      await page.goto(SESSION);
      await expect(page.getByRole("heading", { name: "天文观测数据开放" })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await layout(page);
      await scan(page);
      if (width === 1440 || width === 390) {
        await page.locator(".source-form-scroll").evaluate((node, width) => {
          if (width === 1440) node.scrollTop = 0;
          else {
            const preview = node.querySelector(".studio-preview")!.getBoundingClientRect();
            node.scrollTop += preview.top - node.getBoundingClientRect().top;
          }
        }, width);
        expect(await page.evaluate(() => window.scrollY)).toBe(0);
        await expect(page.getByRole("heading", { name: "AI 抓取器工作室" })).toBeInViewport();
        await expect(page.getByRole("button", { name: "保存为信息源" })).toBeInViewport();
        await photo(page, info, "studio-" + theme + "-" + width);
      }

      await page.goto("/sources");
      const opener = page.getByRole("button", { name: "更多操作 观测简报" });
      await opener.click();
      await page.getByRole("menuitem", { name: "版本历史 观测简报" }).click();
      const drawer = page.getByRole("dialog", { name: "抓取规范版本历史" });
      await expect(drawer.getByText("生效中")).toBeVisible();
      await scan(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
      if (width === 1440 || width === 390) await photo(page, info, "versions-" + theme + "-" + width);
      await page.keyboard.press("Escape");
      await expect(opener).toBeFocused();
    }
  }
});

test("RSS 回跳、试跑空态、历史加载、权限和失败重试", async ({ page }) => {
  page.on("dialog", (dialog) => void (dialog.type() === "beforeunload" ? dialog.accept() : dialog.dismiss()));
  const { flags, controls } = await fixtures(page, {
    auth: false, role: "member", failHistory: true, emptyPreview: true,
  });
  await page.goto(STUDIO + "?url=" + encodeURIComponent(SITE + "/rss"));
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel("邮箱或用户名").fill("studio");
  await page.getByLabel("密码").fill("studio-fixture-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/sources\/studio\?url=/);
  await expect(page.getByLabel("目标网址")).toHaveValue(SITE + "/rss");
  await page.goto(SESSION);
  await expect(page.getByText("试跑未提取到样本。请检查页面类型和字段定位。")).toBeVisible();
  await page.goto(STUDIO + "?url=" + encodeURIComponent(SITE + "/rss"));
  await page.getByLabel("采集需求").fill("收集公告");
  await page.getByRole("button", { name: "嗅探页面" }).click();
  await page.getByRole("link", { name: /改用原生 RSS 订阅/ }).click();
  await page.getByRole("button", { name: "离开工作室" }).click();
  await expect(page.getByLabel("Feed 地址")).toHaveValue(SITE + "/feed.xml");

  flags.deniedSession = true;
  await page.goto(SESSION);
  await expect(page.getByText("找不到该草稿，会话可能已过期。")).toBeVisible();
  await scan(page);

  await page.goto("/sources");
  const load = deferred();
  controls.history = load.hold;
  await page.getByRole("button", { name: "更多操作 观测简报" }).click();
  await page.getByRole("menuitem", { name: "版本历史 观测简报" }).click();
  const drawer = page.getByRole("dialog", { name: "抓取规范版本历史" });
  await expect(drawer.getByText("正在读取抓取规范版本…")).toBeVisible();
  load.release();
  await expect(drawer.getByText("暂时无法读取历史规范。")).toBeVisible();
  flags.failHistory = false;
  flags.deniedHistory = true;
  await drawer.getByRole("button", { name: "重新读取版本" }).click();
  await expect(drawer.getByRole("heading", { name: "无权查看版本历史" })).toBeVisible();
  flags.deniedHistory = false;
  flags.emptyVersions = true;
  await drawer.getByRole("button", { name: "重新读取版本" }).click();
  await expect(drawer.getByRole("heading", { name: "暂无规范版本" })).toBeVisible();
  await page.keyboard.press("Escape");
  flags.emptyVersions = false;
  await page.getByRole("button", { name: "更多操作 观测简报" }).click();
  await page.getByRole("menuitem", { name: "版本历史 观测简报" }).click();
  await expect(drawer.getByText("当前为只读。公共源由管理员执行规范回滚。")).toBeVisible();
  await expect(drawer.getByRole("button", { name: /回滚至/ })).toHaveCount(0);
  await scan(page);
});

test("使用浏览器原生 200% 与 400% 缩放验证重排", async ({ baseURL }, info) => {
  const extension = info.outputPath("zoom-extension");
  await mkdir(extension, { recursive: true });
  await writeFile(extension + "/manifest.json", JSON.stringify({
    manifest_version: 3, name: "Coranto 工作室缩放验收", version: "1.0", permissions: ["tabs"],
    background: { service_worker: "worker.js" },
  }));
  await writeFile(extension + "/worker.js", "chrome.runtime.onInstalled.addListener(() => {});");
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium", viewport: null,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension, "--window-size=1440,960"],
  });
  try {
    await fixtures(context, { tier2: true, sandbox: "healthy" });
    const page = context.pages()[0];
    const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker");
    await page.goto(baseURL + SESSION);
    await expect(page.getByRole("heading", { name: "天文观测数据开放" })).toBeVisible();
    const initial = await page.evaluate(() => devicePixelRatio);
    for (const factor of [2, 4]) {
      await worker.evaluate(async ({ address, factor }) => {
        const { chrome } = globalThis as unknown as { chrome: { tabs: {
          query: (options: object) => Promise<{ id: number; url?: string }[]>;
          setZoom: (id: number, factor: number) => Promise<void>;
        } } };
        const tab = (await chrome.tabs.query({})).find((item) => item.url?.startsWith(address));
        if (!tab) throw new Error("缺少工作室页面");
        await chrome.tabs.setZoom(tab.id, factor);
      }, { address: baseURL!, factor });
      await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBeCloseTo(initial * factor);
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: theme });
        await layout(page);
      }
    }
  } finally {
    await context.close();
  }
});

test("Tier 2 键盘升级、试跑、建源、筛选及版本回滚", async ({ page }) => {
  const { controls } = await fixtures(page, { sandbox: "healthy", source: false });
  await page.goto(STUDIO);
  const url = page.getByLabel("目标网址");
  const requirement = page.getByLabel("采集需求");
  const probe = page.getByRole("button", { name: "嗅探页面" });
  await tabTo(page, url);
  await page.keyboard.insertText(SITE + "/news");
  await tabTo(page, requirement);
  await page.keyboard.insertText("提取渲染后的文章标题及正文");
  await tabTo(page, probe);
  await page.keyboard.press("Enter");
  expect(controls.probes).toEqual(["declarative_t1"]);

  const upgrade = page.getByRole("button", { name: "切换到 Tier 2 沙箱渲染嗅探" });
  await tabTo(page, upgrade);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "嗅探结果" })).toBeFocused();
  await expect(page.getByText("Tier 2 沙箱", { exact: true })).toBeVisible();
  const xhr = page.getByText("查看捕获的 JSON 请求", { exact: true });
  await tabTo(page, xhr);
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("JSON 请求样本结构")).toContainText("fixture.test/items");

  const generate = page.getByRole("button", { name: "生成抓取规范并试跑" });
  await tabTo(page, generate);
  await page.keyboard.press("Enter");
  const renderPlan = page.getByText("查看 1 项渲染动作", { exact: true });
  await tabTo(page, renderPlan);
  await page.keyboard.press("Enter");
  await expect(page.getByText("button.load-more", { exact: true })).toBeVisible();
  const save = page.getByRole("button", { name: "保存为信息源" });
  await tabTo(page, save);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/sources$/);

  const filter = page.getByRole("combobox", { name: "按类型筛选" });
  await tabTo(page, filter);
  await page.keyboard.press("Space");
  await expect(page.getByRole("option", { name: "全部类型" })).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("option", { name: "微信公众号" })).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(page.getByRole("option", { name: "AI 沙箱抓取器" })).toBeFocused();
  await page.keyboard.press("Enter");
  const apply = page.getByRole("button", { name: "应用", exact: true });
  await tabTo(page, apply);
  await page.keyboard.press("Enter");
  await expect.poll(() => controls.filteredTypes.at(-1)).toBe("ai_sandbox");
  await expect(page.locator(".badge:visible").getByText("AI 沙箱抓取器")).toBeVisible();

  const history = page.getByRole("button", { name: "更多操作 观测简报" });
  await tabTo(page, history);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem", { name: "编辑 观测简报" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "版本历史 观测简报" })).toBeFocused();
  await page.keyboard.press("Enter");
  const drawer = page.getByRole("dialog", { name: "抓取规范版本历史" });
  const rollback = drawer.getByRole("button", { name: "回滚至 v1" });
  await tabTo(page, rollback);
  await page.keyboard.press("Enter");
  await expect(drawer.getByRole("button", { name: "取消回滚" })).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(drawer.getByRole("heading", { name: "v3" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(history).toBeFocused();
});

test("Tier 2 可直接起步，沙箱故障时 Tier 1 仍可嗅探", async ({ page }) => {
  const { flags, controls } = await fixtures(page, { sandbox: "unavailable" });
  await page.goto(STUDIO);
  await expect(page.getByText("Tier 2 沙箱暂不可用，可继续使用 Tier 1。")).toBeVisible();
  const tier = page.getByRole("combobox", { name: "抓取模式" });
  const probe = page.getByRole("button", { name: "嗅探页面" });
  await expect(probe).toBeEnabled();
  await tier.click();
  await page.getByRole("option", { name: "Tier 2 · 沙箱渲染" }).click();
  await expect(probe).toBeDisabled();
  flags.sandbox = "healthy";
  await page.getByRole("button", { name: "重新检查沙箱" }).click();
  await expect(probe).toBeEnabled();
  await page.getByLabel("目标网址").fill(SITE + "/news");
  await page.getByLabel("采集需求").fill("试跑动态新闻列表");
  await probe.click();
  await expect(page.getByText("已读取渲染后的页面")).toBeVisible();
  expect(controls.probes).toEqual(["sandbox_t2"]);
});

test("Tier 2 和降级态在浅深主题与五档视口的浏览器验收", async ({ page }, info) => {
  const { flags } = await fixtures(page, { tier2: true, sandbox: "healthy" });
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 760]]) {
      await page.setViewportSize({ width, height });
      flags.sandbox = "healthy";
      await page.goto(SESSION);
      const render = page.getByText("查看 1 项渲染动作", { exact: true });
      await expect(render).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await layout(page);
      await render.click();
      await expect(page.getByText("button.load-more", { exact: true })).toBeVisible();
      await scan(page);
      const screenshot = width === 1440 || width === 390;
      const suffix = theme + "-" + width;
      if (screenshot) {
        if (width === 1440) await page.locator(".source-form-scroll").evaluate((node) => node.scrollTop = 0);
        await expect(page.getByRole("button", { name: "保存为信息源" })).toBeInViewport();
        await photo(page, info, "tier2-studio-" + suffix);
      }

      flags.sandbox = "unavailable";
      await page.goto(STUDIO);
      await expect(page.getByText("Tier 2 沙箱暂不可用，可继续使用 Tier 1。")).toBeVisible();
      await expect(page.getByRole("button", { name: "嗅探页面" })).toBeEnabled();
      await scan(page);
      if (screenshot) await photo(page, info, "tier2-unavailable-" + suffix);

      await page.goto("/sources");
      const opener = page.getByRole("button", { name: "更多操作 观测简报" });
      await expect(opener).toBeVisible();
      await expect(page.locator(".badge:visible").getByText("AI 沙箱抓取器")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
      await scan(page);
      if (screenshot) await photo(page, info, "tier2-sources-" + suffix);
      await opener.click();
      await page.getByRole("menuitem", { name: "版本历史 观测简报" }).click();
      const drawer = page.getByRole("dialog", { name: "抓取规范版本历史" });
      await expect(drawer.getByText("生效中")).toBeVisible();
      await expect(drawer.getByText("查看 1 项渲染动作").first()).toBeVisible();
      await scan(page);
      if (screenshot) await photo(page, info, "tier2-versions-" + suffix);
      await page.keyboard.press("Escape");
      await expect(opener).toBeFocused();
    }
  }
});
