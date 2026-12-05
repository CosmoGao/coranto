import { afterEach, expect, it, vi } from "vitest";
import { api } from "../src/api/client";

afterEach(() => vi.unstubAllGlobals());

it("修改请求使用同源会话并映射字段错误", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({
    error: { code: "CONFLICT", message: "邮箱已使用。", details: { fields: { email: "邮箱已使用。" } } },
  }), { status: 409 }));
  vi.stubGlobal("fetch", fetch);

  await expect(api("/admin/users", { method: "POST", body: { email: "fixture@example.com" } }))
    .rejects.toMatchObject({ code: "CONFLICT", fields: { email: "邮箱已使用。" } });
  expect(fetch).toHaveBeenCalledWith("/api/v1/admin/users", expect.objectContaining({
    credentials: "same-origin",
    method: "POST",
    headers: { "Content-Type": "application/json" },
  }));
});

it("登出空响应不会尝试解析 JSON", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
  await expect(api("/auth/logout", { method: "POST" })).resolves.toBeUndefined();
});
