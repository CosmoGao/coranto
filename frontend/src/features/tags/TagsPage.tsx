import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Plus, Tags } from "lucide-react";
import { useRef, useState, type FormEvent, type MouseEvent, type ReactNode } from "react";
import { sessionKey, type User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { readerKey, tagBranches, tagOptions, tagQuery, tagsKey, type Tag } from "../../api/reader";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";

type Operation = { kind: "edit"; tag?: Tag } | { kind: "merge" | "delete"; tag: Tag };
type Open = (event: MouseEvent<HTMLButtonElement>, operation: Operation) => void;

function TagRows({ tags, parent = null, open }: { tags: Tag[]; parent?: string | null; open: Open }) {
  const branches = tagBranches(tags, parent);
  if (!branches.length) return null;
  return (
    <ul className="tag-tree">
      {branches.map((tag) => (
        <li key={tag.id}>
          <div className="tag-row">
            <strong>{tag.name}</strong>
            <span className="tag-count number">{tag.article_count} 篇</span>
            <div className="tag-actions">
              <Button variant="ghost" size="compact" aria-label={`编辑 ${tag.name}`} onClick={(e) => open(e, { kind: "edit", tag })}>编辑</Button>
              <Button variant="ghost" size="compact" aria-label={`合并 ${tag.name}`} disabled={tags.length < 2}
                onClick={(e) => open(e, { kind: "merge", tag })}>合并</Button>
              <Button variant="danger-ghost" size="compact" aria-label={`删除 ${tag.name}`} onClick={(e) => open(e, { kind: "delete", tag })}>删除</Button>
            </div>
          </div>
          <TagRows tags={tags} parent={tag.id} open={open} />
        </li>
      ))}
    </ul>
  );
}

function TagEditor({ operation, tags, close, saved, focusOnClose }: {
  operation: Operation;
  tags: Tag[];
  close: () => void;
  saved: (message: string) => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const tag = operation.tag;
  const [name, setName] = useState(tag?.name ?? "");
  const [parent, setParent] = useState(tag?.parent_id ?? "root");
  const [target, setTarget] = useState("");
  const [error, setError] = useState("");
  const [fields, setFields] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const editing = operation.kind === "edit";
  const deleting = operation.kind === "delete";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setFields({});
    try {
      if (operation.kind === "edit") {
        await api(tag ? `/tags/${tag.id}` : "/tags", {
          method: tag ? "PATCH" : "POST",
          body: { name: name.trim(), parent_id: parent === "root" ? null : parent },
        });
        saved(tag ? "标签已保存" : "标签已新建");
      } else if (operation.kind === "merge") {
        await api("/tags/merge", { method: "POST", body: { source_id: operation.tag.id, target_id: target } });
        saved("标签已合并");
      } else {
        await api(`/tags/${operation.tag.id}`, { method: "DELETE" });
        saved("标签已删除");
      }
    } catch (failure) {
      setError(errorMessage(failure));
      if (failure instanceof ApiError) setFields(failure.fields);
    } finally {
      setBusy(false);
    }
  }

  const title = editing ? (tag ? "编辑标签" : "新建标签") : deleting ? "删除标签" : "合并标签";
  const description = editing ? "设置标签名称和所属层级。" : deleting
    ? `删除「${tag?.name}」会移除它与文章的关联。子标签将上移一层。`
    : `把「${tag?.name}」的文章关联迁移到目标标签，然后删除「${tag?.name}」。子标签将上移一层。`;
  const overlayProps = {
    open: true, onOpenChange: (open: boolean) => { if (!open && !busy) close(); },
    focusOnClose, title, description,
  };
  const descendants = new Set(tag ? [tag.id, ...tagOptions(tags, tag.id).map((item) => item.value)] : []);
  const children: ReactNode = (
    <>
      <form id="tag-editor" className="overlay-body form-fields" onSubmit={(event) => void submit(event)}>
        <FormError message={error} />
        {editing && <>
          <Field label="标签名称" required error={fields.name}>
            {(props) => <Input {...props} value={name} required maxLength={64} onChange={(event) => setName(event.target.value)} />}
          </Field>
          <Field label="父标签" help="最多可建立三层标签。" error={fields.parent_id}>
            {(props) => <Select {...props} value={parent} onValueChange={setParent}
              options={[{ value: "root", label: "顶层" }, ...tagOptions(tags).filter((item) => !descendants.has(item.value))]} />}
          </Field>
        </>}
        {operation.kind === "merge" && <Field label="合并到" required>
          {(props) => <Select {...props} required value={target} placeholder="选择目标标签" onValueChange={setTarget}
            options={tagOptions(tags).filter((item) => item.value !== tag?.id)} />}
        </Field>}
      </form>
      <div className="form-actions">
        <Button ref={cancel} variant="secondary" disabled={busy} onClick={close}>取消</Button>
        <Button form="tag-editor" type="submit" variant={deleting ? "danger" : "primary"} loading={busy} loadingLabel="正在保存…"
          disabled={editing ? !name.trim() : !deleting && !target}>{editing ? "保存标签" : title}</Button>
      </div>
    </>
  );
  return editing ? <Drawer {...overlayProps}>{children}</Drawer>
    : <Dialog {...overlayProps} focusOnOpen={deleting ? () => cancel.current : undefined}>{children}</Dialog>;
}

export function TagsPage({ user }: { user: User }) {
  const tags = useQuery(tagQuery(user.id));
  const client = useQueryClient();
  const notify = useToast();
  const [operation, setOperation] = useState<Operation | null>(null);
  const [savingMode, setSavingMode] = useState(false);
  const [modeError, setModeError] = useState("");
  const opener = useRef<HTMLButtonElement>(null);
  const add = useRef<HTMLButtonElement>(null);

  function open(event: MouseEvent<HTMLButtonElement>, next: Operation) {
    opener.current = event.currentTarget;
    setOperation(next);
  }
  function saved(message: string) {
    if (operation?.kind !== "edit") opener.current = add.current;
    setOperation(null);
    notify(message);
    void client.invalidateQueries({ queryKey: tagsKey(user.id) });
    void client.invalidateQueries({ queryKey: readerKey(user.id) });
  }
  async function changeMode(value: string) {
    setModeError("");
    setSavingMode(true);
    try {
      const account = await api<User>("/auth/me/preferences", { method: "PATCH", body: { tag_auto_create_mode: value } });
      client.setQueryData(sessionKey, account);
      notify("AI 打标偏好已保存");
    } catch (error) {
      setModeError(errorMessage(error));
    } finally {
      setSavingMode(false);
    }
  }

  return (
    <section className="tags-page" aria-labelledby="tags-title">
      <header className="page-header">
        <div>
          <h1 id="tags-title">标签管理</h1>
          <p>维护最多三层的个人标签树，并设置 AI 自动打标偏好。</p>
        </div>
        <Button ref={add} onClick={(event) => open(event, { kind: "edit" })}><Plus aria-hidden="true" />新建标签</Button>
      </header>
      <Card className="tag-preferences">
        <Field label="AI 打标偏好" help="自动建标签最多 50 个。匹配模式只使用标签树里已有的标签。" error={modeError}>
          {(props) => <Select {...props} disabled={savingMode} value={user.tag_auto_create_mode}
            onValueChange={(value) => void changeMode(value)}
            options={[{ value: "auto_flat", label: "匹配并自动建标签" }, { value: "match_only", label: "仅匹配已有标签" }]} />}
        </Field>
      </Card>
      <Card className="tag-list">
        {tags.isPending && <Skeleton label="正在加载标签树…" variant="list" />}
        {tags.isError && <EmptyState icon={CircleAlert} title="无法加载标签" description={errorMessage(tags.error)}
          action={<Button variant="secondary" onClick={() => void tags.refetch()}>重试</Button>} />}
        {tags.data && (tags.data.length
          ? <TagRows tags={tags.data} open={open} />
          : <EmptyState icon={Tags} title="暂无个人标签" description="新建标签后即可为文章分类。" />)}
      </Card>
      {operation && <TagEditor operation={operation} tags={tags.data ?? []} close={() => setOperation(null)}
        saved={saved} focusOnClose={() => opener.current?.isConnected ? opener.current : add.current} />}
    </section>
  );
}
