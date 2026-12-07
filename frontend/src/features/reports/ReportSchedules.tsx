import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, History, Plus } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { api, errorMessage } from "../../api/client";
import { readerSourcesQuery, tagOptions, tagQuery } from "../../api/reader";
import { reportsKey, templateQuery } from "../../api/reports";
import {
  channelsQuery, isDeliveryActive, isRunActive, scheduleKey, scheduleRunsQuery, schedulesQuery,
  type Schedule, type ScheduleFields, type ScheduleRun, type ScheduleType,
} from "../../api/schedules";
import { formatTime, groupQuery } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select, Textarea } from "../../components/ui/Fields";
import { useToast } from "../../components/ui/Feedback";
import { Drawer } from "../../components/ui/Overlay";
import { Badge, Card, EmptyState, FormError, Skeleton, Table } from "../../components/ui/Surfaces";
import { MultiSelect } from "./ArticleSelection";
import { DeleteConfirm, ReportReadError } from "./ReportControls";
import { DeliveryTable, fieldError, ReportEditor, RunBadge } from "./ScheduleControls";

const BASE = "/report-schedules";
const LABELS: Record<ScheduleType, string> = { daily: "日报", weekly: "周报", cron: "Cron" };
const TYPES = (Object.entries(LABELS) as [ScheduleType, string][]).map(([value, label]) => ({ value, label }));
const DAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];

