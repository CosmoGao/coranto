import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { formatBuildVersion, versionKey, versionQuery } from "../src/api/system";
import { PublicShell } from "../src/components/layout/AppShell";

afterEach(() => vi.unstubAllGlobals());

it.each([
  ["v0.1.0", "1a2b3c4", "Coranto v0.1.0"],
  ["v12345678901234567890123456789012.1.0", "", "Coranto v12345678901234567890123456789012.1.0"],
  ["main", "1A2B3C4D5E6F", "Coranto main 1a2b3c4"],
  ["main", "", "Coranto main"],
  ["main", "unknown", "Coranto main"],
  ["main", "abcdef0\n", "Coranto main"],
  ["dev", "/home/builder", "Coranto dev"],
  ["../../build/path", "1a2b3c4", "Coranto"],
  ["a..b", "1a2b3c4", "Coranto"],
  ["a\\b", "", "Coranto"],
  ["main\n", "", "Coranto"],
  ["a".repeat(33), "", "Coranto"],
  ["Unknown", "", "Coranto"],
  ["", "", "Coranto"],
])("格式化版本 %j 和提交 %j", (version, commit, expected) => {
  expect(formatBuildVersion({ version, commit })).toBe(expected);
});

it("公开脚注在版本未加载或返回 503 时显示产品名", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 503 }));
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><PublicShell>登录</PublicShell></QueryClientProvider>);

  const label = screen.getByTestId("public-build-version");
  expect(label).toHaveTextContent(/^Coranto$/);
  await waitFor(() => expect(client.getQueryState(versionKey)?.status).toBe("error"));
  expect(label).toHaveTextContent(/^Coranto$/);
  expect(fetch).toHaveBeenCalledOnce();
  expect(fetch).toHaveBeenCalledWith("/api/v1/version", expect.objectContaining({ method: "GET" }));
  expect(versionQuery.staleTime).toBe(Infinity);
});
