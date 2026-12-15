import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import brand from "../../../../docs/frontend-standard/project-brand.json";
import { sessionKey, setupKey, type User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { oauthErrorMessage, oauthProvidersQuery, oauthStartUrl } from "../../api/oauth";
import { BrandMark, PublicShell } from "../../components/layout/AppShell";
import { Button } from "../../components/ui/Button";
import { Field, Input } from "../../components/ui/Fields";
import { FormError } from "../../components/ui/Surfaces";

const fieldDefinitions = {
  display_name: { label: "显示名称", autoComplete: "name", maxLength: 128 },
  username: { label: "用户名", autoComplete: "username", maxLength: 64, help: "使用英文字母、数字、点、下划线或连字符。" },
  email: { label: "邮箱", autoComplete: "email", maxLength: 255, type: "email" },
  identifier: { label: "邮箱或用户名", autoComplete: "username", maxLength: 255 },
  password: { label: "密码", autoComplete: "current-password", maxLength: 256, type: "password" },
};
type FieldName = keyof typeof fieldDefinitions;
const empty = { display_name: "", username: "", email: "", identifier: "", password: "" };

export function AuthPage({ setup, next = "/reader" }: { setup: boolean; next?: string }) {
  const query = useQueryClient();
  const [params] = useSearchParams();
  const providers = useQuery({ ...oauthProvidersQuery, enabled: !setup });
  const external = setup ? [] : providers.data ?? [];
  const oauthError = setup ? undefined : oauthErrorMessage(params.get("oauth_error"));
  const [draft, setDraft] = useState(empty);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const submit = useMutation({
    mutationFn: (data: object) => api<User>(setup ? "/auth/setup" : "/auth/login", {
      method: "POST", body: data,
    }),
    onSuccess: (user) => {
      query.setQueryData(setupKey, { initialized: true });
      query.setQueryData(sessionKey, user);
    },
    onError: (error) => {
      if (error instanceof ApiError) {
        setFieldErrors(error.code === "INVALID_LOGIN" ? { password: "请核对登录信息后重试。" } : error.fields);
        if (error.code === "SETUP_COMPLETE") void query.invalidateQueries({ queryKey: setupKey });
      }
    },
  });

  const dirty = Object.values(draft).some(Boolean);
  useEffect(() => {
    if (!dirty) return;
    const protectDraft = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", protectDraft);
    return () => window.removeEventListener("beforeunload", protectDraft);
  }, [dirty]);

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submit.isPending) return;
    setFieldErrors({});
    const { display_name, username, email, identifier, password } = draft;
    submit.mutate(setup ? { display_name, username, email, password } : { identifier, password });
  }

  const fields: FieldName[] = setup ? ["display_name", "username", "email", "password"] : ["identifier", "password"];

  return (
    <PublicShell>
      <form className="auth-form card" noValidate onSubmit={save} aria-labelledby="auth-title">
        <div className="auth-heading">
          <div className="auth-masthead">
            <BrandMark className="auth-seal" />
            <div className="auth-masthead-copy">
              <p className="auth-brand-kicker">
                <span className="auth-brand-zh">{brand.nameZh}</span>
                <span className="auth-brand-en" lang="en">{brand.nameEn}</span>
              </p>
              <p className="auth-tagline">AI Native 多用户信息聚合与情报简报台</p>
            </div>
          </div>
          <div className="auth-rule" aria-hidden="true" />
          <h1 id="auth-title">{setup ? "创建管理员" : "登录邸报"}</h1>
          {setup && <p className="auth-setup-note">创建首个账号后，即可邀请成员并分配日配额。</p>}
        </div>
        <div className="auth-fields form-fields">
          <FormError message={submit.error ? errorMessage(submit.error) : oauthError} />
          {fields.map((name) => {
            const { label, autoComplete, maxLength, ...spec } = fieldDefinitions[name];
            const help = setup && name === "password" ? "至少 10 个字符。" : "help" in spec ? spec.help : undefined;
            return (
              <Field key={name} label={label} required help={help} error={fieldErrors[name]}>
                {(props) => (
                  <Input
                    {...props}
                    name={name}
                    value={draft[name]}
                    type={"type" in spec ? spec.type : "text"}
                    autoComplete={setup && name === "password" ? "new-password" : autoComplete}
                    autoCapitalize="none"
                    spellCheck={false}
                    maxLength={maxLength}
                    required
                    onChange={(event) => {
                      setDraft({ ...draft, [name]: event.target.value });
                      if (fieldErrors[name]) setFieldErrors({ ...fieldErrors, [name]: "" });
                    }}
                  />
                )}
              </Field>
            );
          })}
        </div>
        <div className="form-actions auth-actions" data-external-login={external.length > 0 || undefined}>
          <Button type="submit" loading={submit.isPending} loadingLabel={setup ? "正在创建…" : "正在登录…"}>
            {setup ? "创建管理员" : "登录"}<ArrowRight aria-hidden="true" />
          </Button>
          {external.length > 0 && (
            <div className="auth-external-section">
              <p className="auth-external-divider">
                <span>或使用外部账号登录</span>
              </p>
              <div className="auth-external" role="group" aria-label="外部账号登录">
                {external.map((provider) => (
                  <a key={provider.slug} className="button" data-variant="secondary"
                    href={oauthStartUrl(provider.slug, "login", next)}>
                    <span className="button-content">使用{provider.display_name}登录</span>
                  </a>
                ))}
              </div>
            </div>
          )}
        </div>
      </form>
    </PublicShell>
  );
}
