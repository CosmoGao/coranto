import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import {
  packCandidatesQuery, packPath, type PackDetail, type PackFields, type PackSubscribe, type PackSubscribeResult,
} from "../../api/sharing";
import { groupQuery, type Page } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select, Textarea } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { FormError, Skeleton } from "../../components/ui/Surfaces";

type Modal = { close: () => void; focusOnClose: () => HTMLElement | null };
type Chosen = Record<string, { title: string; note: string }>;
const SOURCE_LIMIT = 50;

export function PackPagination({ data, label, updating, change, children }: {
  data: Page<unknown>; label: string; updating: boolean; change: (page: number) => void; children?: ReactNode;
}) {
  return <nav className="pagination" aria-label={label}>
    {children}
    <div className="page-buttons">
      <Button iconOnly variant="secondary" aria-label="上一页" disabled={data.page === 1 || updating}
        onClick={() => change(data.page - 1)}><ChevronLeft aria-hidden="true" /></Button>
      <span className="number">第 {data.page} 页</span>
      <Button iconOnly variant="secondary" aria-label="下一页" disabled={!data.has_next || updating}
        onClick={() => change(data.page + 1)}><ChevronRight aria-hidden="true" /></Button>
    </div>
  </nav>;
}

function PackSourcePicker({ userId, selected, change, error, disabled }: {
  userId: string; selected: Chosen; change: (sources: Chosen) => void; error?: string; disabled: boolean;
}) {
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const id = useId();
  const list = useQuery({ ...packCandidatesQuery(userId, page, q), placeholderData: keepPreviousData });
  const candidates = list.data?.items.filter((source) => source.visibility === "shared"
    && !source.credential_configured && source.config_json.mode !== "single_import") ?? [];
  const count = Object.keys(selected).length;

  function search() { setQ(filter.trim()); setPage(1); }
  function remove(sourceId: string) {
    const remaining = { ...selected };
    delete remaining[sourceId];
    change(remaining);
  }

  return <fieldset className="source-pack-choice" aria-describedby={error ? id + " " + id + "-error" : id}
    aria-invalid={error ? true : undefined}
    disabled={disabled}>
    <legend>源包内容</legend>
    <p id={id} className="muted">请从你的公开订阅中选择。私有源、含凭据的源和单篇导入源无法加入源包。</p>
    <Field label="搜索可加入的订阅">{(field) => <div className="source-input-action">
      <Input {...field} value={filter} maxLength={255} onChange={(event) => setFilter(event.target.value)}
        onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); search(); } }} />
      <Button variant="secondary" onClick={search}>搜索</Button>
      {q && <Button variant="ghost" onClick={() => { setFilter(""); setQ(""); setPage(1); }}>清空搜索</Button>}
    </div>}</Field>
    {list.isPending && <Skeleton variant="list" rows={2} label="正在读取可加入的订阅…" />}
    {list.isError && <div className="list-error" role="status">
      <span>{errorMessage(list.error)}</span><Button variant="secondary" onClick={() => void list.refetch()}>重试订阅</Button>
    </div>}
    {list.data && <>
      {candidates.length === 0 && <p className="muted">{q ? "没有符合搜索条件的公开订阅。" : "此页没有可加入源包的公开订阅。"}</p>}
      {candidates.map((item) => <Checkbox key={item.id} label={item.title} checked={item.id in selected}
        disabled={disabled || (!(item.id in selected) && count >= SOURCE_LIMIT)}
        onCheckedChange={(checked) => {
          if (checked === true) change({ ...selected, [item.id]: { title: item.title, note: "" } });
          else remove(item.id);
        }} />)}
      {(page > 1 || list.data.has_next) && <PackPagination data={list.data} label="可加入的订阅分页"
        updating={list.isPlaceholderData} change={setPage} />}
    </>}
    <p role="status" className="muted number">已选 {count} / {SOURCE_LIMIT} 个源</p>
    {error && <p className="source-error" id={id + "-error"}>{error}</p>}
    {count > 0 && <ul className="source-pack-items" aria-label="已选信息源">
      {Object.entries(selected).map(([sourceId, source]) => <li key={sourceId}>
        <div className="source-pack-row">
          <strong>{source.title}</strong>
          <Button iconOnly variant="ghost" aria-label={"移出源包 " + source.title} onClick={() => remove(sourceId)}><X aria-hidden="true" /></Button>
        </div>
        <Field label="推荐说明">{(field) => <Input {...field} value={source.note} maxLength={255}
          onChange={(event) => change({ ...selected, [sourceId]: { ...source, note: event.target.value } })} />}</Field>
      </li>)}
    </ul>}
  </fieldset>;
}

