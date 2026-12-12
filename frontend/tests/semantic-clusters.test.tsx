import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { User } from "../src/api/accounts";
import { clusterDetailQuery } from "../src/api/clusters";
import { listQuery, relatedQuery } from "../src/api/reader";
import { wallClustersQuery } from "../src/api/wall";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { LLMProviders } from "../src/features/admin/LLMProviders";

afterEach(() => vi.unstubAllGlobals());

it("将去重条件传给列表接口，并按账号隔离语义查询缓存", async () => {
  const fetch = vi.fn(async () => Response.json({ items: [] }));
  vi.stubGlobal("fetch", fetch);
  const a = { id: "a", preferred_lang: "zh-CN" } as User;
  const b = { ...a, id: "b" };
  const controller = new AbortController();
  const query = listQuery(a, { dedupe_clusters: true }, "published_desc", 1, 20);
  await query.queryFn({ signal: controller.signal });
  expect(fetch.mock.calls[0]).toEqual(expect.arrayContaining([expect.stringContaining("dedupe_clusters=true")]));
  expect(query.queryKey).not.toEqual(listQuery(a, {}, "published_desc", 1, 20).queryKey);
  expect(relatedQuery(a, "article").queryKey).not.toEqual(relatedQuery(b, "article").queryKey);
  expect(clusterDetailQuery(a, "event").queryKey).not.toEqual(clusterDetailQuery(b, "event").queryKey);
  expect(wallClustersQuery(a, "72h").queryKey).not.toEqual(wallClustersQuery(b, "72h").queryKey);
});

it("向量接口不受支持时仍展示聊天模型连通成功", async () => {
  vi.stubGlobal("fetch", vi.fn(async (path: string) => {
    const vector = path.includes("/embedding-providers");
    if (path.endsWith("/test")) return Response.json(vector
      ? { ok: false, status: "unsupported", latency_ms: 9 } : { ok: true, latency_ms: 5 });
    if (!path.endsWith("-providers")) return Response.json({});
    return Response.json([{ id: "provider", name: "本地模拟模型", base_url: "https://fixture.example/v1",
      ...(vector ? { embedding_model: "legacy" } : { light_model: "chat", reasoning_model: "chat" }),
      is_enabled: true, is_default: true, credential_configured: false }]);
  }));
  render(<QueryClientProvider client={new QueryClient()}>
    <FeedbackProvider><LLMProviders userId="a" /></FeedbackProvider>
  </QueryClientProvider>);
  expect(await screen.findByText("向量 · legacy")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "测试连接" }));
  expect(await screen.findByText("聊天模型连接成功 · 5 ms")).toBeVisible();
  expect(screen.queryByText(/服务商未提供兼容的向量接口/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "测试连接 向量服务 本地模拟模型" }));
  expect(await screen.findByText(/服务商未提供兼容的向量接口/)).toBeVisible();
});
