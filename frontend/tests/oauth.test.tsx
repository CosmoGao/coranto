import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { sessionKey } from "../src/api/accounts";
import type { OAuthProvider } from "../src/api/oauth";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { OAuthProviders } from "../src/features/admin/OAuthProviders";
import { AuthPage } from "../src/features/auth/AuthPage";
import { ProfileSettings } from "../src/features/settings/ProfileSettings";
import { FIXTURE_USER } from "./fixtures/drift";

const provider = { slug: "feishu", provider_type: "feishu", display_name: "企业飞书" } as const;

function mount(element: ReactNode, path: string) {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "*", element }], { initialEntries: [path] });
  render(<QueryClientProvider client={query}><FeedbackProvider>
    <RouterProvider router={router} />
  </FeedbackProvider></QueryClientProvider>);
  return query;
}

afterEach(() => vi.unstubAllGlobals());

it.each([
  ["email_exists_bind_required", "请先登录已有邸报账号"],
  ["email_conflict_bind_required", "飞书返回的邮箱对应多个邸报账号"],
])("登录时使用站内跳转链接并显示授权错误 %s", async (code, message) => {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((path) => Promise.resolve(
    Response.json(String(path).endsWith("/oauth/providers") ? [provider] : {}),
  )));
  mount(<AuthPage setup={false} next="/settings?tab=profile" />, "/login?oauth_error=" + code);
  const link = await screen.findByRole("link", { name: "使用企业飞书登录" });
  const url = new URL(link.getAttribute("href")!, "https://fixture.example.com");
  expect(url.pathname).toBe("/api/v1/auth/oauth/feishu/start");
  expect(url.searchParams.get("next")).toBe("/settings?tab=profile");
  expect(screen.getByRole("alert")).toHaveTextContent(message);
});

it("空提供商列表保留本地登录界面，忽略任意错误参数", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>(() => Promise.resolve(Response.json([])));
  vi.stubGlobal("fetch", fetch);
  mount(<AuthPage setup={false} />, "/login?oauth_error=__proto__");
  await waitFor(() => expect(fetch).toHaveBeenCalledWith("/api/v1/auth/oauth/providers", expect.anything()));
  expect(screen.getByRole("button", { name: /^登录$/ })).toBeVisible();
  expect(screen.queryByRole("group", { name: "外部账号登录" })).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("初次设置管理员时不读取外部登录提供商，并展示邸报品牌印徽、副标与顶栏紧凑主题控件", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>(() => Promise.resolve(Response.json({})));
  vi.stubGlobal("fetch", fetch);
  mount(<AuthPage setup />, "/setup?oauth_error=invalid_state");
  expect(screen.getByRole("heading", { name: "创建管理员", level: 1 })).toBeVisible();
  expect(screen.getByText("AI Native 多用户信息聚合与情报简报台")).toBeVisible();
  expect(screen.getByText("创建首个账号后，即可邀请成员并分配日配额。")).toBeVisible();
  const seal = document.querySelector(".auth-seal");
  expect(seal).not.toBeNull();
  expect(seal).toHaveAttribute("aria-hidden", "true");
  const themeTrigger = screen.getByRole("combobox", { name: "界面主题" });
  expect(themeTrigger).toHaveAttribute("data-icon-only", "true");
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(fetch.mock.calls.map(([path]) => path)).not.toContain("/api/v1/auth/oauth/providers");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("登录页展示品牌副标与多 OAuth 外部登录分隔及完整按钮列表", async () => {
  const providers = [
    provider,
    { slug: "oidc-corp", provider_type: "oidc", display_name: "企业单点登录" },
    { slug: "github-ent", provider_type: "oidc", display_name: "研发代码平台" },
    { slug: "sso-backup", provider_type: "oidc", display_name: "灾备身份目录" },
  ];
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((path) => Promise.resolve(
    Response.json(String(path).endsWith("/oauth/providers") ? providers : {}),
  )));
  mount(<AuthPage setup={false} />, "/login");
  expect(screen.getByRole("heading", { name: "登录邸报", level: 1 })).toBeVisible();
  expect(screen.getByText("AI Native 多用户信息聚合与情报简报台")).toBeVisible();
  const group = await screen.findByRole("group", { name: "外部账号登录" });
  expect(screen.getByText("或使用外部账号登录")).toBeVisible();
  expect(within(group).getAllByRole("link")).toHaveLength(4);
  expect(within(group).getByRole("link", { name: "使用灾备身份目录登录" })).toBeVisible();
});

it("环境变量托管项提供连接测试，飞书编辑支持自动绑定且密钥默认留空", async () => {
  const managed: OAuthProvider = {
    ...provider, id: "env:feishu", source: "environment", client_id: "mock-feishu-client",
    is_enabled: true, issuer_url: null, authorize_url: null, token_url: null, userinfo_url: null, jwks_uri: null,
    redirect_uri: null, credential_configured: true, credential_updated_at: null, scopes: "",
    auto_register: false, default_role: "member", allowed_email_domains: [], auto_link_by_verified_email: false,
  };
  const configured = { ...managed, id: "fixture", source: "database", display_name: "本地飞书" };
  const fetch = vi.fn<typeof globalThis.fetch>((_path, options) =>
    Promise.resolve(Response.json(options?.method === "PATCH" ? configured : [managed, configured])),
  );
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
  const user = userEvent.setup();
  mount(<OAuthProviders userId="admin" />, "/admin?tab=oauth-providers");
  expect(await screen.findByText("环境变量托管（只读）")).toBeVisible();
  expect(screen.getByRole("button", { name: "测试连接 企业飞书" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "编辑 企业飞书" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "编辑 本地飞书" }));
  const drawer = within(screen.getByRole("dialog", { name: "编辑登录提供商" }));
  expect(drawer.getByLabelText("Client Secret")).toHaveValue("");
  expect(drawer.getByLabelText("Client Secret")).toHaveAttribute("type", "password");
  const autoLink = drawer.getByRole("checkbox", { name: "按已验证邮箱自动绑定现有账号" });
  expect(autoLink).not.toHaveAccessibleDescription();
  await user.click(autoLink);
  expect(autoLink).toHaveAccessibleDescription(/email_verified.*企业邮箱.*允许的邮箱域名/);
  await user.click(drawer.getByRole("button", { name: "保存提供商" }));
  await waitFor(() => {
    const write = fetch.mock.calls.find(([, options]) => options?.method === "PATCH");
    expect(write).toBeDefined();
    const body = JSON.parse(String(write?.[1]?.body));
    expect(body).not.toHaveProperty("client_secret");
    expect(body).toHaveProperty("auto_link_by_verified_email", true);
  });
});

it("OAuth 账号可首次设置本地密码，提交中只包含新密码", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>(() => Promise.resolve(Response.json(FIXTURE_USER)));
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  const session = { ...FIXTURE_USER, has_local_password: false };
  const query = mount(<ProfileSettings user={session} />, "/settings?tab=profile");
  query.setQueryData(sessionKey, session);
  expect(screen.queryByLabelText(/^当前密码/)).toBeNull();
  await user.type(screen.getByLabelText(/^新密码/), "fixture-password");
  await user.type(screen.getByLabelText(/^确认新密码/), "fixture-password");
  await user.click(screen.getByRole("button", { name: "设置本地密码" }));
  await waitFor(() => expect(query.getQueryData(sessionKey)).toEqual(FIXTURE_USER));
  expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual({ new_password: "fixture-password" });
});