function localTime(value: string | null, timezone: string) {
  if (!value) return "—";
  try {
    return new Intl.DateTimeFormat("zh-CN", { timeZone: timezone, dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
  } catch {
    return formatTime(value);
  }
}

function ids(value: string[] | string | undefined) {
  return typeof value === "string" ? [value] : (value ?? []);
}

function ScheduleEditor({ schedule, userId, close, focusOnClose }: {
  schedule: Schedule | null; userId: string; close: () => void; focusOnClose: () => HTMLElement | null;
}) {
  const cache = useQueryClient();
  const toast = useToast();
  const templates = useQuery(templateQuery(userId));
  const channels = useQuery(channelsQuery(userId));
  const sources = useQuery(readerSourcesQuery(userId));
  const tags = useQuery(tagQuery(userId));
  const groups = useQuery(groupQuery(userId));
  const [draft, setDraft] = useState<ScheduleFields>(schedule ?? {
    name: "", schedule_type: "daily", schedule_config: { hour: 8, minute: 30 }, timezone: "Asia/Shanghai",
    lookback_hours: 24, max_articles: 30, skip_if_empty: true, filter_config: { dedupe_clusters: true },
    template_id: null, extra_instructions: null, channel_ids: [], is_enabled: true,
  });
  const [dirty, setDirty] = useState(false);
  const [weekdayError, setWeekdayError] = useState("");
  const save = useMutation({
    mutationFn: () => api<Schedule>(schedule ? `${BASE}/${schedule.id}` : BASE, {
      method: schedule ? "PATCH" : "POST", body: draft,
    }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: scheduleKey(userId) });
      toast(schedule ? "简报计划已更新" : "简报计划已创建");
      close();
    },
  });
  function change<K extends keyof ScheduleFields>(key: K, value: ScheduleFields[K]) {
    setDraft((previous) => ({ ...previous, [key]: value }));
    setDirty(true);
  }
  function filter<K extends keyof ScheduleFields["filter_config"]>(key: K, value: ScheduleFields["filter_config"][K]) {
    change("filter_config", { ...draft.filter_config, [key]: value });
  }
  function changeType(value: ScheduleType) {
    setDraft((old) => ({ ...old, schedule_type: value,
      schedule_config: value === "daily" ? { hour: 8, minute: 30 }
        : value === "weekly" ? { hour: 9, minute: 0, weekdays: [0] } : { expression: "0 8 * * 1-5" },
      lookback_hours: old.lookback_hours === (old.schedule_type === "weekly" ? 168 : 24)
        ? (value === "weekly" ? 168 : 24) : old.lookback_hours,
    }));
    setWeekdayError("");
    setDirty(true);
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (draft.schedule_type === "weekly" && !draft.schedule_config.weekdays?.length) {
      setWeekdayError("请选择至少一个运行日。");
      event.currentTarget.querySelector<HTMLElement>('[role="checkbox"][data-weekday]')?.focus();
      return;
    }
    save.mutate();
  }

  const tagChoices = tagOptions(tags.data ?? []);
  const filterConfig = draft.filter_config;
  const scheduleConfig = draft.schedule_config;
  const timeError = fieldError(save.error, "schedule_config");
  const weekdayErrorId = useId();
  const selectionsError = templates.error ?? channels.error ?? groups.error;
  const templateChoices = (templates.data ?? []).map((template) => ({
    value: template.id, label: template.visibility === "shared" ? "团队 · " + template.name : template.name,
  }));
  const missingTemplate = !!(templates.isSuccess && draft.template_id
    && !templateChoices.some(({ value }) => value === draft.template_id));
  if (missingTemplate && draft.template_id) templateChoices.push({ value: draft.template_id, label: "原模板已不可用" });
  return <ReportEditor title={schedule ? "编辑简报计划" : "新建简报计划"}
    description="设置运行时间、选材范围与推送通道。" submitLabel="保存计划"
    onSubmit={submit} saving={save.isPending} error={save.error} dirty={dirty} close={close} focusOnClose={focusOnClose}>
    <Field label="计划名称" required error={fieldError(save.error, "name")}>{(field) =>
      <Input {...field} required value={draft.name} maxLength={128} onChange={(event) => change("name", event.target.value)} />}</Field>
    <Field label="运行频率">{(field) => <Select {...field} options={TYPES} value={draft.schedule_type}
      onValueChange={(value) => changeType(value as ScheduleType)} />}</Field>
    {draft.schedule_type === "cron" ? <Field label="Cron 表达式" required error={timeError}
      help="五字段格式，依次填写分、时、日、月、星期。两次触发至少相隔 60 分钟。">{(field) =>
      <Input {...field} required maxLength={128} value={scheduleConfig.expression}
        onChange={(event) => change("schedule_config", { expression: event.target.value })} />}
    </Field> : <Field label="运行时间" required error={timeError}>{(field) =>
      <Input {...field} type="time" required
        value={scheduleConfig.hour === undefined || scheduleConfig.minute === undefined ? ""
          : [scheduleConfig.hour, scheduleConfig.minute].map((part) => String(part).padStart(2, "0")).join(":")}
        onChange={(event) => {
          const [hour, minute] = event.target.value.split(":").map(Number);
          change("schedule_config", { ...scheduleConfig, hour: event.target.value ? hour : undefined, minute });
        }} />}</Field>}
    {draft.schedule_type === "weekly" && <fieldset className="report-check-options" aria-describedby={weekdayError ? weekdayErrorId : undefined}>
      <legend>运行日</legend>
      <div className="report-actions">{DAYS.map((day, index) => {
        const chosen = scheduleConfig.weekdays ?? [];
        return <Checkbox key={day} label={day} data-weekday checked={chosen.includes(index)}
          aria-describedby={weekdayError ? weekdayErrorId : undefined}
          onCheckedChange={(checked) => {
            change("schedule_config", { ...scheduleConfig, weekdays: checked ? [...chosen, index] : chosen.filter((value) => value !== index) });
            setWeekdayError("");
          }} />;
      })}</div>
      {weekdayError && <p id={weekdayErrorId} className="field-error" role="alert">{weekdayError}</p>}
    </fieldset>}
    <Field label="时区" required error={fieldError(save.error, "timezone")} help="使用 IANA 名称，例如 Asia/Shanghai。">{(field) =>
      <Input {...field} required maxLength={64} value={draft.timezone}
        onChange={(event) => change("timezone", event.target.value)} />}</Field>
    <div className="report-filter-grid">
      <Field label="回看窗口（小时）" required error={fieldError(save.error, "lookback_hours")}>{(field) =>
        <Input {...field} required type="number" min={1} max={720} value={draft.lookback_hours || ""}
          onChange={(event) => change("lookback_hours", Number(event.target.value))} />}</Field>
      <Field label="最多选材（篇）" required error={fieldError(save.error, "max_articles")}>{(field) =>
        <Input {...field} required type="number" min={1} max={200} value={draft.max_articles || ""}
          onChange={(event) => change("max_articles", Number(event.target.value))} />}</Field>
    </div>
    <fieldset className="report-check-options">
      <legend>选材筛选</legend>
      <div className="form-fields">
        <Field label="关键词" error={fieldError(save.error, "filter_config")}>{(field) =>
          <Input {...field} maxLength={255} value={filterConfig.q ?? ""} onChange={(event) => filter("q", event.target.value)} />}</Field>
        <MultiSelect label="信息源" options={(sources.data ?? []).map((source) => ({
          value: source.id, label: source.subscription.custom_title || source.title,
        }))} selected={ids(filterConfig.source_id)} change={(value) => filter("source_id", value)}
          loading={sources.isPending} error={sources.error} retry={() => void sources.refetch()} />
        <Field label="信息源分组">{(field) => <Select {...field} value={filterConfig.group_id ?? "all"}
          options={[{ value: "all", label: "所有分组" }, ...(groups.data ?? []).map((group) => ({ value: group.id, label: group.name }))]}
          disabled={groups.isPending || groups.isError} onValueChange={(value) => filter("group_id", value === "all" ? null : value)} />}</Field>
        <MultiSelect label="包含标签" options={tagChoices} selected={ids(filterConfig.tag_ids)}
          change={(value) => filter("tag_ids", value)} loading={tags.isPending} error={tags.error} retry={() => void tags.refetch()} />
        <Field label="标签组合方式">{(field) => <Select {...field} value={filterConfig.tag_mode ?? "or"}
          options={[{ value: "or", label: "任一标签" }, { value: "and", label: "全部标签" }]}
          onValueChange={(value) => filter("tag_mode", value as "or" | "and")} />}</Field>
        <MultiSelect label="排除标签" options={tagChoices} selected={filterConfig.exclude_tag_ids ?? []}
          change={(value) => filter("exclude_tag_ids", value)} loading={tags.isPending} error={tags.error} retry={() => void tags.refetch()} />
        <Field label="日期字段">{(field) => <Select {...field} value={filterConfig.date_field ?? "published_at"}
          options={[{ value: "published_at", label: "发布时间" }, { value: "fetched_at", label: "采集时间" }]}
          onValueChange={(value) => filter("date_field", value as typeof filterConfig.date_field)} />}</Field>
        <Field label="最低重要性">{(field) => <Select {...field} value={String(filterConfig.min_importance ?? "all")}
          options={[{ value: "all", label: "不限" }, ...[1, 2, 3, 4, 5].map((value) => ({ value: String(value), label: String(value) }))]}
          onValueChange={(value) => filter("min_importance", value === "all" ? null : Number(value))} />}</Field>
        <Checkbox label="合并跨源近似重复" checked={filterConfig.dedupe_clusters ?? true}
          onCheckedChange={(checked) => filter("dedupe_clusters", checked === true)} />
      </div>
    </fieldset>
    {selectionsError && <ReportReadError title="部分计划选项加载失败" error={selectionsError} retry={() => {
      if (templates.isError) void templates.refetch();
      if (channels.isError) void channels.refetch();
      if (groups.isError) void groups.refetch();
    }} />}
    <Field label="报告模板" error={fieldError(save.error, "template_id")}
      help={missingTemplate ? "请为此计划改选一个可用模板。" : undefined}>{(field) =>
      <Select {...field} value={draft.template_id ?? "default"} disabled={templates.isPending || templates.isError}
        options={[{ value: "default", label: "默认综合报告" }, ...templateChoices]}
        onValueChange={(value) => change("template_id", value === "default" ? null : value)} />}</Field>
    <Field label="附加要求" error={fieldError(save.error, "extra_instructions")}>{(field) =>
      <Textarea {...field} maxLength={4000} value={draft.extra_instructions ?? ""}
        onChange={(event) => change("extra_instructions", event.target.value || null)} />}</Field>
    <fieldset className="report-check-options">
      <legend>绑定推送通道</legend>
      {channels.isPending && <Skeleton label="正在加载推送通道…" rows={2} />}
      {channels.data?.length === 0 && <p className="muted">暂无通道。生成的报告仍会归档。</p>}
      {fieldError(save.error, "channel_ids") && <p className="field-error">{fieldError(save.error, "channel_ids")}</p>}
      {channels.data?.map((channel) => <Checkbox key={channel.id}
        label={channel.name + (channel.is_enabled ? "" : "（已停用）")}
        checked={draft.channel_ids.includes(channel.id)}
        disabled={draft.channel_ids.length >= 30 && !draft.channel_ids.includes(channel.id)}
        onCheckedChange={(checked) => change("channel_ids", checked
          ? [...draft.channel_ids, channel.id] : draft.channel_ids.filter((id) => id !== channel.id))} />)}
    </fieldset>
    <Checkbox label="没有匹配文章时跳过本次运行" checked={draft.skip_if_empty}
      onCheckedChange={(checked) => change("skip_if_empty", checked === true)} />
    <Checkbox label="启用定时运行" checked={draft.is_enabled}
      onCheckedChange={(checked) => change("is_enabled", checked === true)} />
  </ReportEditor>;
}

