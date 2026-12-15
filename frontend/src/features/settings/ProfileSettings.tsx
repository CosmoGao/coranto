import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState, type FormEvent } from "react";
import { useBeforeUnload, useBlocker } from "react-router";
import { sessionKey, type User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Card, FormError } from "../../components/ui/Surfaces";

function usePreferenceSave() {
  const query = useQueryClient();
  const notify = useToast();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save(body: object, notice: string) {
    setPending(true);
    setError(null);
    try {
      const updated = await api<User>("/auth/me/preferences", { method: "PATCH", body });
      // 仅更新发起请求的账号，避免退出期间返回的资料恢复旧会话。
      query.setQueryData<User | null>(sessionKey, (current) => current?.id === updated.id ? updated : current);
      notify(notice);
      return updated;
    } catch (error) {
      setError(error);
      return null;
    } finally {
      setPending(false);
    }
  }

  return { pending, error, fields: error instanceof ApiError ? error.fields : {}, save };
}

export function ProfileSettings({ user }: { user: User }) {
  const { pending, error, fields, save } = usePreferenceSave();
  const [name, setName] = useState(user.display_name);
  const [language, setLanguage] = useState(user.preferred_lang);
  const [passwordDirty, setPasswordDirty] = useState(false);
  const editing = useRef<HTMLButtonElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const dirty = name !== user.display_name || language !== user.preferred_lang || passwordDirty;
  const navigation = useBlocker(({ currentLocation, nextLocation }) => (
    dirty && currentLocation.pathname !== nextLocation.pathname
  ));
  useBeforeUnload(useCallback((event) => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = "";
    }
  }, [dirty]));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const updated = await save({ display_name: name, preferred_lang: language }, "个人资料已保存");
    if (updated) {
      setName(updated.display_name);
      setLanguage(updated.preferred_lang);
    }
  }

  return (
    <div className="settings-stack">
      <section aria-labelledby="profile-heading">
        <Card className="settings-card">
          <h2 id="profile-heading">个人资料</h2>
          <dl className="settings-account-details">
            <div><dt>用户名</dt><dd>{user.username}</dd></div>
            <div><dt>邮箱</dt><dd>{user.email}</dd></div>
          </dl>
          <form className="form-fields" onSubmit={(event) => void submit(event)}>
            <FormError message={error ? errorMessage(error) : undefined} />
            <Field label="显示名称" error={fields.display_name} required>
              {(props) => <Input {...props} ref={nameInput} autoComplete="nickname" value={name} required maxLength={128}
                disabled={pending} onChange={(event) => setName(event.target.value)} />}
            </Field>
            <Field label="内容语言" help="用于 AI 加工和报告的默认语言，例如 zh-CN 或 en-US。" error={fields.preferred_lang} required>
              {(props) => <Input {...props} value={language} required maxLength={16}
                pattern="[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*" disabled={pending}
                onChange={(event) => setLanguage(event.target.value)} />}
            </Field>
            <div className="settings-actions">
              <Button type="submit" loading={pending} loadingLabel="正在保存资料…">保存资料</Button>
            </div>
          </form>
        </Card>
      </section>
      <PasswordSettings hasPassword={user.has_local_password !== false} onDirtyChange={setPasswordDirty} />
      <Dialog open={navigation.state === "blocked"} onOpenChange={(open) => { if (!open) navigation.reset?.(); }}
        title="离开个人设置" description="资料或密码仍有未保存的修改。"
        focusOnOpen={() => editing.current} focusOnClose={() => nameInput.current}>
        <div className="form-actions">
          <Button variant="secondary" ref={editing} onClick={() => navigation.reset?.()}>继续编辑</Button>
          <Button variant="danger" onClick={() => navigation.proceed?.()}>放弃修改并离开</Button>
        </div>
      </Dialog>
    </div>
  );
}

function PasswordSettings({ hasPassword, onDirtyChange }: {
  hasPassword: boolean; onDirtyChange: (dirty: boolean) => void;
}) {
  const { pending, error, fields, save } = usePreferenceSave();
  const [mismatch, setMismatch] = useState(false);
  const confirm = "两次输入的新密码须一致。";
  const action = hasPassword ? "修改密码" : "设置本地密码";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const next = data.get("new_password");
    if (next !== data.get("confirm_password")) {
      setMismatch(true);
      return;
    }
    setMismatch(false);
    const updated = await save(
      hasPassword ? { current_password: data.get("current_password"), new_password: next } : { new_password: next },
      hasPassword ? "密码已修改" : "本地密码已设置",
    );
    if (updated) {
      form.reset();
      onDirtyChange(false);
    }
  }

  return (
    <section aria-labelledby="password-heading">
      <Card className="settings-card">
        <h2 id="password-heading">{action}</h2>
        {!hasPassword && <p className="muted">设置后可用邸报用户名和密码登录。</p>}
        <form className="form-fields" onSubmit={(event) => void submit(event)}
          onChange={(event) => onDirtyChange([...new FormData(event.currentTarget).values()].some(Boolean))}>
          <FormError message={mismatch ? confirm : error ? errorMessage(error) : undefined} />
          {hasPassword && <Field label="当前密码" error={fields.current_password} required>
            {(props) => <Input {...props} name="current_password" type="password"
              autoComplete="current-password" required maxLength={256} disabled={pending} />}
          </Field>}
          <Field label="新密码" help="至少 10 个字符。修改后其他浏览器需重新登录。" error={fields.new_password} required>
            {(props) => <Input {...props} name="new_password" type="password" autoComplete="new-password"
              required minLength={10} maxLength={256} disabled={pending} onChange={() => setMismatch(false)} />}
          </Field>
          <Field label="确认新密码" error={mismatch ? confirm : undefined} required>
            {(props) => <Input {...props} name="confirm_password" type="password" autoComplete="new-password"
              required minLength={10} maxLength={256} disabled={pending} onChange={() => setMismatch(false)} />}
          </Field>
          <div className="settings-actions">
            <Button type="submit" variant="secondary" loading={pending}
              loadingLabel={hasPassword ? "正在修改密码…" : "正在设置密码…"}>{action}</Button>
          </div>
        </form>
      </Card>
    </section>
  );
}
