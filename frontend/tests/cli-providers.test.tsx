import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { LLMProviders } from "../src/features/admin/LLMProviders";

afterEach(() => vi.unstubAllGlobals());

it("Runner 离线时同时展示已保存的 CLI 向量绑定和 HTTP 服务", async () => {
  vi.stubGlobal("fetch", vi.fn(async (path) => {
    if (String(path).endsWith("/capabilities")) return Response.json({ enabled: true, healthy: false, engines: [] });
    if (String(path).endsWith("/llm-providers")) return Response.json([
      { id: "1", name: "订阅", provider_type: "cli_native", cli_engine: "agy", embedding_provider_name: "检索向量" },
      { id: "2", name: "检索向量", provider_type: "openai_compatible", base_url: "https://example.test/v1" },
    ]);
    return Response.json({ auto_enrich_enabled: true });
  }));
  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider><LLMProviders userId="fixture" /></FeedbackProvider></QueryClientProvider>);
  expect(await screen.findByText("原生 CLI · agy")).toBeVisible();
  expect(screen.getByText("向量 · 检索向量")).toBeVisible();
  expect(screen.getByText("Runner 未连接")).toBeVisible();
  expect(screen.getByText("https://example.test/v1")).toBeVisible();
});
