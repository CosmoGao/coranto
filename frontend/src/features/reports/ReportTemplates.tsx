import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, FilePenLine, Plus } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from "react";
import { api, ApiError, errorMessage } from "../../api/client";
import { templateKey, templateQuery, type Template, type TemplateFields } from "../../api/reports";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input, Textarea } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Card, FormError, Skeleton } from "../../components/ui/Surfaces";
import { DeleteConfirm, ReportReadError } from "./ReportControls";

const NEW_TEMPLATE: TemplateFields = {
  name: "", description: "", system_prompt: "", user_prompt_template: "",
  output_structure_hint: null, default_language: "zh-CN", model_tier: "reasoning",
};

function initialFields(template?: Template, copying?: boolean): TemplateFields {
  if (!template) return NEW_TEMPLATE;
  return {
    name: copying ? (template.name + " 副本").slice(0, 128) : template.name,
    description: template.description,
    system_prompt: template.system_prompt,
    user_prompt_template: template.user_prompt_template,
    output_structure_hint: template.output_structure_hint,
    default_language: template.default_language,
    model_tier: template.model_tier,
  };
}

function TemplateEditor({ template, copying, saved, close, focusOnClose }: {
  template?: Template; copying?: boolean; saved: (created: boolean) => void; close: () => void;
  focusOnClose: () => HTMLElement | null;
}) {
  const [initial] = useState(() => initialFields(template, copying));
  const [fields, setFields] = useState(initial);
  const [discard, setDiscard] = useState(false);
  const confirmCancel = useRef<HTMLButtonElement>(null);
  const original = template && !copying ? template.id : "";
  const editor = useMutation({
    mutationFn: (body: TemplateFields) => api<Template>(original ? "/report-templates/" + original : "/report-templates", {
      method: original ? "PATCH" : "POST", body,
    }),
    onSuccess: () => saved(!original),
  });
  const errors = editor.error instanceof ApiError ? editor.error.fields : {};
  useEffect(() => { if (discard) confirmCancel.current?.focus(); }, [discard]);

  function update<K extends keyof TemplateFields>(key: K, value: TemplateFields[K]) {
    setFields((current) => ({ ...current, [key]: value }));
    if (editor.error) editor.reset();
  }
  function requestClose() {
    if (editor.isPending) return;
    if (JSON.stringify(fields) !== JSON.stringify(initial)) {
      setDiscard(true);
    } else {
      close();
    }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    editor.mutate(fields);
  }

  return <Dialog open title={original ? "编辑提示词模板" : copying ? "复制为个人模板" : "新建提示词模板"}
    description="个人模板仅在当前账号中可见。" focusOnClose={focusOnClose}
    onOpenChange={(open) => {
      if (!open) {
        if (discard) setDiscard(false);
        else requestClose();
      }
    }}>
    <form className="overlay-form" onSubmit={submit}>
      <div className="overlay-body form-fields" hidden={discard}>
        <FormError message={editor.error ? errorMessage(editor.error) : undefined} />
        <Field label="模板名称" error={errors.name} required>{(field) => <Input {...field} required maxLength={128}
          value={fields.name} onChange={(event) => update("name", event.target.value)} />}</Field>
        <Field label="用途说明" error={errors.description}>{(field) => <Input {...field} maxLength={512}
          value={fields.description} onChange={(event) => update("description", event.target.value)} />}</Field>
        <Field label="系统提示词" error={errors.system_prompt} required>{(field) => <Textarea {...field} required maxLength={8000}
          value={fields.system_prompt} onChange={(event) => update("system_prompt", event.target.value)} />}</Field>
        <Field label="用户提示词" error={errors.user_prompt_template} required
          help="可用变量 {{date_range}}、{{article_count}}、{{language}}、{{extra_requirements}}。">
          {(field) => <Textarea {...field} required maxLength={8000} value={fields.user_prompt_template}
            onChange={(event) => update("user_prompt_template", event.target.value)} />}
        </Field>
        <Field label="章节结构" error={errors.output_structure_hint}>{(field) => <Textarea {...field} maxLength={2000}
          value={fields.output_structure_hint ?? ""} onChange={(event) => update("output_structure_hint", event.target.value || null)} />}</Field>
        <Field label="默认输出语言" help="例如 zh-CN 或 en。" error={errors.default_language} required>{(field) =>
          <Input {...field} required value={fields.default_language} maxLength={16} pattern="[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{2,8})?"
            onChange={(event) => update("default_language", event.target.value)} />
        }</Field>
      </div>
      {discard && <div className="overlay-body"><p role="status">放弃本次未保存的模板修改？</p></div>}
      <div className="form-actions">
        {discard ? <>
          <Button ref={confirmCancel} variant="secondary" onClick={() => setDiscard(false)}>继续编辑</Button>
          <Button variant="danger" onClick={close}>放弃修改</Button>
        </> : <>
          <Button variant="secondary" disabled={editor.isPending} onClick={requestClose}>取消</Button>
          <Button type="submit" loading={editor.isPending} loadingLabel="正在保存…">保存模板</Button>
        </>}
      </div>
    </form>
  </Dialog>;
}

