import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/client";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { classifyCLIStatus } from "../src/features/admin/CLILoginDrawer";
import { LLMProviders } from "../src/features/admin/LLMProviders";

beforeEach(() => vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} }));
afterEach(() => vi.unstubAllGlobals());

it("Runner 离线时同时展示已保存的 CLI、HTTP 和独立向量服务", async () => {
  vi.stubGlobal("fetch", vi.fn(async (path) => {
    if (String(path).endsWith("/capabilities")) return Response.json({ enabled: true, healthy: false, engines: [] });
    if (String(path).endsWith("/updates")) return Response.json({ enabled: true, healthy: false, engines: [] });
    if (String(path).endsWith("/embedding-providers")) return Response.json([
      { id: "3", name: "检索向量", embedding_model: "fixture-vector", base_url: "https://vectors.example/v1" },
    ]);
    if (String(path).endsWith("/llm-providers")) return Response.json([
      { id: "1", name: "订阅", provider_type: "cli_native", cli_engine: "agy", light_model: "light", reasoning_model: "deep" },
      { id: "2", name: "检索向量", provider_type: "openai_compatible", base_url: "https://example.test/v1" },
    ]);
    return Response.json({ auto_enrich_enabled: true });
  }));
  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="fixture" /></FeedbackProvider></QueryClientProvider>);
  expect(await screen.findByText("原生 CLI · agy")).toBeVisible();
  expect(await screen.findByText("向量 · fixture-vector")).toBeVisible();
  expect(await within(screen.getByRole("region", { name: "原生 CLI 运行环境" })).findByRole("button", { name: "重新检测" })).toBeEnabled();
  const runtimeCard = screen.getByRole("region", { name: "原生 CLI 运行环境" });
  expect(within(runtimeCard).queryByText(/当前 Runner 全局并发上限/)).toBeNull();
  expect(runtimeCard.textContent).not.toMatch(/undefined|NaN/);
  expect(screen.getByText("Runner 未连接")).toBeVisible();
  expect(screen.getByText("https://example.test/v1")).toBeVisible();
});

it("四种引擎的未完成服务均可续配且不能探测", async () => {
  const engines = ["codex", "agy", "codebuddy", "grok_build"];
  const requests: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    requests.push(path);
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json(engines.map((engine) => ({
      id: engine, name: engine, provider_type: "cli_native", cli_engine: engine,
      light_model: "fixture", reasoning_model: "", is_enabled: false,
    })));
    if (path.endsWith("/capabilities")) return Response.json({ healthy: true, engines: [] });
    return Response.json({ auto_enrich_enabled: true });
  }));
  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="setup" /></FeedbackProvider></QueryClientProvider>);
  const list = await screen.findByRole("list", { name: "对话模型服务列表" });
  const rows = within(list).getAllByRole("listitem");
  expect(rows).toHaveLength(4);
  expect(screen.queryByRole("region", { name: "原生 CLI 运行环境" })).toBeNull();
  for (const row of rows) {
    expect(within(row).getByText("待配置")).toBeVisible();
    expect(within(row).getByRole("button", { name: "测试连接" })).toBeDisabled();
  }
  expect(requests.some((path) => path.endsWith("/models"))).toBe(false);
});

