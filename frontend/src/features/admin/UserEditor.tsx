import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useBlocker } from "react-router";
import { type Role, type User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { FormError } from "../../components/ui/Surfaces";

const roleOptions = [
  { value: "member", label: "成员" },
  { value: "admin", label: "管理员" },
];

export function UserEditor({
  user, quotaTimezone, close, saved, focusOnClose,
}: {
  user?: User;
  quotaTimezone?: string;
  close: () => void;
  saved: (user: User) => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const [initial] = useState(() => ({
    display_name: user?.display_name ?? "",
    email: user?.email ?? "",
    username: user?.username ?? "",
    role: user?.role ?? "member",
    daily_token_quota: user?.daily_token_quota.toString() ?? "",
    is_active: user?.is_active ?? true,
    password: "",
  }));
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string>();
  const [confirm, setConfirm] = useState(false);
  const continueEditing = useRef<HTMLButtonElement>(null);
  const displayName = useRef<HTMLInputElement>(null);
  const dirty = (Object.keys(draft) as (keyof typeof draft)[]).some((key) => initial[key] !== draft[key]);

  const blocker = useBlocker(dirty);
  const confirmOpen = confirm || blocker.state === "blocked";

  const mutation = useMutation({
    mutationFn: (body: object) => api<User>(user ? `/admin/users/${user.id}` : "/admin/users", {
      method: user ? "PATCH" : "POST", body,
    }),
    onSuccess: saved,
    onError: (error) => {
      setMessage(errorMessage(error));
      setErrors(error instanceof ApiError ? error.fields : {});
    },
  });

  useEffect(() => {
    if (!dirty) return;
    const protectDraft = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", protectDraft);
    return () => window.removeEventListener("beforeunload", protectDraft);
  }, [dirty]);

  function setField<Key extends keyof typeof draft>(key: Key, value: typeof draft[Key]) {
    setDraft((previous) => ({ ...previous, [key]: value }));
    if (errors[key]) setErrors((previous) => ({ ...previous, [key]: "" }));
  }

  function keepEditing() {
    if (blocker.state === "blocked") blocker.reset();
    setConfirm(false);
  }

  function discard() {
    if (blocker.state === "blocked") blocker.proceed();
    close();
  }

  function requestClose() {
    if (mutation.isPending) return;
    if (confirmOpen) keepEditing();
    else if (dirty) setConfirm(true);
    else close();
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (mutation.isPending) return;
    setMessage(undefined);
    setErrors({});
    const quota = draft.daily_token_quota.trim();
    if ((!quota && user) || (quota && (!/^\d+$/.test(quota) || !Number.isSafeInteger(Number(quota))))) {
      setMessage("请检查日配额。");
      setErrors({ daily_token_quota: "请输入有效的非负整数。0 表示不限。" });
      return;
    }
    const base = {
      email: draft.email,
      username: draft.username,
      display_name: draft.display_name,
      role: draft.role,
      daily_token_quota: quota ? Number(quota) : undefined,
      password: user && !draft.password ? undefined : draft.password,
    };
    mutation.mutate(user ? { ...base, is_active: draft.is_active } : base);
  }

  return (
    <>
      <Drawer
        open
        onOpenChange={(open) => { if (!open) requestClose(); }}
        title={user ? "编辑用户" : "新建用户"}
        description={user ? `修改 ${user.display_name} 的账号设置。` : "填写账号信息、角色和每日 Token 配额。"}
        focusOnOpen={() => displayName.current}
        focusOnClose={focusOnClose}
      >
        <form noValidate className="overlay-form" onSubmit={save}>
          <div className="overlay-body form-fields">
            <FormError message={message} />
            <Field label="显示名称" required error={errors.display_name}>
              {(props) => (
                <Input {...props} ref={displayName} value={draft.display_name} maxLength={128} required
                  onChange={(event) => setField("display_name", event.target.value)} />
              )}
            </Field>
            <Field label="用户名" required error={errors.username} help="使用英文字母、数字、点、下划线或连字符。">
              {(props) => (
                <Input {...props} value={draft.username} maxLength={64} autoCapitalize="none" spellCheck={false} required
                  onChange={(event) => setField("username", event.target.value)} />
              )}
            </Field>
            <Field label="邮箱" required error={errors.email}>
              {(props) => (
                <Input {...props} type="email" value={draft.email} maxLength={255} autoCapitalize="none" required
                  onChange={(event) => setField("email", event.target.value)} />
              )}
            </Field>
            <Field label="角色" required error={errors.role}>
              {(props) => <Select {...props} value={draft.role} options={roleOptions} required
                onValueChange={(role) => setField("role", role as Role)} />}
            </Field>
            <Field
              label="日配额（Token）"
              required={!!user}
              error={errors.daily_token_quota}
              help={
                user
                  ? (quotaTimezone
                    ? `按当前实例时区（${quotaTimezone}）自然日计算。0 表示不限。`
                    : "按实例自然日计算。0 表示不限。")
                  : "留空使用实例默认配额。0 表示不限。"
              }
            >
              {(props) => (
                <Input {...props} inputMode="numeric" value={draft.daily_token_quota} maxLength={16}
                  placeholder={user ? undefined : "实例默认配额"} required={!!user}
                  onChange={(event) => setField("daily_token_quota", event.target.value)} />
              )}
            </Field>
            <Field label={user ? "重置密码" : "初始密码"} required={!user} error={errors.password}
              help={user ? "留空保留当前密码。重置会结束该账号的所有会话。" : "至少 10 个字符。"}>
              {(props) => (
                <Input {...props} type="password" autoComplete="new-password" value={draft.password} maxLength={256} required={!user}
                  onChange={(event) => setField("password", event.target.value)} />
              )}
            </Field>
            {user && (
              <div>
                <Checkbox label="允许此账号登录" checked={draft.is_active} aria-describedby="account-status-help"
                  onCheckedChange={(checked) => setField("is_active", checked === true)} />
                <p id="account-status-help" className="field-help">停用会立即结束该账号的所有会话。</p>
              </div>
            )}
          </div>
          <div className="form-actions">
            <Button variant="secondary" disabled={mutation.isPending} onClick={requestClose}>取消</Button>
            <Button type="submit" loading={mutation.isPending} loadingLabel="正在保存…">
              {user ? "保存修改" : "创建用户"}
            </Button>
          </div>
        </form>
      </Drawer>
      <Dialog
        open={confirmOpen}
        onOpenChange={(open) => { if (!open) keepEditing(); }}
        title="放弃未保存的修改？"
        description="关闭表单后，本次填写的内容将丢失。"
        focusOnOpen={() => continueEditing.current}
        focusOnClose={() => displayName.current}
      >
        <div className="form-actions">
          <Button ref={continueEditing} variant="secondary" onClick={keepEditing}>继续编辑</Button>
          <Button variant="danger" onClick={discard}>放弃修改</Button>
        </div>
      </Dialog>
    </>
  );
}