export function PackEditor({ user, pack, close, focusOnClose, saved }: Modal & {
  user: User; pack?: PackDetail; saved: (pack: PackDetail) => void;
}) {
  const [initial] = useState(() => ({
    name: pack?.name ?? "", description: pack?.description ?? "", category: pack?.category ?? "",
    ...(user.role === "admin" && { is_official: pack?.is_official ?? false }),
  }));
  const [fields, setFields] = useState(initial);
  const [initialSources] = useState<Chosen>(() => Object.fromEntries(
    (pack?.items ?? []).map(({ id, title, note }) => [id, { title, note }]),
  ));
  const [sources, setSources] = useState(initialSources);
  const [discard, setDiscard] = useState(false);
  const resume = useRef<HTMLButtonElement>(null);
  const earlierFocus = useRef<HTMLElement>(null);
  const changedSources = JSON.stringify(sources) !== JSON.stringify(initialSources);
  const mutation = useMutation({
    networkMode: "always",
    mutationFn: (body: PackFields) => api<PackDetail>(pack ? packPath(pack.id) : "/source-packs", {
      method: pack ? "PATCH" : "POST", body,
    }),
    onSuccess: saved,
  });
  const errors = mutation.error instanceof ApiError ? mutation.error.fields : {};
  const valid = !!fields.name.trim() && (Object.keys(sources).length > 0 || (!!pack && !changedSources));

  useEffect(() => {
    if (discard) resume.current?.focus();
    else earlierFocus.current?.focus();
  }, [discard]);

  function requestClose() {
    if (mutation.isPending) return;
    if (JSON.stringify(fields) !== JSON.stringify(initial) || changedSources) {
      earlierFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setDiscard(true);
    } else close();
  }

  function update<K extends keyof typeof fields>(key: K, value: (typeof fields)[K]) {
    setFields((previous) => ({ ...previous, [key]: value }));
    if (mutation.error) mutation.reset();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || discard || mutation.isPending) return;
    mutation.mutate({
      ...fields,
      ...((!pack || changedSources) && {
        source_ids: Object.keys(sources),
        notes: Object.fromEntries(Object.entries(sources).map(([id, source]) => [id, source.note])),
      }),
    });
  }

  return <Drawer open title={pack ? "编辑源包" : "发布源包"} description="团队成员可以浏览源包并订阅其中的公开源。"
    className="source-pack-overlay" focusOnClose={focusOnClose}
    onOpenChange={(open) => { if (!open) { if (discard) setDiscard(false); else requestClose(); } }}>
    <form className="overlay-form" onSubmit={submit}>
      <div className="overlay-body form-fields" hidden={discard}>
        <FormError message={mutation.error ? errorMessage(mutation.error) : undefined} />
        <Field label="源包名称" required error={errors.name}>{(field) => <Input {...field} required maxLength={128} readOnly={mutation.isPending}
          value={fields.name} onChange={(event) => update("name", event.target.value)} />}</Field>
        <Field label="分类" error={errors.category}>{(field) => <Input {...field} maxLength={64} readOnly={mutation.isPending}
          value={fields.category} onChange={(event) => update("category", event.target.value)} />}</Field>
        <Field label="源包说明" error={errors.description}>{(field) => <Textarea {...field} maxLength={512} readOnly={mutation.isPending}
          value={fields.description} onChange={(event) => update("description", event.target.value)} />}</Field>
        {user.role === "admin" && <Checkbox label="设为官方推荐" checked={fields.is_official ?? false} disabled={mutation.isPending}
          onCheckedChange={(checked) => update("is_official", checked === true)} />}
        <PackSourcePicker userId={user.id} selected={sources} disabled={mutation.isPending}
          error={errors.source_ids} change={(next) => { setSources(next); mutation.reset(); }} />
      </div>
      {discard && <div className="overlay-body"><p role="status" className="source-confirm-box">放弃本次未保存的源包修改？</p></div>}
      <div className="form-actions">
        {discard ? <>
          <Button ref={resume} variant="secondary" onClick={() => setDiscard(false)}>继续编辑</Button>
          <Button variant="danger" onClick={close}>放弃修改</Button>
        </> : <>
          <Button variant="secondary" disabled={mutation.isPending} onClick={requestClose}>取消</Button>
          <Button type="submit" disabled={!valid} loading={mutation.isPending} loadingLabel="正在保存…">
            {pack ? "保存源包" : "发布源包"}
          </Button>
        </>}
      </div>
    </form>
  </Drawer>;
}