it("在线展示 Runner 全局并发上限并对超限单服务配置显示温和非阻断提示且可保存", async () => {
  const user = userEvent.setup();
  let savedPayload: Record<string, unknown> | undefined;
  let storedConcurrency = 8;
  vi.stubGlobal("fetch", vi.fn(async (input, init) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      return Response.json({
        enabled: true, healthy: true, max_concurrency: 2,
        engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
      });
    }
    if (path.endsWith("/updates")) {
      return Response.json({
        healthy: true,
        engines: [{
          engine: "codex", current_version: "1.2.3", target_version: "1.2.3",
          update_available: false, check_error: null, upgrade: { status: "idle" },
        }],
      });
    }
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) {
      return Response.json([{
        id: "p1", name: "订阅服务", provider_type: "cli_native", cli_engine: "codex",
        base_url: "", light_model: "m-fast", reasoning_model: "m-deep",
        light_thinking_mode: "default", light_reasoning_effort: null,
        reasoning_thinking_mode: "default", reasoning_reasoning_effort: null,
        max_context_tokens: 128000, is_default: true, is_enabled: true,
        credential_configured: true, credential_updated_at: null,
        cli_config: { max_concurrency: storedConcurrency, timeout_seconds: 180, daily_call_limit: null },
      }]);
    }
    if (path.endsWith("/cli-auth/status")) {
      return Response.json({ installed: true, version: "1.2.3", authenticated: true });
    }
    if (path.endsWith("/models")) return Response.json({ models: ["m-fast", "m-deep"] });
    if (path.endsWith("/llm-providers/p1") && init?.method === "PATCH") {
      savedPayload = JSON.parse(String(init.body));
      storedConcurrency = (savedPayload?.cli_config as { max_concurrency: number }).max_concurrency;
      return Response.json({ id: "p1", ...savedPayload });
    }
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="cap-online" /></FeedbackProvider></QueryClientProvider>);

  const card = await screen.findByRole("region", { name: "原生 CLI 运行环境" });
  expect(await within(card).findByText("当前 Runner 全局并发上限：2")).toBeVisible();
  expect(within(card).getByText("CORANTO_CLI_RUNNER_MAX_CONCURRENCY")).toBeVisible();

  await user.click(await screen.findByRole("button", { name: "编辑 订阅服务" }));
  const dialog = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  const input = await within(dialog).findByRole("spinbutton", { name: "并发上限" });
  expect(input).toHaveValue(8);
  expect(input).not.toHaveAttribute("aria-invalid", "true");
  expect(within(dialog).getByText(/当前 Runner 全局并发上限为 2/)).toBeVisible();
  const notice = within(dialog).getAllByRole("status").find((el) => el.textContent?.includes("CORANTO_CLI_RUNNER_MAX_CONCURRENCY"));
  expect(notice).toBeDefined();
  expect(notice).toHaveTextContent(/当前设置高于 Runner 全局并发上限（2）/);
  expect(notice).toHaveTextContent("CORANTO_CLI_RUNNER_MAX_CONCURRENCY");

  const saveBtn = within(dialog).getByRole("button", { name: "保存对话模型服务" });
  expect(saveBtn).toBeEnabled();
  await user.click(saveBtn);
  expect(savedPayload).toMatchObject({ cli_config: { max_concurrency: 8, timeout_seconds: 180, daily_call_limit: null } });

  await user.click(await screen.findByRole("button", { name: "编辑 订阅服务" }));
  const reopened = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  const reopenedInput = await within(reopened).findByRole("spinbutton", { name: "并发上限" });
  await user.clear(reopenedInput);
  await user.type(reopenedInput, "2");
  expect(within(reopened).queryAllByRole("status").some((el) => el.textContent?.includes("CORANTO_CLI_RUNNER_MAX_CONCURRENCY"))).toBe(false);
  await user.clear(reopenedInput);
  await user.type(reopenedInput, "4");
  const reopenedNotice = within(reopened).getAllByRole("status").find((el) => el.textContent?.includes("CORANTO_CLI_RUNNER_MAX_CONCURRENCY"));
  expect(reopenedNotice).toBeVisible();
  expect(reopenedNotice).toHaveTextContent(/当前设置高于 Runner 全局并发上限（2）/);
});

it("旧版 Runner 缺少 max_concurrency 字段时卡片与抽屉优雅降级", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      return Response.json({
        enabled: true, healthy: true,
        engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
      });
    }
    if (path.endsWith("/updates")) {
      return Response.json({
        healthy: true,
        engines: [{
          engine: "codex", current_version: "1.2.3", target_version: "1.2.3",
          update_available: false, check_error: null, upgrade: { status: "idle" },
        }],
      });
    }
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) {
      return Response.json([{
        id: "p1", name: "旧版订阅", provider_type: "cli_native", cli_engine: "codex",
        base_url: "", light_model: "m-fast", reasoning_model: "m-deep",
        light_thinking_mode: "default", light_reasoning_effort: null,
        reasoning_thinking_mode: "default", reasoning_reasoning_effort: null,
        max_context_tokens: 128000, is_default: false, is_enabled: true,
        credential_configured: true, credential_updated_at: null,
        cli_config: { max_concurrency: 8, timeout_seconds: 180, daily_call_limit: null },
      }]);
    }
    if (path.endsWith("/cli-auth/status")) {
      return Response.json({ installed: true, version: "1.2.3", authenticated: true });
    }
    if (path.endsWith("/models")) return Response.json({ models: ["m-fast", "m-deep"] });
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="cap-legacy" /></FeedbackProvider></QueryClientProvider>);

  const card = await screen.findByRole("region", { name: "原生 CLI 运行环境" });
  expect(await within(card).findByText("已是最新")).toBeVisible();
  expect(within(card).queryByText(/当前 Runner 全局并发上限/)).toBeNull();
  expect(card.textContent).not.toMatch(/undefined|NaN/);

  await user.click(await screen.findByRole("button", { name: "编辑 旧版订阅" }));
  const dialog = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  const input = await within(dialog).findByRole("spinbutton", { name: "并发上限" });
  expect(input).toHaveValue(8);
  expect(within(dialog).getByText("单服务范围 1–8；实际执行并发同时受 Runner 全局并发上限约束。")).toBeVisible();
  expect(within(dialog).queryByText(/当前设置高于 Runner 全局并发上限/)).toBeNull();
  expect(dialog.textContent).not.toMatch(/undefined|NaN/);
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeCliProvider(id: string, name: string, cli_engine: "codex" | "agy" | "codebuddy" | "grok_build" = "codex") {
  return {
    id, name, provider_type: "cli_native" as const, cli_engine,
    base_url: "", light_model: "m-fast", reasoning_model: "m-deep",
    light_thinking_mode: "default" as const, light_reasoning_effort: null,
    reasoning_thinking_mode: "default" as const, reasoning_reasoning_effort: null,
    max_context_tokens: 128000, is_default: false, is_enabled: true,
    credential_configured: true, credential_updated_at: null,
    cli_config: { max_concurrency: 2, timeout_seconds: 180, daily_call_limit: null },
  };
}

