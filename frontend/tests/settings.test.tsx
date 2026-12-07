import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { ApiKeysPanel } from "../src/features/settings/ApiKeysPanel";
import type { ApiKey } from "../src/api/apiKeys";

afterEach(() => vi.unstubAllGlobals());

it("校验权限、复制及清除一次性密钥，并确认后吊销", async () => {
  const placeholder = "unit-test-not-a-key";
  const initialKey: ApiKey = {
    id: "fixture-key", name: "本地脚本", key_prefix: "crk_1234abcd",
    scopes: ["read:articles"], status: "active", created_at: "2026-01-01T00:00:00Z",
    expires_at: null, last_used_at: null, last_used_ip: null, revoked_at: null,
  };
  let records: ApiKey[] = [];
  const deleted = vi.fn();
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((_path, options) => {
    if (options?.method === "POST") {
      records = [initialKey];
      return Promise.resolve(Response.json({ ...initialKey, secret_key: placeholder }, { status: 201 }));
    }
    if (options?.method === "DELETE") {
      deleted();
      records = [{ ...initialKey, status: "revoked" }];
      return Promise.resolve(new Response(null, { status: 204 }));
    }
    return Promise.resolve(Response.json(records));
  }));
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  const clipboard = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
  render(<QueryClientProvider client={client}><FeedbackProvider>
    <ApiKeysPanel userId="fixture-user" />
  </FeedbackProvider></QueryClientProvider>);
  await screen.findByRole("heading", { name: "暂无 API Key" });
  const opener = screen.getByRole("button", { name: "创建 API Key" });
  await user.click(opener);
  let dialog = within(screen.getByRole("dialog", { name: "创建 API Key" }));
  await user.type(dialog.getByLabelText(/^密钥名称/), initialKey.name);
  await user.click(dialog.getByRole("button", { name: "创建密钥" }));
  expect(dialog.getByRole("alert")).toHaveTextContent("请选择至少一项权限");
  await user.click(dialog.getByRole("checkbox", { name: "读取文章" }));
  await user.click(dialog.getByRole("button", { name: "创建密钥" }));
  dialog = within(await screen.findByRole("dialog", { name: "API Key 已创建" }));
  expect(dialog.getByLabelText("完整密钥")).toHaveValue(placeholder);
  await user.click(dialog.getByRole("button", { name: "复制密钥" }));
  expect(clipboard).toHaveBeenCalledWith(placeholder);
  await user.keyboard("{Escape}");
  dialog = within(screen.getByRole("dialog", { name: "关闭密钥展示" }));
  await user.click(dialog.getByRole("button", { name: "返回密钥" }));
  expect(screen.getByRole("button", { name: "复制密钥" })).toHaveFocus();
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: "关闭并清除密钥" }));
  await waitFor(() => expect(opener).toHaveFocus());
  expect(screen.queryByLabelText("完整密钥")).toBeNull();
  expect(JSON.stringify(client.getQueryData(["api-keys", "fixture-user"]))).not.toContain(placeholder);
  expect(client.getMutationCache().getAll()).toHaveLength(0);

  const revoke = await screen.findByRole("button", { name: "吊销 本地脚本" });
  await user.click(revoke);
  dialog = within(screen.getByRole("dialog", { name: "吊销 API Key" }));
  expect(dialog.getByRole("button", { name: "取消" })).toHaveFocus();
  await user.click(dialog.getByRole("button", { name: "取消" }));
  expect(deleted).not.toHaveBeenCalled();
  await user.click(revoke);
  await user.click(screen.getByRole("button", { name: "确认吊销" }));
  await screen.findByText("已吊销", { exact: true });
  expect(deleted).toHaveBeenCalledOnce();
});