function RunHistory({ schedule, userId, close, focusOnClose }: {
  schedule: Schedule; userId: string; close: () => void; focusOnClose: () => HTMLElement | null;
}) {
  const runs = useQuery({
    ...scheduleRunsQuery(userId, schedule.id),
    refetchInterval: ({ state }) => state.data?.some((run) => isRunActive(run.status) || run.deliveries.some(isDeliveryActive)) ? 3000 : 30_000,
  });
  return <Drawer open title="运行与推送历史" description={schedule.name}
    focusOnClose={focusOnClose} onOpenChange={(open) => { if (!open) close(); }}>
    <div className="overlay-form">
      <div className="overlay-body form-fields">
        {runs.isPending && <Skeleton label="正在加载运行与推送历史…" />}
        {runs.isError && <ReportReadError title="无法加载运行历史" error={runs.error} retry={() => void runs.refetch()} />}
        {runs.data?.length === 0 && <EmptyState icon={History} title="暂无运行记录" description="到达运行时间或手动试跑后会显示记录。" />}
        {runs.data?.map((run) => <Card className="report-block" key={run.id}>
          <div className="report-toolbar">
            <h3>{localTime(run.scheduled_for, schedule.timezone)}</h3>
            <RunBadge status={run.status} />
          </div>
          <p className="muted">{run.trigger_mode === "manual" ? "手动试跑" : "定时运行"} · 命中 {run.matched_articles} 篇</p>
          {run.error_summary && <p className="field-error">{run.error_summary}</p>}
          {run.report_id && <Link to={`/reports/${run.report_id}`}>查看归档报告</Link>}
          {!!run.deliveries.length && <DeliveryTable items={run.deliveries} userId={userId}
            label={`${localTime(run.scheduled_for, schedule.timezone)} 的推送记录`} />}
        </Card>)}
      </div>
      <div className="form-actions"><Button variant="secondary" onClick={close}>完成</Button></div>
    </div>
  </Drawer>;
}

