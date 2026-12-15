import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Link, RouterProvider } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { ApiKeysPanel } from "../src/features/settings/ApiKeysPanel";
import { SettingsPage } from "../src/features/settings/SettingsPage";
import type { ApiKey } from "../src/api/apiKeys";
import { FIXTURE_USER } from "./fixtures/drift";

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
  const closeAndClear = dialog.getByRole("button", { name: "关闭并清除密钥" });
  expect(closeAndClear).toHaveAttribute("data-variant", "danger");
  await user.click(dialog.getByRole("button", { name: "返回密钥" }));
  expect(screen.getByRole("button", { name: "复制密钥" })).toHaveFocus();
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: "关闭并清除密钥" }));
  await waitFor(() => expect(opener).toHaveFocus());
  expect(screen.queryByLabelText("完整密钥")).toBeNull();
  expect(JSON.stringify(client.getQueryData(["api-keys", "fixture-user"]))).not.toContain(placeholder);
  expect(client.getMutationCache().getAll()).toHaveLength(0);

  const revoke = await screen.findByRole("button", { name: "吊销 本地脚本" });
  expect(revoke).toHaveAttribute("data-variant", "danger-ghost");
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

it("个人设置使用公共 Tabs 手动激活、保留草稿并统一危险操作语义", async () => {
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
    const path = String(input);
    if (path.endsWith("/api-keys")) {
      return Promise.resolve(Response.json([{
        id: "k1", name: "同步脚本", key_prefix: "crk_abcd1234",
        scopes: ["read:articles", "read:reports"], status: "active",
        created_at: "2026-01-01T00:00:00Z", expires_at: null,
        last_used_at: null, last_used_ip: null, revoked_at: null,
      }]));
    }
    if (path.endsWith("/oauth/identities")) {
      return Promise.resolve(Response.json([{
        id: "id-1", provider_slug: "feishu", provider_type: "feishu",
        external_subject: "sub-1", external_name: "测试成员", external_email: "member@example.com",
        created_at: "2026-01-01T00:00:00Z", last_login_at: "2026-01-02T00:00:00Z",
      }]));
    }
    if (path.endsWith("/oauth/providers")) {
      return Promise.resolve(Response.json([
        { slug: "feishu", provider_type: "feishu", display_name: "企业飞书" },
      ]));
    }
    return Promise.resolve(Response.json([]));
  }));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([
    {
      path: "/settings",
      element: (
        <>
          <Link to="/reader">前往阅读器</Link>
          <SettingsPage user={FIXTURE_USER} />
        </>
      ),
    },
    { path: "/reader", element: <p>阅读器页面</p> },
  ], { initialEntries: ["/settings?tab=profile"] });

  const user = userEvent.setup();
  render(
    <QueryClientProvider client={client}>
      <FeedbackProvider>
        <RouterProvider router={router} />
      </FeedbackProvider>
    </QueryClientProvider>,
  );

  // 公共 Tabs 类名生效，不再存在旧 .settings-tabs
  const tablist = screen.getByRole("tablist", { name: "个人设置" });
  expect(tablist).toHaveClass("tabs-list");
  expect(tablist).not.toHaveClass("settings-tabs");
  const profileTab = screen.getByRole("tab", { name: "个人资料与密码" });
  const keysTab = screen.getByRole("tab", { name: "API Key 与接入" });
  const connTab = screen.getByRole("tab", { name: "外部账号绑定" });
  expect(profileTab).toHaveClass("tabs-trigger");
  expect(profileTab).toHaveAttribute("aria-selected", "true");

  // 修改个人资料草稿
  const nameInput = screen.getByLabelText(/^显示名称/);
  await user.clear(nameInput);
  await user.type(nameInput, "未保存草稿名称");

  // 手动激活模式：ArrowRight 仅移动焦点，不立即切换面板，Enter 才激活并同步 URL
  await user.click(profileTab);
  await user.keyboard("{ArrowRight}");
  await waitFor(() => expect(keysTab).toHaveFocus());
  expect(profileTab).toHaveAttribute("aria-selected", "true");
  expect(router.state.location.search).toBe("?tab=profile");

  await user.keyboard("{Enter}");
  expect(keysTab).toHaveAttribute("aria-selected", "true");
  expect(router.state.location.search).toBe("?tab=api-keys");
  const revokeBtn = await screen.findByRole("button", { name: "吊销 同步脚本" });
  expect(revokeBtn).toHaveAttribute("data-variant", "danger-ghost");

  // 切到外部账号绑定并校验解绑危险语义
  await user.click(connTab);
  expect(router.state.location.search).toBe("?tab=connections");
  const unbindBtn = await screen.findByRole("button", { name: "解绑 企业飞书" });
  expect(unbindBtn).toHaveAttribute("data-variant", "danger-ghost");

  // 切回个人资料，forceMount 保留未保存草稿
  await user.click(profileTab);
  expect(screen.getByLabelText(/^显示名称/)).toHaveValue("未保存草稿名称");

  // 离开未保存页面时，放弃确认按钮为实心 danger
  await user.click(screen.getByRole("link", { name: "前往阅读器" }));
  const leaveDialog = within(await screen.findByRole("dialog", { name: "离开个人设置" }));
  const leaveBtn = leaveDialog.getByRole("button", { name: "放弃修改并离开" });
  expect(leaveBtn).toHaveAttribute("data-variant", "danger");
  await user.click(leaveBtn);
  expect(await screen.findByText("阅读器页面")).toBeVisible();
});
