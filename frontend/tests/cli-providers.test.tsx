import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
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
