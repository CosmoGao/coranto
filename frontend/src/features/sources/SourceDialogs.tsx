import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, errorMessage } from "../../api/client";
import {
  formatTime, groupQuery, sourceQuery, sourcesKey, type Group, type Page, type Preview, type Source,
} from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";

import { AutoEnrichField } from "./AutoEnrichField";

type CloseProps = { close: () => void; focusOnClose: () => HTMLElement | null };
type OpmlResult = { subscribed: number; existing: number; skipped: number };

export function OpmlDialog({ mode, close, focusOnClose, imported }: CloseProps & {
  mode: "import" | "export"; imported: () => void;
}) {
  const [file, setFile] = useState<File>();
  const [result, setResult] = useState<OpmlResult>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const importing = mode === "import";

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setError("");
    setResult(undefined);
    try {
      const body = new FormData();
      body.append("file", file);
      setResult(await api<OpmlResult>("/sources/opml/import", { method: "POST", body }));
      imported();
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close(); }} focusOnClose={focusOnClose}
      title={importing ? "导入 OPML" : "导出 OPML"}
      description={importing ? "选择订阅文件。导入时会保留分组，并复用已有订阅。"
        : "将 RSS / Atom 订阅和分组下载为 OPML 2.0。含凭据的 Feed 地址会从文件中省略。"}>
      {importing ? <>
        <form id="opml-import" className="overlay-body form-fields" onSubmit={(event) => void upload(event)}>
          <FormError message={error} />
          <Field label="OPML 文件" help="支持 .opml、.xml，最大 512 KiB。" required>
            {(props) => <Input {...props} type="file" accept=".opml,.xml,application/xml,text/xml"
              disabled={busy} required onChange={(event) => setFile(event.target.files?.[0])} />}
          </Field>
          {result && <p role="status" className="source-opml-summary number">新增 {result.subscribed} 条，已订阅 {result.existing} 条，跳过 {result.skipped} 条。</p>}
        </form>
        <div className="form-actions">
          <Button variant="secondary" disabled={busy} onClick={close}>{result ? "完成" : "取消"}</Button>
          <Button form="opml-import" type="submit" loading={busy} loadingLabel="正在导入…" disabled={!file}>导入</Button>
        </div>
      </> : <div className="form-actions">
        <Button variant="secondary" onClick={close}>关闭</Button>
        <a className="button" data-variant="primary" href="/api/v1/sources/opml/export" download>下载 OPML</a>
      </div>}
    </Dialog>
  );
}

export function SubscriptionDialog({ close, focusOnClose, source, groups, saved, canEditMode }: CloseProps & {
  source: Source; groups: Group[]; canEditMode: boolean; saved: () => void;
}) {
  const sub = source.subscription;
  const [mode, setMode] = useState(source.auto_enrich_mode);
  const [title, setTitle] = useState(sub.custom_title ?? "");
  const [group, setGroup] = useState(sub.group_id ?? "none");
  const [mute, setMute] = useState(sub.is_muted);
  const [autoTranslate, setAutoTranslate] = useState(sub.auto_translate_full);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api("/subscriptions/" + sub.id, {
        method: "PATCH", body: { custom_title: title.trim() || null, group_id: group === "none" ? null : group,
          ...(canEditMode && mode !== source.auto_enrich_mode ? { auto_enrich_mode: mode } : {}),
          is_muted: mute, auto_translate_full: autoTranslate },
      });
      saved();
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close(); }} focusOnClose={focusOnClose}
      title="订阅设置" description={source.title}>
      <form id="subscription-editor" className="overlay-body form-fields" onSubmit={(event) => void save(event)}>
        <FormError message={error} />
        <Field label="订阅别名" help="留空时显示信息源名称。">
          {(props) => <Input {...props} value={title} maxLength={255} onChange={(event) => setTitle(event.target.value)} />}
        </Field>
        <Field label="分组">
          {(props) => <Select {...props} value={group} onValueChange={setGroup}
            options={[{ value: "none", label: "未分组" }, ...groups.map((item) => ({ value: item.id, label: item.name }))]} />}
        </Field>
        <AutoEnrichField source={source} editable={canEditMode} value={mode} change={setMode} />
        <Checkbox label="静默此订阅" checked={mute} onCheckedChange={(value) => setMute(value === true)} />
        <Checkbox label="自动全文精翻" aria-describedby="auto-translate-help" checked={autoTranslate}
          onCheckedChange={(value) => setAutoTranslate(value === true)} />
        <p id="auto-translate-help" className="muted">开启后，新入库的外文文章会尝试自动全文翻译，消耗个人 Token 配额。</p>
      </form>
      <div className="form-actions">
        <Button variant="secondary" disabled={busy} onClick={close}>取消</Button>
        <Button form="subscription-editor" type="submit" loading={busy} loadingLabel="正在保存…">保存</Button>
      </div>
    </Dialog>
  );
}