it("classifyCLIStatus 按产品口径矩阵区分正常态、离线态与各类错误码", () => {
  const healthyRunner = { enabled: true, healthy: true, engines: [] };
  expect(classifyCLIStatus(healthyRunner, { isPending: true, isError: false, error: null })).toEqual({
    label: "正在检测…", tone: "neutral", failed: false, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: false, error: null,
    data: { installed: false, version: null, authenticated: false },
  })).toEqual({
    label: "CLI 未安装", tone: "warning", failed: false, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: false, error: null,
    data: { installed: true, version: "1.0.0", authenticated: true },
  })).toEqual({
    label: "已登录", tone: "success", failed: false, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: false, error: null,
    data: { installed: true, version: "1.0.0", authenticated: false },
  })).toEqual({
    label: "未登录", tone: "neutral", failed: false, refreshRunnerOnRetry: false,
  });

  expect(classifyCLIStatus(
    { enabled: true, healthy: false, code: "CLI_RUNNER_TIMEOUT", engines: [] },
    { isPending: false, isError: false, error: null },
  )).toEqual({
    label: "检测超时", tone: "warning", detail: "Runner 响应超时，请稍后重新检测。",
    failed: true, refreshRunnerOnRetry: true,
  });
  expect(classifyCLIStatus(
    { enabled: false, healthy: false, engines: [] },
    { isPending: false, isError: false, error: null },
  )).toEqual({
    label: "Runner 未连接", tone: "warning", detail: "尚未启用 CLI Runner。",
    failed: true, refreshRunnerOnRetry: true,
  });
  expect(classifyCLIStatus(
    { enabled: true, healthy: false, code: "CLI_RUNNER_DISABLED", engines: [] },
    { isPending: false, isError: false, error: null },
  )).toEqual({
    label: "Runner 未连接", tone: "warning", detail: "尚未启用 CLI Runner。",
    failed: true, refreshRunnerOnRetry: true,
  });
  expect(classifyCLIStatus(
    { enabled: true, healthy: false, code: "CLI_RUNNER_UNAVAILABLE", engines: [] },
    { isPending: false, isError: false, error: null },
  )).toEqual({
    label: "Runner 未连接", tone: "warning", detail: "无法连接 CLI Runner，请检查内部服务配置。",
    failed: true, refreshRunnerOnRetry: true,
  });

  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true,
    error: new ApiError(503, "CLI_RUNNER_UNAVAILABLE", "无法连接 CLI Runner，请检查内部服务配置。"),
  })).toEqual({
    label: "Runner 未连接", tone: "warning", detail: "无法连接 CLI Runner，请检查内部服务配置。",
    failed: true, refreshRunnerOnRetry: true,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true,
    error: new ApiError(503, "CLI_RUNNER_DISABLED", "尚未启用 CLI Runner。"),
  })).toEqual({
    label: "Runner 未连接", tone: "warning", detail: "尚未启用 CLI Runner。",
    failed: true, refreshRunnerOnRetry: true,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true,
    error: new ApiError(503, "CLI_RUNNER_BUSY", "CLI Runner 正忙，请稍后重试。"),
  })).toEqual({
    label: "Runner 正忙", tone: "warning", detail: "CLI Runner 正忙，请稍后重试。",
    failed: true, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true,
    error: new ApiError(504, "CLI_RUNNER_TIMEOUT", "原生 CLI 调用超时。"),
  })).toEqual({
    label: "检测超时", tone: "warning", detail: "原生 CLI 调用超时。",
    failed: true, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true,
    error: new ApiError(502, "CLI_EXECUTION_FAILED", "原生 CLI 未能完成调用。"),
  })).toEqual({
    label: "检测失败", tone: "warning", detail: "原生 CLI 未能完成调用。",
    failed: true, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true,
    error: new ApiError(503, "CLI_BINARY_MISSING", "Runner 未安装该 CLI。"),
  })).toEqual({
    label: "检测失败", tone: "warning", detail: "Runner 未安装该 CLI。",
    failed: true, refreshRunnerOnRetry: false,
  });
  expect(classifyCLIStatus(healthyRunner, {
    isPending: false, isError: true, error: new TypeError("Failed to fetch"),
  })).toEqual({
    label: "检测失败", tone: "warning", detail: "无法连接到邸报，请检查网络后重试。",
    failed: true, refreshRunnerOnRetry: false,
  });
});