export function ReportSchedules({ userId }: { userId: string }) {
  const cache = useQueryClient();
  const toast = useToast();
  const list = useQuery({
    ...schedulesQuery(userId),
    refetchInterval: ({ state }) => state.data?.some(({ last_run_status }) => isRunActive(last_run_status)) ? 3000 : 30_000,
  });
  const [editing, setEditing] = useState<Schedule | null>();
  const [history, setHistory] = useState<Schedule>();
  const [deleting, setDeleting] = useState<Schedule>();
  const [running, setRunning] = useState<string>();
  const opener = useRef<HTMLButtonElement>(null);
  const create = useRef<HTMLButtonElement>(null);
  const start = useMutation({
    mutationFn: (schedule: Schedule) => api<ScheduleRun>(`${BASE}/${schedule.id}/run-now`, { method: "POST" }),
    onSuccess: (_run, schedule) => {
      void cache.invalidateQueries({ queryKey: scheduleKey(userId) });
      void cache.invalidateQueries({ queryKey: reportsKey(userId) });
      setHistory(schedule);
      toast("简报试跑已排队");
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api<void>(`${BASE}/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      opener.current = null;
      setDeleting(undefined);
      void cache.invalidateQueries({ queryKey: scheduleKey(userId) });
      toast("简报计划已删除");
    },
  });
  function focusOnClose() { return opener.current?.isConnected ? opener.current : create.current; }

  return <Card className="report-block">
    <div className="report-toolbar">
      <h2>定时简报</h2>
      <Button ref={create} onClick={(event) => { opener.current = event.currentTarget; setEditing(null); }}>
        <Plus aria-hidden="true" />新建计划
      </Button>
    </div>
    {list.isPending && <Skeleton label="正在加载简报计划…" />}
    {list.isError && <ReportReadError title="无法加载简报计划" error={list.error} retry={() => void list.refetch()} />}
    {list.data && (list.data.length ? <>
      <Table className="report-responsive-table" label="定时简报计划列表" caption="定时简报计划">
        <thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">计划</th><th role="columnheader" scope="col">下次运行</th><th role="columnheader" scope="col">最近状态</th><th role="columnheader" scope="col">操作</th></tr></thead>
        <tbody role="rowgroup">{list.data.map((schedule) => <tr role="row" key={schedule.id}>
          <th role="rowheader" scope="row">{schedule.name}
            <div className="muted">{LABELS[schedule.schedule_type]} · {schedule.lookback_hours} 小时</div></th>
          <td role="cell"><span className="report-mobile-label" aria-hidden="true">下次运行</span>{schedule.is_enabled ? localTime(schedule.next_run_at, schedule.timezone) : <Badge>已暂停</Badge>}
            <div className="muted">{schedule.timezone}</div></td>
          <td role="cell"><span className="report-mobile-label" aria-hidden="true">最近状态</span>{schedule.last_run_status ? <RunBadge status={schedule.last_run_status} /> : <span className="muted">尚未运行</span>}
            {schedule.last_run_at && <div className="muted">{localTime(schedule.last_run_at, schedule.timezone)}</div>}</td>
          <td role="cell"><div className="report-actions">
            <Button size="compact" variant="secondary" aria-label={`立即试跑 ${schedule.name}`}
              loading={start.isPending && running === schedule.id} disabled={start.isPending && running !== schedule.id}
              loadingLabel="正在排队…" onClick={(event) => {
                opener.current = event.currentTarget; setRunning(schedule.id); start.mutate(schedule);
              }}>立即试跑</Button>
            <Button size="compact" variant="ghost" aria-label={`查看运行历史 ${schedule.name}`}
              onClick={(event) => { opener.current = event.currentTarget; setHistory(schedule); }}>运行历史</Button>
            <Button size="compact" variant="ghost" aria-label={`编辑 ${schedule.name}`}
              onClick={(event) => { opener.current = event.currentTarget; setEditing(schedule); }}>编辑</Button>
            <Button size="compact" variant="ghost" aria-label={`删除 ${schedule.name}`}
              onClick={(event) => { opener.current = event.currentTarget; remove.reset(); setDeleting(schedule); }}>删除</Button>
          </div></td>
        </tr>)}</tbody>
      </Table>
      <FormError message={start.error ? errorMessage(start.error) : undefined} />
    </> : <EmptyState icon={CalendarClock} title="暂无简报计划" description="设置运行频率与选材范围，自动生成归档报告。" heading="h3" />)}
    {editing !== undefined && <ScheduleEditor schedule={editing} userId={userId} close={() => setEditing(undefined)} focusOnClose={focusOnClose} />}
    {history && <RunHistory schedule={history} userId={userId} close={() => setHistory(undefined)} focusOnClose={focusOnClose} />}
    {deleting && <DeleteConfirm kind="简报计划" name={deleting.name} busy={remove.isPending} error={remove.error}
      close={() => setDeleting(undefined)} remove={() => remove.mutate(deleting.id)} focusOnClose={focusOnClose} />}
  </Card>;
}
