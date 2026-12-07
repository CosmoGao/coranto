import { useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { useId } from "react";
import { readerSourcesQuery, tagOptions, tagQuery } from "../../api/reader";
import type { WallWidget } from "../../api/wall";
import { Checkbox, Field, Select } from "../../components/ui/Fields";
import { CLUSTER_WINDOWS } from "./wallLayout";
import { WallQueryContent } from "./WallQueryContent";

type Choice = { value: string; label: string };

function Options<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: Choice[]; onChange: (value: T) => void;
}) {
  return <Field label={label}>{(field) =>
    <Select {...field} value={value} options={options} onValueChange={(next) => onChange(next as T)} />
  }</Field>;
}

function Count({ label, value, min, max, onChange }: {
  label: string; value: number; min: number; max: number; onChange: (value: number) => void;
}) {
  const options = Array.from({ length: max - min + 1 }, (_, index) => String(min + index));
  return <Options label={label} value={String(value)}
    options={options.map((item) => ({ value: item, label: item }))}
    onChange={(next) => onChange(Number(next))} />;
}

function FeedReferences({ userId, by, selected, onChange, error }: {
  userId: string; by: "tag" | "source"; selected: string[]; onChange: (ids: string[]) => void; error?: string;
}) {
  const id = useId();
  const tags = useQuery({ ...tagQuery(userId), enabled: by === "tag", select: tagOptions });
  const sources = useQuery({
    ...readerSourcesQuery(userId), enabled: by === "source",
    select: (items) => items.map((source) => ({
      value: source.id, label: source.subscription.custom_title ?? source.title,
    })),
  });
  const label = by === "tag" ? "标签" : "信息源";
  return <fieldset className="wall-reference-field" aria-invalid={!!error}
    aria-describedby={error ? id + "-help " + id + "-error" : id + "-help"}>
    <legend>{label} <span className="field-required">必选</span></legend>
    <p id={id + "-help"} className="field-help">选择 1 至 10 项。已选 {selected.length} 项。</p>
    <WallQueryContent query={by === "tag" ? tags : sources} label={label}>{(options) => {
      const unavailable = selected.filter((value) => !options.some((option) => option.value === value))
        .map((value) => ({ value, label: "已失效的" + label }));
      const choices = [...options, ...unavailable];
      return choices.length ? <div className="wall-reference-options">
        {choices.map(({ value, label: name }) => {
          const checked = selected.includes(value);
          return <Checkbox key={value} label={name} checked={checked} disabled={!checked && selected.length >= 10}
            onCheckedChange={(next) => onChange(next === true ? [...selected, value] : selected.filter((item) => item !== value))} />;
        })}
      </div> : <p className="muted">当前没有可选{label}。</p>;
    }}</WallQueryContent>
    {error && <p id={id + "-error"} className="field-error"><CircleAlert aria-hidden="true" />{error}</p>}
  </fieldset>;
}

export function WallWidgetFields({ widget, onChange, userId, referenceError }: {
  widget: WallWidget; onChange: (value: WallWidget) => void; userId: string; referenceError?: string;
}) {
  switch (widget.type) {
    case "overview": return null;
    case "columns": return <>
      <Options label="分栏方式" value={widget.config.group_by}
        options={[{ value: "tag", label: "主题标签" }, { value: "source", label: "信息源" }]}
        onChange={(group_by) => onChange({ ...widget, config: { ...widget.config, group_by } })} />
      <Count label="每栏文章数" value={widget.config.limit_per_col} min={3} max={12}
        onChange={(limit_per_col) => onChange({ ...widget, config: { ...widget.config, limit_per_col } })} />
    </>;
    case "clusters": return <>
      <Options label="事件时间范围" value={widget.config.window} options={CLUSTER_WINDOWS}
        onChange={(window) => onChange({ ...widget, config: { ...widget.config, window } })} />
      <Count label="事件数量" value={widget.config.limit} min={3} max={12}
        onChange={(limit) => onChange({ ...widget, config: { ...widget.config, limit } })} />
      <Checkbox label="仅显示多源事件" checked={widget.config.multi_source_only}
        onCheckedChange={(value) => onChange({ ...widget, config: { ...widget.config, multi_source_only: value === true } })} />
    </>;
    case "stream": return <Count label="情报条数" value={widget.config.limit} min={4} max={20}
      onChange={(limit) => onChange({ ...widget, config: { limit } })} />;
    case "trends": return <>
      <Options label="趋势时间范围" value={widget.config.window}
        options={[{ value: "24h", label: "近 24 小时" }, { value: "7d", label: "近 7 天" }]}
        onChange={(window) => onChange({ ...widget, config: { ...widget.config, window } })} />
      <Options label="趋势展示方式" value={widget.config.view}
        options={[{ value: "chart", label: "图表" }, { value: "table", label: "数据表" }]}
        onChange={(view) => onChange({ ...widget, config: { ...widget.config, view } })} />
    </>;
    case "source_health": return <>
      <Count label="信息源数量" value={widget.config.limit} min={4} max={12}
        onChange={(limit) => onChange({ ...widget, config: { ...widget.config, limit } })} />
      <Checkbox label="仅显示异常源" checked={widget.config.unhealthy_only}
        onCheckedChange={(value) => onChange({ ...widget, config: { ...widget.config, unhealthy_only: value === true } })} />
    </>;
    case "tag_feed":
    case "source_feed": return <>
      {widget.type === "tag_feed" ? <>
        <FeedReferences by="tag" userId={userId} selected={widget.config.tag_ids} error={referenceError}
          onChange={(tag_ids) => onChange({ ...widget, config: { ...widget.config, tag_ids } })} />
        <Options label="标签匹配方式" value={widget.config.tag_mode}
          options={[{ value: "or", label: "任一标签" }, { value: "and", label: "全部标签" }]}
          onChange={(tag_mode) => onChange({ ...widget, config: { ...widget.config, tag_mode } })} />
      </> : <FeedReferences by="source" userId={userId} selected={widget.config.source_ids} error={referenceError}
        onChange={(source_ids) => onChange({ ...widget, config: { ...widget.config, source_ids } })} />}
      <Options label="最低重要度" value={String(widget.config.min_importance ?? "any")}
        options={[{ value: "any", label: "不限" }, ...[1, 2, 3, 4, 5].map((score) => ({
          value: String(score), label: score + " / 5",
        }))]}
        onChange={(value) => onChange({ ...widget, config: { ...widget.config, min_importance: value === "any" ? null : Number(value) } } as typeof widget)} />
      <Count label="文章条数" value={widget.config.limit} min={3} max={12}
        onChange={(limit) => onChange({ ...widget, config: { ...widget.config, limit } } as typeof widget)} />
    </>;
  }
}