it("按真实错误码分级展示 CLI 状态并区分重新检测行为", async () => {
  const user = userEvent.setup();
  let capabilityCalls = 0;
  let unavailableStatusCalls = 0;
  let unavailableRecovered = false;
  const providers = [
    makeCliProvider("p-busy", "繁忙服务", "codex"),
    makeCliProvider("p-timeout", "超时服务", "agy"),
    makeCliProvider("p-exec", "执行失败服务", "codebuddy"),
    makeCliProvider("p-missing", "缺失二进制服务", "grok_build"),
    makeCliProvider("p-net", "断网服务", "codex"),
    makeCliProvider("p-unavail", "不可达服务", "agy"),
    makeCliProvider("p-disabled", "未启用服务", "codebuddy"),
  ];
  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      capabilityCalls++;
      return Response.json({
        enabled: true, healthy: true, max_concurrency: 4,
        engines: [
          { engine: "codex", installed: true, version: "1.2.3" },
          { engine: "agy", installed: true, version: "1.0.0" },
        ],
      });
    }
    if (path.endsWith("/updates")) return Response.json({ enabled: true, healthy: true, engines: [] });
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json(providers);
    if (path.includes("/p-busy/cli-auth/status")) {
      return Response.json({ error: { code: "CLI_RUNNER_BUSY", message: "CLI Runner 正忙，请稍后重试。" } }, { status: 503 });
    }
    if (path.includes("/p-timeout/cli-auth/status")) {
      return Response.json({ error: { code: "CLI_RUNNER_TIMEOUT", message: "原生 CLI 调用超时。" } }, { status: 504 });
    }
    if (path.includes("/p-exec/cli-auth/status")) {
      return Response.json({ error: { code: "CLI_EXECUTION_FAILED", message: "原生 CLI 未能完成调用。" } }, { status: 502 });
    }
    if (path.includes("/p-missing/cli-auth/status")) {
      return Response.json({ error: { code: "CLI_BINARY_MISSING", message: "Runner 未安装该 CLI。" } }, { status: 503 });
    }
    if (path.includes("/p-net/cli-auth/status")) {
      throw new TypeError("Failed to fetch");
    }
    if (path.includes("/p-unavail/cli-auth/status")) {
      unavailableStatusCalls++;
      if (unavailableRecovered) return Response.json({ installed: true, version: "1.0.0", authenticated: true });
      return Response.json({ error: { code: "CLI_RUNNER_UNAVAILABLE", message: "无法连接 CLI Runner，请检查内部服务配置。" } }, { status: 503 });
    }
    if (path.includes("/p-disabled/cli-auth/status")) {
      return Response.json({ error: { code: "CLI_RUNNER_DISABLED", message: "尚未启用 CLI Runner。" } }, { status: 503 });
    }
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="err-matrix" /></FeedbackProvider></QueryClientProvider>);

  const list = await screen.findByRole("list", { name: "对话模型服务列表" });
  const rowOf = (name: string) => {
    const row = within(list).getAllByRole("listitem").find((el) => within(el).queryByText(name));
    if (!row) throw new Error(`missing row ${name}`);
    return row;
  };

  const busyRow = rowOf("繁忙服务");
  expect(await within(busyRow).findByText("Runner 正忙")).toBeVisible();
  expect(within(busyRow).getByText("CLI Runner 正忙，请稍后重试。")).toBeVisible();
  expect(within(busyRow).queryByText("Runner 未连接")).toBeNull();
  expect(within(busyRow).getByRole("button", { name: "网页连接登录" })).toBeDisabled();
  expect(within(busyRow).getByRole("button", { name: "注销凭据" })).toBeDisabled();
  expect(within(busyRow).getByRole("button", { name: "重新检测" })).toBeEnabled();

  const timeoutRow = rowOf("超时服务");
  expect(await within(timeoutRow).findByText("检测超时")).toBeVisible();
  expect(within(timeoutRow).getByText("原生 CLI 调用超时。")).toBeVisible();
  expect(within(timeoutRow).queryByText("Runner 未连接")).toBeNull();
  expect(within(timeoutRow).getByRole("button", { name: "网页连接登录" })).toBeDisabled();
  expect(within(timeoutRow).getByRole("button", { name: "注销凭据" })).toBeDisabled();

  const execRow = rowOf("执行失败服务");
  expect(await within(execRow).findByText("检测失败")).toBeVisible();
  expect(within(execRow).getByText("原生 CLI 未能完成调用。")).toBeVisible();
  expect(within(execRow).queryByText("Runner 未连接")).toBeNull();

  const missingRow = rowOf("缺失二进制服务");
  expect(await within(missingRow).findByText("检测失败")).toBeVisible();
  expect(within(missingRow).getByText("Runner 未安装该 CLI。")).toBeVisible();
  expect(within(missingRow).queryByText("Runner 未连接")).toBeNull();

  const netRow = rowOf("断网服务");
  expect(await within(netRow).findByText("检测失败")).toBeVisible();
  expect(within(netRow).getByText("无法连接到邸报，请检查网络后重试。")).toBeVisible();
  expect(within(netRow).queryByText("Runner 未连接")).toBeNull();

  const disabledRow = rowOf("未启用服务");
  expect(await within(disabledRow).findByText("Runner 未连接")).toBeVisible();
  expect(within(disabledRow).getByText("尚未启用 CLI Runner。")).toBeVisible();

  const unavailRow = rowOf("不可达服务");
  expect(await within(unavailRow).findByText("Runner 未连接")).toBeVisible();
  expect(within(unavailRow).getByText("无法连接 CLI Runner，请检查内部服务配置。")).toBeVisible();

  // 单服务 CLI_RUNNER_UNAVAILABLE 点击「重新检测」同时刷新 Runner 能力并重检状态。
  const capsBefore = capabilityCalls;
  const statusBefore = unavailableStatusCalls;
  unavailableRecovered = true;
  await user.click(within(unavailRow).getByRole("button", { name: "重新检测" }));
  expect(await within(unavailRow).findByText("已登录")).toBeVisible();
  expect(capabilityCalls).toBe(capsBefore + 1);
  expect(unavailableStatusCalls).toBeGreaterThan(statusBefore);
  expect(within(unavailRow).getByRole("button", { name: "注销凭据" })).toBeEnabled();
});

