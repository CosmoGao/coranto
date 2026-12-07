import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, GripVertical, Plus, Settings2, Trash2 } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type PointerEvent } from "react";
import { useBlocker } from "react-router";
import { sessionKey, type User } from "../../api/accounts";
import { ApiError, errorMessage } from "../../api/client";
import {
  WALL_REFRESH_INTERVALS, resetWallLayout, saveWallLayout, wallLayoutKey,
  type PresentationSettings, type WallLayoutConfig, type WallLayoutView, type WallSpan, type WallWidget, type WallWidgetType,
} from "../../api/wall";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Dialog, Drawer } from "../../components/ui/Overlay";
import { FormError } from "../../components/ui/Surfaces";
import { WallWidgetFields } from "./WallWidgetFields";
import {
  WALL_SPAN_LABELS, WALL_WIDGET_LABELS, createWallWidget, layoutDraft, layoutErrors, moveWallWidget, wallWidgetTitle,
} from "./wallLayout";

const choices = (labels: Record<string, string>) => Object.entries(labels).map(([value, label]) => ({ value, label }));
const WIDGET_TYPES = choices(WALL_WIDGET_LABELS);
const SPANS = choices(WALL_SPAN_LABELS);
const REFRESH = WALL_REFRESH_INTERVALS.map((seconds) => ({ value: String(seconds), label: seconds + " 秒" }));
const DENSITIES = [{ value: "comfortable", label: "舒展" }, { value: "compact", label: "紧凑" }];
const MAX_WIDGETS = 12;
type Confirmation = "reset" | "discard";