export function GroupDialog({ userId, close, focusOnClose }: CloseProps & { userId: string }) {
  const [edit, setEdit] = useState<string>();
  const [remove, setRemove] = useState<Group>();
  const [name, setName] = useState("");
  const [sort, setSort] = useState("0");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const cancel = useRef<HTMLButtonElement>(null);
  const groups = useQuery(groupQuery(userId));
  const cache = useQueryClient();
  useEffect(() => {
    if (remove) cancel.current?.focus();
  }, [remove]);

  function setGroup(group?: Group) {
    setEdit(group?.id);
    setName(group?.name ?? "");
    setSort(String(group?.sort_order ?? 0));
    setError("");
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setResult("");
    setBusy(true);
    try {
      await api(edit ? "/subscription-groups/" + edit : "/subscription-groups", {
        method: edit ? "PATCH" : "POST", body: { name, sort_order: Number(sort) },
      });
      setGroup();
      void cache.invalidateQueries({ queryKey: sourcesKey(userId) });
      setResult("订阅分组已保存");
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function deleteGroup() {
    if (!remove || busy) return;
    setBusy(true);
    setResult("");
    try {
      await api("/subscription-groups/" + remove.id, { method: "DELETE" });
      setRemove(undefined);
      if (edit === remove.id) setGroup();
      void cache.invalidateQueries({ queryKey: sourcesKey(userId) });
      setResult("分组已删除");
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open focusOnClose={focusOnClose}
      onOpenChange={(open) => { if (!open && !busy) close(); }}
      title="订阅分组" description="分组和排序只影响自己的订阅。">
      <div className="overlay-body form-fields">
        <FormError message={error} />
        {result && <p role="status" className="source-success">{result}</p>}
        {groups.isPending && <Skeleton variant="list" label="正在读取分组…" rows={2} />}
        {groups.isError && <div role="status">{errorMessage(groups.error)}
          <Button variant="secondary" onClick={() => void groups.refetch()}>重试</Button></div>}
        {groups.data && !groups.data.length && <p className="muted">尚未创建分组。</p>}
        {(groups.data ?? []).map((group) => (
          <div className="source-group-row" key={group.id}>
            <strong>{group.name}</strong>
            <div className="source-actions">
              <Button variant="ghost" aria-label={"编辑分组 " + group.name} onClick={() => setGroup(group)}>编辑</Button>
              <Button variant="danger-ghost" aria-label={"删除分组 " + group.name}
                onClick={() => { setRemove(group); setError(""); }}>删除</Button>
            </div>
          </div>
        ))}
        {remove ? (
          <section className="source-fieldset source-confirm-box" aria-labelledby="remove-group-title">
            <h2 id="remove-group-title">删除分组「{remove.name}」？</h2>
            <p>此分组的订阅会移到未分组。</p>
            <div className="source-actions">
              <Button ref={cancel} variant="secondary" onClick={() => setRemove(undefined)}>取消删除</Button>
              <Button variant="danger" loading={busy} loadingLabel="正在删除…" onClick={() => void deleteGroup()}>删除分组</Button>
            </div>
          </section>
        ) : (
          <form className="form-fields" onSubmit={(event) => void save(event)}>
            <h2>{edit ? "编辑分组" : "新建分组"}</h2>
            <Field label="分组名称" required>
              {(props) => <Input {...props} value={name} maxLength={128} required onChange={(event) => setName(event.target.value)} />}
            </Field>
            <Field label="排序" help="数值较小的分组排在前面。">
              {(props) => <Input {...props} className="number" type="number" min={-2147483648} max={2147483647} value={sort}
                onChange={(event) => setSort(event.target.value)} />}
            </Field>
            <div className="source-actions">
              {edit && <Button variant="secondary" onClick={() => setGroup()}>取消编辑</Button>}
              <Button type="submit" loading={busy} loadingLabel="正在保存…">{edit ? "保存分组" : "新建分组"}</Button>
            </div>
          </form>
        )}
      </div>
      <div className="form-actions"><Button variant="secondary" onClick={close} disabled={busy}>关闭</Button></div>
    </Dialog>
  );
}

const statusNames = { queued: "排队中", running: "采集中", succeeded: "已完成", failed: "失败", skipped: "已跳过" };
export function ArticleDrawer({ source, userId, close, focusOnClose }: CloseProps & { source: Source; userId: string }) {
  const [page, setPage] = useState(1);
  const details = useQuery(sourceQuery(userId, source.id, true));
  const previews = useQuery({
    queryKey: [...sourcesKey(userId), "articles", source.id, page],
    queryFn: ({ signal }) => api<Page<Preview>>("/sources/" + source.id + "/articles?page=" + page, { signal }),
    refetchInterval: 3000,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const runs = details.data?.job_runs ?? [];
  return (
    <Drawer open onOpenChange={(open) => { if (!open) close(); }} focusOnClose={focusOnClose}
      title="采集记录与原文预览" description={source.subscription.custom_title || source.title}>
      <div className="overlay-body form-fields">
        <section className="source-fieldset" aria-labelledby="run-title">
          <h2 id="run-title">最近采集</h2>
          {details.isPending && <Skeleton variant="list" label="正在读取采集记录…" rows={2} />}
          {details.isError && <div role="status">{errorMessage(details.error)}
            <Button variant="secondary" onClick={() => void details.refetch()}>重试记录</Button></div>}
          {details.data && runs.length === 0 && <p className="muted">暂无采集记录。</p>}
          <ul className="source-run-list">
            {runs.map((run) => <li key={run.id}>
              <strong>{statusNames[run.status]}</strong>
              <span className="muted number">{formatTime(run.started_at)} · 第 {run.attempt} 次 · 新入库 {run.items_new} 篇</span>
              {run.error_summary && <span className="source-error">{run.error_summary}</span>}
            </li>)}
          </ul>
        </section>
        <section className="source-fieldset" aria-labelledby="preview-title">
          <h2 id="preview-title">入库原文{previews.data && <span className="number">{" · " + previews.data.total + " 篇"}</span>}</h2>
          {previews.isPending && <Skeleton variant="list" label="正在读取已入库文章…" rows={2} />}
          {previews.isError && <EmptyState icon={CircleAlert} title="无法读取原文" description={errorMessage(previews.error)}
            action={<Button variant="secondary" onClick={() => void previews.refetch()}>重试原文</Button>} />}
          {previews.data && previews.data.total === 0 && <p className="muted">采集完成后，文章会出现在这里。</p>}
          {previews.data?.items.map((article) => (
            <details className="article-preview" key={article.id}>
              <summary>{article.title}</summary>
              <p>{article.preview}</p>
            </details>
          ))}
          {(page > 1 || previews.data?.has_next) && <nav className="source-actions" aria-label="入库原文分页">
            <Button variant="secondary" disabled={page === 1 || previews.isPlaceholderData}
              onClick={() => setPage(page - 1)}>上一页</Button>
            <Button variant="secondary" disabled={!previews.data?.has_next || previews.isPlaceholderData}
              onClick={() => setPage(page + 1)}>下一页</Button>
          </nav>}
        </section>
      </div>
    </Drawer>
  );
}