it("陈旧缓存失败态禁用操作并隐藏旧版本，重试呈现加载态并在恢复后切换状态", async () => {
  const user = userEvent.setup();
  const queryClient = new QueryClient();
  let mode: "ok-auth" | "busy" | "pending-unauth" = "ok-auth";
  let pendingRetry = deferred<Response>();
  let capabilityCalls = 0;

  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      capabilityCalls++;
      return Response.json({
        enabled: true, healthy: true, max_concurrency: 2,
        engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
      });
    }
    if (path.endsWith("/updates")) return Response.json({ enabled: true, healthy: true, engines: [] });
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([makeCliProvider("p1", "主订阅", "codex")]);
    if (path.endsWith("/cli-auth/status")) {
      if (mode === "ok-auth") return Response.json({ installed: true, version: "1.2.3", authenticated: true });
      if (mode === "busy") {
        return Response.json({ error: { code: "CLI_RUNNER_BUSY", message: "CLI Runner 正忙，请稍后重试。" } }, { status: 503 });
      }
      return pendingRetry.promise;
    }
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={queryClient}><FeedbackProvider><LLMProviders userId="stale-case" /></FeedbackProvider></QueryClientProvider>);

  const list = await screen.findByRole("list", { name: "对话模型服务列表" });
  const row = within(list).getByRole("listitem");
  expect(await within(row).findByText("已登录")).toBeVisible();
  expect(within(row).getByText("codex 1.2.3")).toBeVisible();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeEnabled();
  expect(within(row).getByRole("button", { name: "网页连接登录" })).toBeDisabled();

  // 先前检测成功后再次刷新报 CLI_RUNNER_BUSY：陈旧缓存不得放行操作或显示过期版本号。
  mode = "busy";
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["admin", "cli-auth", "stale-case"] });
  });
  expect(await within(row).findByText("Runner 正忙")).toBeVisible();
  expect(within(row).getByText("CLI Runner 正忙，请稍后重试。")).toBeVisible();
  expect(within(row).queryByText("Runner 未连接")).toBeNull();
  expect(within(row).queryByText("codex 1.2.3")).toBeNull();
  expect(within(row).getByRole("button", { name: "网页连接登录" })).toBeDisabled();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeDisabled();

  // 点击「重新检测」呈现加载态且不额外拉取 capabilities。
  const capsBeforeRetry = capabilityCalls;
  mode = "pending-unauth";
  pendingRetry = deferred<Response>();
  await user.click(within(row).getByRole("button", { name: "重新检测" }));
  const loadingBtn = await within(row).findByRole("button", { name: "正在检测…" });
  expect(loadingBtn).toBeDisabled();
  expect(loadingBtn).toHaveAttribute("aria-busy", "true");
  expect(within(row).getByRole("button", { name: "网页连接登录" })).toBeDisabled();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeDisabled();
  expect(capabilityCalls).toBe(capsBeforeRetry);

  // 恢复成功后切换为「未登录」并重新放行对应操作。
  pendingRetry.resolve(Response.json({ installed: true, version: "1.2.4", authenticated: false }));
  expect(await within(row).findByText("未登录")).toBeVisible();
  expect(within(row).getByText("codex 1.2.4")).toBeVisible();
  expect(within(row).getByRole("button", { name: "网页连接登录" })).toBeEnabled();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeEnabled();
  expect(within(row).queryByRole("button", { name: "重新检测" })).toBeNull();
});

