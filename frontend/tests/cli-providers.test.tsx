import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { LLMProviders } from "../src/features/admin/LLMProviders";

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
