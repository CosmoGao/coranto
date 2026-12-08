import { queryOptions } from "@tanstack/react-query";
import type { Role } from "./accounts";
import { api } from "./client";

export type OAuthProviderType = "feishu" | "oidc";
export type PublicOAuthProvider = {
  slug: string;
  provider_type: OAuthProviderType;
  display_name: string;
};

export type OAuthProvider = PublicOAuthProvider & {
  id: string;
  source: "database" | "environment";
  is_enabled: boolean;
  client_id: string;
  credential_configured: boolean;
  credential_updated_at: string | null;
  issuer_url: string | null;
  authorize_url: string | null;
  token_url: string | null;
  userinfo_url: string | null;
  jwks_uri: string | null;
  scopes: string;
  redirect_uri: string | null;
  auto_register: boolean;
  default_role: Role;
  allowed_email_domains: string[];
  auto_link_by_verified_email: boolean;
};

export type ExternalIdentity = {
  id: string;
  provider_slug: string;
  provider_type: OAuthProviderType;
  external_subject: string;
  external_email: string | null;
  external_name: string | null;
  created_at: string;
  last_login_at: string | null;
};

const OAUTH = "/auth/oauth";
export const OAUTH_ADMIN = "/admin/oauth-providers";
export const OAUTH_IDENTITIES = OAUTH + "/identities";
export const oauthProvidersKey = ["oauth-providers"] as const;
export const oauthIdentitiesKey = ["oauth-identities"] as const;
export const oauthProviderNames: Record<OAuthProviderType, string> = { feishu: "飞书 OAuth", oidc: "通用 OIDC" };

export const oauthProvidersQuery = queryOptions({
  queryKey: [...oauthProvidersKey, "public"],
  queryFn: ({ signal }) => api<PublicOAuthProvider[]>(OAUTH + "/providers", { signal }),
  retry: false,
});

export function oauthStartUrl(slug: string, intent: "login" | "link", next: string) {
  return `/api/v1${OAUTH}/${encodeURIComponent(slug)}/start?${new URLSearchParams({ intent, next })}`;
}

const oauthErrors = new Map([
  ["access_denied", "授权已取消，可以重新发起。"],
  ["account_disabled", "此账号已停用，请联系管理员。"],
  ["email_conflict_bind_required", "飞书返回的邮箱对应多个邸报账号。请登录要绑定的账号，再到个人设置手动绑定。"],
  ["email_domain_not_allowed", "请使用已验证且符合准入要求的邮箱账号。"],
  ["email_exists_bind_required", "请先登录已有邸报账号，再到个人设置绑定外部账号。"],
  ["identity_conflict", "此外部账号与现有绑定冲突，请先核对账号。"],
  ["invalid_identity", "外部身份验证失败，请重试或联系管理员。"],
  ["invalid_state", "授权会话已失效，请重新发起。"],
  ["provider_unavailable", "外部登录暂不可用，请重试或联系管理员。"],
  ["registration_disabled", "请联系管理员开通权限，或登录已有邸报账号后完成绑定。"],
  ["session_changed", "登录会话已变化，请重新登录后发起绑定。"],
]);

export function oauthErrorMessage(code: string | null) {
  return code === null ? undefined : oauthErrors.get(code);
}