it("Runner 级超时在列表、运行环境卡片与编辑抽屉均展示超时语义并支持重试恢复", async () => {
  const user = userEvent.setup();
  let runnerState: "timeout" | "pending-recover" | "healthy" = "timeout";
  let pendingCapabilities = deferred<Response>();

  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      if (runnerState === "timeout") {
        return Response.json({ enabled: true, healthy: false, max_concurrency: null, code: "CLI_RUNNER_TIMEOUT", engines: [] });
      }
      if (runnerState === "pending-recover") return pendingCapabilities.promise;
      return Response.json({
        enabled: true, healthy: true, max_concurrency: 3,
        engines: [{ engine: "codex", installed: true, version: "1.5.0" }],
      });
    }
    if (path.endsWith("/updates")) {
      return Response.json({
        enabled: true, healthy: runnerState === "healthy",
        code: runnerState === "healthy" ? null : "CLI_RUNNER_TIMEOUT",
        engines: [],
      });
    }
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/presets")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([makeCliProvider("p1", "超时订阅", "codex")]);
    if (path.endsWith("/cli-auth/status")) {
      if (runnerState !== "healthy") {
        return Response.json({ error: { code: "CLI_RUNNER_TIMEOUT", message: "原生 CLI 调用超时。" } }, { status: 504 });
      }
      return Response.json({ installed: true, version: "1.5.0", authenticated: true });
    }
    if (path.endsWith("/models")) return Response.json({ models: ["m-fast", "m-deep"] });
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="runner-timeout" /></FeedbackProvider></QueryClientProvider>);

  const runtimeCard = await screen.findByRole("region", { name: "原生 CLI 运行环境" });
  expect(await within(runtimeCard).findByText("Runner 响应超时，请重新检测。")).toBeVisible();
  expect(within(runtimeCard).queryByText("无法连接 Runner，请重新检测。")).toBeNull();

  const list = await screen.findByRole("list", { name: "对话模型服务列表" });
  const row = within(list).getByRole("listitem");
  expect(await within(row).findByText("检测超时")).toBeVisible();
  expect(within(row).getByText("Runner 响应超时，请稍后重新检测。")).toBeVisible();
  expect(within(row).queryByText("Runner 未连接")).toBeNull();
  expect(within(row).getByRole("button", { name: "网页连接登录" })).toBeDisabled();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeDisabled();

  // 打开编辑抽屉验证 CLI 引擎帮助文案区分超时与离线。
  await user.click(within(row).getByRole("button", { name: "编辑 超时订阅" }));
  const dialog = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  expect(await within(dialog).findByText("Runner 响应超时")).toBeVisible();
  expect(within(dialog).queryByText("无法连接 Runner")).toBeNull();
  await user.click(within(dialog).getByRole("button", { name: "取消" }));

  // 点击列表行「重新检测」刷新 Runner 能力，呈现加载态并在恢复后自动重检状态切为「已登录」。
  runnerState = "pending-recover";
  pendingCapabilities = deferred<Response>();
  await user.click(within(row).getByRole("button", { name: "重新检测" }));
  const loadingBtn = await within(row).findByRole("button", { name: "正在检测…" });
  expect(loadingBtn).toBeDisabled();
  expect(loadingBtn).toHaveAttribute("aria-busy", "true");

  runnerState = "healthy";
  pendingCapabilities.resolve(Response.json({
    enabled: true, healthy: true, max_concurrency: 3,
    engines: [{ engine: "codex", installed: true, version: "1.5.0" }],
  }));
  expect(await within(row).findByText("已登录")).toBeVisible();
  expect(within(row).getByText("codex 1.5.0")).toBeVisible();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeEnabled();
});

it("CLIRuntimeCard 升级轮询返回超时离线时保留超时语义，普通离线维持既有文案", async () => {
  const queryClient = new QueryClient();
  let upgradeCode: string | null = "CLI_RUNNER_TIMEOUT";

  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      return Response.json({ enabled: true, healthy: true, max_concurrency: 2, engines: [] });
    }
    if (path.endsWith("/updates")) {
      return Response.json({
        enabled: true, healthy: true,
        engines: [{
          engine: "codex", current_version: "1.0.0", target_version: "2.0.0",
          update_available: true, check_error: null,
          upgrade: { status: "running", previous_version: "1.0.0", current_version: "1.0.0", target_version: "2.0.0", error_message: null },
        }],
      });
    }
    if (path.endsWith("/upgrades")) {
      return Response.json({ enabled: true, healthy: false, code: upgradeCode, engines: [] });
    }
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([]);
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={queryClient}><FeedbackProvider><LLMProviders userId="upgrade-timeout" /></FeedbackProvider></QueryClientProvider>);

  const card = await screen.findByRole("region", { name: "原生 CLI 运行环境" });
  expect(await within(card).findByText("升级中")).toBeVisible();

  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["admin", "cli-updates", "upgrade-timeout"] });
  });
  expect(await within(card).findByText("Runner 响应超时，请重新检测。")).toBeVisible();

  // 当接口返回普通离线（无 timeout code）时，维持既有文案确保回归兼容。
  upgradeCode = null;
  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) return Response.json({ enabled: true, healthy: false, engines: [] });
    if (path.includes("/updates")) return Response.json({ enabled: true, healthy: false, engines: [] });
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([]);
    return Response.json({ auto_enrich_enabled: true });
  }));
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["admin", "cli-updates", "upgrade-timeout"] });
  });
  expect(await within(card).findByText("无法连接 Runner，请重新检测。")).toBeVisible();
});