export function ReportTemplates({ userId }: { userId: string }) {
  const client = useQueryClient();
  const toast = useToast();
  const templates = useQuery(templateQuery(userId));
  const [editor, setEditor] = useState<{ template?: Template; copying?: boolean } | null>(null);
  const [deleting, setDeleting] = useState<Template | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const focusOnClose = () => opener.current?.isConnected ? opener.current : add.current;
  const refresh = () => void client.invalidateQueries({ queryKey: templateKey(userId) });

  const remove = useMutation({
    mutationFn: (id: string) => api<void>("/report-templates/" + id, { method: "DELETE" }),
    onSuccess: () => { setDeleting(null); refresh(); toast("已删除个人模板"); },
  });

  function open(event: MouseEvent<HTMLButtonElement>, template?: Template, copying?: boolean) {
    opener.current = event.currentTarget;
    setEditor({ template, copying });
  }

  return <section className="report-section" aria-label="提示词模板">
    <div className="report-toolbar">
      <h2>模板库</h2>
      <Button ref={add} onClick={(event) => open(event)}><Plus aria-hidden="true" />新建模板</Button>
    </div>
    {templates.isPending && <Skeleton label="正在加载提示词模板…" />}
    {templates.isError && <ReportReadError title="无法加载提示词模板" error={templates.error} retry={() => void templates.refetch()} />}
    {templates.data && [true, false].map((system) => {
      const group = templates.data.filter((template) => template.is_system === system);
      return <section key={String(system)} className="report-section">
        <h3>{system ? "系统预置模板" : "个人模板"}</h3>
        {!group.length && <p className="muted">{system ? "暂无可用系统模板。" : "可新建个人模板，或复制系统模板后修改。"}</p>}
        {group.length > 0 && <ul className="report-template-list">
          {group.map((template) => <li key={template.id}>
            <Card className="report-block">
              <h4>{template.name}</h4>
              {template.description && <p className="muted">{template.description}</p>}
              <details className="template-description">
                <summary>查看提示词</summary>
                <dl>
                  <dt>系统提示词</dt><dd>{template.system_prompt}</dd>
                  <dt>用户提示词</dt><dd>{template.user_prompt_template}</dd>
                  <dt>章节结构</dt><dd>{template.output_structure_hint || "—"}</dd>
                  <dt>默认输出语言</dt><dd>{template.default_language}</dd>
                </dl>
              </details>
              <div className="report-actions">
                {system ? <Button variant="secondary" onClick={(event) => open(event, template, true)}>
                  <Copy aria-hidden="true" />复制为个人模板
                </Button> : <>
                  <Button variant="secondary" onClick={(event) => open(event, template)}><FilePenLine aria-hidden="true" />编辑模板</Button>
                  <Button variant="ghost" onClick={(event) => {
                    opener.current = event.currentTarget; remove.reset(); setDeleting(template);
                  }}>删除模板</Button>
                </>}
              </div>
            </Card>
          </li>)}
        </ul>}
      </section>;
    })}
    {editor && <TemplateEditor {...editor} close={() => setEditor(null)} focusOnClose={focusOnClose}
      saved={(created) => { setEditor(null); refresh(); toast(created ? "个人模板已创建" : "个人模板已保存"); }} />}
    {deleting && <DeleteConfirm kind="模板" name={deleting.name} busy={remove.isPending} error={remove.error}
      focusOnClose={focusOnClose} close={() => setDeleting(null)} remove={() => remove.mutate(deleting.id)} />}
  </section>;
}