export function WallLayoutDrawer({ user, layout, close, focusOnClose, onApplied }: {
  user: User; layout: WallLayoutView; close: () => void; focusOnClose: () => HTMLElement | null;
  onApplied: () => void;
}) {
  const cache = useQueryClient();
  const toast = useToast();
  const formId = useId();
  const [initial] = useState(() => layoutDraft(layout));
  const [draft, setDraft] = useState(initial);
  const [type, setType] = useState<WallWidgetType>("overview");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [failure, setFailure] = useState<{ message: string; fields: Record<string, string> } | null>(null);
  const fields = useRef<HTMLDivElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const focusAfterEdit = useRef<HTMLElement | string | null>(null);
  const confirmCancel = useRef<HTMLButtonElement>(null);
  const confirmOpener = useRef<HTMLElement | null>(null);
  const staleIds = new Set(layout.widgets.filter((widget) => widget.stale_refs_pruned).map(({ id }) => id));
  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);
  const navigation = useBlocker(dirty);
  const prompt = confirmation ?? (navigation.state === "blocked" ? "discard" : null);

  useEffect(() => {
    if (!dirty) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  useLayoutEffect(() => {
    const target = focusAfterEdit.current;
    focusAfterEdit.current = null;
    if (target === null) return;
    const button = typeof target === "string"
      ? fields.current?.querySelector<HTMLElement>(`[data-wall-widget-editor="${target}"] [data-wall-edit]`)
      : target;
    (button ?? addButton.current)?.focus();
  }, [draft.widgets]);

  function showErrors(message: string, errors: Record<string, string>) {
    setFailure({ message, fields: errors });
    const index = Object.keys(errors).map((key) => /^widgets\.(\d+)\./.exec(key)).find(Boolean)?.[1];
    if (index !== undefined) setExpandedId(draft.widgets[Number(index)]?.id ?? null);
  }

  const mutation = useMutation({
    mutationFn: (body: WallLayoutConfig | null) => body === null ? resetWallLayout() : saveWallLayout(body),
    onSuccess: async (saved, body) => {
      const queryKey = wallLayoutKey(user.id);
      await cache.cancelQueries({ queryKey });
      if (cache.getQueryData<User | null>(sessionKey)?.id !== user.id) return;
      cache.setQueryData(queryKey, saved);
      onApplied();
      close();
      toast(body === null ? "已恢复默认布局" : "已保存大屏布局");
    },
    onError: (error, body) => {
      if (body !== null) showErrors(errorMessage(error), error instanceof ApiError ? error.fields : {});
    },
  });

  function update(next: WallLayoutConfig) {
    setDraft(next);
    if (failure) setFailure(null);
  }

  function replaceWidget(next: WallWidget) {
    update({ ...draft, widgets: draft.widgets.map((widget) => widget.id === next.id ? next : widget) });
  }

  function openConfirmation(action: Confirmation) {
    confirmOpener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    mutation.reset();
    setConfirmation(action);
  }

  function requestClose() {
    if (mutation.isPending || prompt) return;
    if (dirty) openConfirmation("discard");
    else close();
  }

  function keepEditing() {
    if (navigation.state === "blocked") navigation.reset();
    setConfirmation(null);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (mutation.isPending || prompt) return;
    const errors = layoutErrors(draft);
    if (Object.keys(errors).length) {
      showErrors(errors.widgets ?? "请补全聚焦组件的筛选条件。", errors);
    } else {
      setFailure(null);
      mutation.mutate(draft);
    }
  }

  function addWidget() {
    if (draft.widgets.length >= MAX_WIDGETS) return;
    const widget = createWallWidget(type, draft.widgets);
    setExpandedId(widget.id);
    focusAfterEdit.current = widget.id;
    update({ ...draft, widgets: [...draft.widgets, widget] });
    setAnnouncement("已添加" + WALL_WIDGET_LABELS[type]);
  }

  function move(from: number, to: number, focus?: HTMLElement) {
    if (mutation.isPending) return;
    const widgets = moveWallWidget(draft.widgets, from, to);
    if (widgets === draft.widgets) return;
    focusAfterEdit.current = focus ?? null;
    update({ ...draft, widgets });
    setAnnouncement(`${wallWidgetTitle(widgets[to])}已移到第 ${to + 1} 位，共 ${widgets.length} 个组件。`);
  }

  function targetAt(event: PointerEvent<HTMLElement>) {
    return document.elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>("[data-wall-widget-editor]")?.dataset.wallWidgetEditor ?? null;
  }

  function dragMove(event: PointerEvent<HTMLElement>) {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const bounds = fields.current?.getBoundingClientRect();
    if (bounds) {
      if (event.clientY < bounds.top + 24) fields.current?.scrollBy(0, -24);
      if (event.clientY > bounds.bottom - 24) fields.current?.scrollBy(0, 24);
    }
    setDropTarget(targetAt(event));
  }

  function patchPresentation(settings: Partial<PresentationSettings>) {
    update({ ...draft, presentation: { ...draft.presentation, ...settings } });
  }

  return <Drawer open onOpenChange={(open) => { if (!open) requestClose(); }} focusOnClose={focusOnClose}
    className="wall-layout-drawer" title="自定义布局" description="管理大屏组件与投屏偏好。">
    <form className="overlay-form" onSubmit={submit}>
      <div className="overlay-body form-fields" ref={fields}>
        <FormError message={failure?.message} />
        <fieldset className="wall-layout-fields" disabled={mutation.isPending}>
          <legend className="wall-layout-heading">大屏组件</legend>
          <ol className="wall-layout-list">
            {draft.widgets.map((widget, index) => {
              const label = wallWidgetTitle(widget);
              const editing = expandedId === widget.id;
              const editorId = formId + "-" + widget.id;
              const referenceField = widget.type === "tag_feed" ? "tag_ids" : "source_ids";
              const last = index === draft.widgets.length - 1;
              return <li className="wall-widget-editor" key={widget.id} data-wall-widget-editor={widget.id}
                data-drop-target={dropTarget === widget.id || undefined}>
                <div className="wall-line">
                  <div className="wall-widget-caption">
                    <h3>{label}</h3>
                    <p className="muted">{WALL_SPAN_LABELS[widget.span]} · {widget.visible ? "显示" : "隐藏"}</p>
                  </div>
                  <div className="wall-widget-actions" role="group" aria-label={label + "操作"}>
                    <span className="wall-drag-handle" aria-hidden="true" title="拖动排序"
                      onPointerDown={(event) => {
                        if (!mutation.isPending && event.button === 0) {
                          event.currentTarget.setPointerCapture(event.pointerId);
                          setDropTarget(widget.id);
                        }
                      }}
                      onPointerMove={dragMove}
                      onPointerUp={(event) => {
                        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
                          const target = targetAt(event);
                          setDropTarget(null);
                          move(index, draft.widgets.findIndex(({ id }) => id === target));
                        }
                      }}
                      onLostPointerCapture={() => setDropTarget(null)}>
                      <GripVertical />
                    </span>
                    <Button variant="ghost" size="compact" iconOnly aria-label={"上移 " + label} aria-disabled={index === 0}
                      onClick={(event) => move(index, index - 1, event.currentTarget)}><ArrowUp aria-hidden="true" /></Button>
                    <Button variant="ghost" size="compact" iconOnly aria-label={"下移 " + label} aria-disabled={last}
                      onClick={(event) => move(index, index + 1, event.currentTarget)}><ArrowDown aria-hidden="true" /></Button>
                    <Button variant="secondary" size="compact" iconOnly data-wall-edit aria-label={"配置 " + label}
                      aria-controls={editorId} aria-expanded={editing} onClick={() => setExpandedId(editing ? null : widget.id)}>
                      <Settings2 aria-hidden="true" />
                    </Button>
                    <Button variant="ghost" size="compact" iconOnly aria-label={"移除 " + label}
                      onClick={() => {
                        focusAfterEdit.current = (draft.widgets[index + 1] ?? draft.widgets[index - 1])?.id ?? addButton.current;
                        update({ ...draft, widgets: draft.widgets.filter(({ id }) => id !== widget.id) });
                        setAnnouncement("已移除" + label);
                      }}><Trash2 aria-hidden="true" /></Button>
                  </div>
                </div>
                {staleIds.has(widget.id) && <p className="wall-stale">筛选引用已失效，请检查选择。</p>}
                <div className="wall-widget-fields" id={editorId} hidden={!editing}>
                  {editing && <>
                    <Field label="自定义标题">{(field) => <Input {...field} value={widget.title ?? ""} maxLength={64}
                      onChange={(event) => replaceWidget({ ...widget, title: event.target.value || null })} />}</Field>
                    <Field label="组件宽度">{(field) => <Select {...field} value={widget.span} options={SPANS}
                      onValueChange={(span) => replaceWidget({ ...widget, span: span as WallSpan })} />}</Field>
                    <Checkbox label="显示组件" checked={widget.visible}
                      onCheckedChange={(value) => replaceWidget({ ...widget, visible: value === true })} />
                    <WallWidgetFields widget={widget} userId={user.id} referenceError={failure?.fields[`widgets.${index}.config.${referenceField}`]}
                      onChange={replaceWidget} />
                  </>}
                </div>
              </li>;
            })}
          </ol>
          <span className="visually-hidden" aria-live="polite">{announcement}</span>
          <div className="wall-add-widget">
            <Field label="组件类型" help={draft.widgets.length >= MAX_WIDGETS ? "最多可添加 12 个组件。" : undefined}>
              {(field) => <Select {...field} options={WIDGET_TYPES} value={type}
                onValueChange={(value) => setType(value as WallWidgetType)} />}
            </Field>
            <Button ref={addButton} variant="secondary" disabled={draft.widgets.length >= MAX_WIDGETS}
              onClick={addWidget}><Plus aria-hidden="true" />添加组件</Button>
          </div>
        </fieldset>
        <fieldset className="wall-layout-fields" disabled={mutation.isPending}>
          <legend className="wall-layout-heading">投屏偏好</legend>
          <Field label="刷新间隔">{(field) => <Select {...field} options={REFRESH}
            value={String(draft.presentation.refresh_interval_seconds)}
            onValueChange={(value) => patchPresentation({ refresh_interval_seconds: Number(value) as PresentationSettings["refresh_interval_seconds"] })} />
          }</Field>
          <Field label="显示密度">{(field) => <Select {...field} options={DENSITIES} value={draft.presentation.density}
            onValueChange={(value) => patchPresentation({ density: value as PresentationSettings["density"] })} />
          }</Field>
          <Checkbox label="显示时钟" checked={draft.presentation.show_clock}
            onCheckedChange={(value) => patchPresentation({ show_clock: value === true })} />
        </fieldset>
      </div>
      <div className="form-actions">
        <Button variant="secondary" disabled={mutation.isPending} onClick={() => openConfirmation("reset")}>恢复默认布局</Button>
        <Button variant="secondary" disabled={mutation.isPending} onClick={requestClose}>取消</Button>
        <Button type="submit" loading={mutation.isPending && prompt === null} disabled={mutation.isPending}
          loadingLabel="正在保存…">保存布局</Button>
      </div>
    </form>
    <Dialog open={prompt !== null} onOpenChange={(open) => { if (!open && !mutation.isPending) keepEditing(); }}
      focusOnOpen={() => {
        if (navigation.state === "blocked" && document.activeElement instanceof HTMLElement) {
          confirmOpener.current = document.activeElement;
        }
        return confirmCancel.current;
      }} focusOnClose={() => confirmOpener.current}
      title={prompt === "reset" ? "恢复默认布局？" : "放弃本次修改？"}
      description={prompt === "reset" ? "此操作将清除已保存的组件和投屏偏好，以及本次尚未保存的修改。"
        : "本次布局修改尚未保存。"}>
      <div className="overlay-form">
        {prompt === "reset" && mutation.error &&
          <div className="overlay-body"><FormError message={errorMessage(mutation.error)} /></div>}
        <div className="form-actions wall-confirm-actions">
          <Button variant="secondary" ref={confirmCancel} disabled={mutation.isPending}
            onClick={keepEditing}>{prompt === "reset" ? "取消" : "继续编辑"}</Button>
          {prompt === "reset" ? <Button variant="danger" loading={mutation.isPending} loadingLabel="正在恢复…"
            onClick={() => mutation.mutate(null)}>恢复默认布局</Button>
            : <Button variant="danger" disabled={mutation.isPending} onClick={() => {
              if (navigation.state === "blocked") navigation.proceed();
              close();
            }}>放弃修改</Button>}
        </div>
      </div>
    </Dialog>
  </Drawer>;
}