it("ProviderEditor 认证重试呈现加载态，且满载推理下 status 200 与 models 503 仍展开配置表单", async () => {
  const user = userEvent.setup();
  let statusMode: "fail" | "pending" | "ok" = "fail";
  let pendingStatus = deferred<Response>();
  let savedPayload: Record<string, unknown> | undefined;

  vi.stubGlobal("fetch", vi.fn(async (input, init) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      return Response.json({
        enabled: true, healthy: true, max_concurrency: 4,
        engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
      });
    }
    if (path.endsWith("/updates")) return Response.json({ enabled: true, healthy: true, engines: [] });
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([makeCliProvider("p1", "满载服务", "codex")]);
    if (path.endsWith("/cli-auth/status")) {
      if (statusMode === "fail") {
        return Response.json({ error: { code: "CLI_RUNNER_TIMEOUT", message: "原生 CLI 调用超时。" } }, { status: 504 });
      }
      if (statusMode === "pending") return pendingStatus.promise;
      return Response.json({ installed: true, version: "1.2.3", authenticated: true });
    }
    if (path.endsWith("/models")) {
      return Response.json({ error: { code: "CLI_RUNNER_BUSY", message: "CLI Runner 正忙，请稍后重试。" } }, { status: 503 });
    }
    if (path.endsWith("/llm-providers/p1") && init?.method === "PATCH") {
      savedPayload = JSON.parse(String(init.body));
      return Response.json({ id: "p1", ...savedPayload });
    }
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="editor-load" /></FeedbackProvider></QueryClientProvider>);

  await user.click(await screen.findByRole("button", { name: "编辑 满载服务" }));
  const dialog = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  expect(await within(dialog).findByText("原生 CLI 调用超时。")).toBeVisible();

  // 点击抽屉内「重新检测」呈现加载态，恢复后进入完整配置表单。
  statusMode = "pending";
  pendingStatus = deferred<Response>();
  await user.click(within(dialog).getByRole("button", { name: "重新检测" }));
  const retryBtn = await within(dialog).findByRole("button", { name: "正在检测…" });
  expect(retryBtn).toBeDisabled();
  expect(retryBtn).toHaveAttribute("aria-busy", "true");

  statusMode = "ok";
  pendingStatus.resolve(Response.json({ installed: true, version: "1.2.3", authenticated: true }));

  // 即使 /models 返回 503 CLI_RUNNER_BUSY，编辑表单依然完整展开并允许手工输入模型 ID 与保存。
  expect(await within(dialog).findByText(/CLI Runner 正忙，请稍后重试。 可重试或手工输入模型 ID。/)).toBeVisible();
  const lightInput = within(dialog).getByRole("textbox", { name: "轻量模型" });
  expect(lightInput).toHaveValue("m-fast");
  await user.clear(lightInput);
  await user.type(lightInput, "manual-fast");
  await user.click(within(dialog).getByRole("button", { name: "保存对话模型服务" }));
  expect(savedPayload).toMatchObject({ light_model: "manual-fast", reasoning_model: "m-deep" });
});