export function PackSubscribeDialog({ userId, pack, close, focusOnClose, saved }: Modal & {
  userId: string; pack: PackDetail; saved: (result: PackSubscribeResult) => void;
}) {
  const available = pack.items.filter((item) => !item.already_subscribed);
  const [selected, setSelected] = useState(() => new Set(available.map((item) => item.id)));
  const [group, setGroup] = useState("none");
  const [newName, setNewName] = useState("");
  const groups = useQuery({ ...groupQuery(userId), networkMode: "always" });
  const mutation = useMutation({
    networkMode: "always",
    mutationFn: (body: PackSubscribe) => api<PackSubscribeResult>(packPath(pack.id) + "/subscribe", { method: "POST", body }),
    onSuccess: saved,
  });
  const errors = mutation.error instanceof ApiError ? mutation.error.fields : {};
  const valid = selected.size > 0 && (group !== "new" || !!newName.trim());

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || mutation.isPending) return;
    mutation.mutate({
      source_ids: [...selected],
      ...(group === "new" ? { create_group_name: newName.trim() } : group !== "none" ? { group_id: group } : {}),
    });
  }

  return <Dialog open title="订阅源包" description={pack.name} focusOnClose={focusOnClose} className="source-pack-overlay"
    onOpenChange={(open) => { if (!open && !mutation.isPending) close(); }}>
    <form className="overlay-form" onSubmit={submit}>
      <div className="overlay-body form-fields">
        <FormError message={mutation.error ? errorMessage(mutation.error) : undefined} />
        <Field label="订阅分组" error={errors.group_id}>{(field) => <Select {...field} value={group} disabled={mutation.isPending} options={[
          { value: "none", label: "不分组" }, { value: "new", label: "新建分组" },
          ...(groups.data ?? []).map((item) => ({ value: item.id, label: item.name })),
        ]} onValueChange={(value) => { setGroup(value); mutation.reset(); }} />}</Field>
        {groups.isPending && <p className="muted" role="status">正在读取已有分组…</p>}
        {groups.isError && <div className="list-error" role="status">
          <span>无法读取已有分组。</span><Button variant="secondary" onClick={() => void groups.refetch()}>重试分组</Button>
        </div>}
        {group === "new" && <Field label="新分组名称" required error={errors.create_group_name}>
          {(field) => <Input {...field} required maxLength={128} value={newName} readOnly={mutation.isPending}
            onChange={(event) => { setNewName(event.target.value); mutation.reset(); }} />}
        </Field>}
        <fieldset className="source-pack-choice" disabled={mutation.isPending}>
          <legend>要订阅的信息源</legend>
          <p className="muted">已订阅的源会保留原来的分组。</p>
          {available.map((item) => <Checkbox key={item.id} label={item.title} checked={selected.has(item.id)}
            onCheckedChange={(checked) => setSelected((previous) => {
              const next = new Set(previous);
              if (checked === true) next.add(item.id);
              else next.delete(item.id);
              return next;
            })} />)}
        </fieldset>
      </div>
      <div className="form-actions">
        <Button variant="secondary" disabled={mutation.isPending} onClick={close}>取消</Button>
        <Button type="submit" disabled={!valid} loading={mutation.isPending} loadingLabel="正在订阅…">
          {"订阅 " + selected.size + " 个源"}
        </Button>
      </div>
    </form>
  </Dialog>;
}