it("首次状态检测失败点击重新检测保持按钮加载态，且 CLIRuntimeCard 区分 ApiError 超时与离线", async () => {
  const user = userEvent.setup();
  let statusCalls = 0;
  const retryResponse = deferred<Response>();

  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) {
      return Response.json({
        enabled: true, healthy: true, max_concurrency: 2,
        engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
      });
    }
    if (path.endsWith("/updates")) {
      return Response.json({ error: { code: "CLI_RUNNER_TIMEOUT", message: "原生 CLI 调用超时。" } }, { status: 504 });
    }
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([makeCliProvider("p1", "首次失败订阅", "codex")]);
    if (path.endsWith("/cli-auth/status")) {
      statusCalls++;
      if (statusCalls === 1) {
        return Response.json({ error: { code: "CLI_RUNNER_BUSY", message: "CLI Runner 正忙，请稍后重试。" } }, { status: 503 });
      }
      return retryResponse.promise;
    }
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="first-err" /></FeedbackProvider></QueryClientProvider>);

  const card = await screen.findByRole("region", { name: "原生 CLI 运行环境" });
  expect(await within(card).findByText("Runner 响应超时，请重新检测。")).toBeVisible();

  const list = await screen.findByRole("list", { name: "对话模型服务列表" });
  const row = within(list).getByRole("listitem");
  expect(await within(row).findByText("Runner 正忙")).toBeVisible();

  await user.click(within(row).getByRole("button", { name: "重新检测" }));
  const loadingBtn = await within(row).findByRole("button", { name: "正在检测…" });
  expect(loadingBtn).toBeDisabled();
  expect(loadingBtn).toHaveAttribute("aria-busy", "true");

  retryResponse.resolve(Response.json({ installed: true, version: "1.2.3", authenticated: true }));
  expect(await within(row).findByText("已登录")).toBeVisible();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeEnabled();
});

it("Runner 未启用与普通离线时在列表和编辑抽屉保持各自语义，离线后陈旧缓存也禁止误操作", async () => {
  const user = userEvent.setup();
  const queryClient = new QueryClient();
  let runnerPayload: Record<string, unknown> = {
    enabled: true, healthy: true, max_concurrency: 2,
    engines: [{ engine: "codex", installed: true, version: "1.2.3" }],
  };

  vi.stubGlobal("fetch", vi.fn(async (input) => {
    const path = String(input);
    if (path.endsWith("/capabilities")) return Response.json(runnerPayload);
    if (path.endsWith("/updates")) return Response.json({ enabled: Boolean(runnerPayload.enabled), healthy: Boolean(runnerPayload.healthy), engines: [] });
    if (path.endsWith("/embedding-providers")) return Response.json([]);
    if (path.endsWith("/llm-providers")) return Response.json([makeCliProvider("p1", "状态订阅", "codex")]);
    if (path.endsWith("/cli-auth/status")) {
      if (!runnerPayload.healthy) {
        return Response.json({ error: { code: runnerPayload.enabled ? "CLI_RUNNER_UNAVAILABLE" : "CLI_RUNNER_DISABLED", message: "无法连接 CLI Runner，请检查内部服务配置。" } }, { status: 503 });
      }
      return Response.json({ installed: true, version: "1.2.3", authenticated: true });
    }
    if (path.endsWith("/models")) return Response.json({ models: ["m-fast", "m-deep"] });
    return Response.json({ auto_enrich_enabled: true });
  }));

  render(<QueryClientProvider client={queryClient}><FeedbackProvider><LLMProviders userId="runner-offline-stale" /></FeedbackProvider></QueryClientProvider>);

  const list = await screen.findByRole("list", { name: "对话模型服务列表" });
  const row = within(list).getByRole("listitem");
  expect(await within(row).findByText("已登录")).toBeVisible();
  expect(within(row).getByText("codex 1.2.3")).toBeVisible();

  // Runner 变为普通离线后，即便缓存曾为已登录也隐藏版本号并禁用操作，编辑抽屉提示「无法连接 Runner」。
  runnerPayload = { enabled: true, healthy: false, max_concurrency: null, code: "CLI_RUNNER_UNAVAILABLE", engines: [] };
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["admin", "cli-runner", "runner-offline-stale"] });
  });
  expect(await within(row).findByText("Runner 未连接")).toBeVisible();
  expect(within(row).getByText("无法连接 CLI Runner，请检查内部服务配置。")).toBeVisible();
  expect(within(row).queryByText("codex 1.2.3")).toBeNull();
  expect(within(row).getByRole("button", { name: "网页连接登录" })).toBeDisabled();
  expect(within(row).getByRole("button", { name: "注销凭据" })).toBeDisabled();

  await user.click(within(row).getByRole("button", { name: "编辑 状态订阅" }));
  let dialog = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  expect(await within(dialog).findByText("无法连接 Runner")).toBeVisible();
  await user.click(within(dialog).getByRole("button", { name: "取消" }));

  // Runner 变为未启用后，列表提示「尚未启用 CLI Runner。」，编辑抽屉提示「Runner 尚未启用或状态未知」。
  runnerPayload = { enabled: false, healthy: false, max_concurrency: null, engines: [] };
  await act(async () => {
    await queryClient.invalidateQueries({ queryKey: ["admin", "cli-runner", "runner-offline-stale"] });
  });
  expect(await within(row).findByText("尚未启用 CLI Runner。")).toBeVisible();
  await user.click(within(row).getByRole("button", { name: "编辑 状态订阅" }));
  dialog = await screen.findByRole("dialog", { name: "编辑对话模型服务" });
  expect(await within(dialog).findByText("Runner 尚未启用或状态未知")).toBeVisible();
  await user.click(within(dialog).getByRole("button", { name: "取消" }));
});
