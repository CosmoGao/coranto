import type { WallLayoutConfig, WallLayoutView, WallSpan, WallWidget, WallWidgetType, WallWidgetView } from "../../api/wall";

export type WallBand =
  | { kind: "full"; widget: WallWidgetView }
  | { kind: "split"; main: WallWidgetView[]; aside: WallWidgetView[] }
  | { kind: "wide-only"; widgets: WallWidgetView[] }
  | { kind: "narrow-only"; widgets: WallWidgetView[] };

export const WALL_WIDGET_LABELS = {
  overview: "情报概览",
  columns: "卡片墙",
  clusters: "热点事件",
  stream: "实时新情报",
  trends: "热门标签趋势",
  source_health: "信息源健康",
  tag_feed: "标签聚焦",
  source_feed: "信息源聚焦",
} satisfies Record<WallWidgetType, string>;

export const WALL_SPAN_LABELS = { full: "整行", wide: "宽栏", narrow: "侧栏" } satisfies Record<WallSpan, string>;
export const CLUSTER_WINDOWS = [
  { value: "24h", label: "近 24 小时" },
  { value: "72h", label: "近 72 小时" },
  { value: "7d", label: "近 7 天" },
];

export function wallWidgetTitle({ title, type }: Pick<WallWidget, "title" | "type">) {
  return title?.trim() || WALL_WIDGET_LABELS[type];
}

export function layoutDraft({ widgets, presentation, schema_version }: WallLayoutView): WallLayoutConfig {
  return {
    schema_version, presentation,
    widgets: widgets.map((widget) => {
      const draft = { ...widget };
      delete draft.stale_refs_pruned;
      return draft;
    }),
  };
}

export function createWallWidget(type: WallWidgetType, widgets: WallWidget[]): WallWidget {
  const ids = new Set(widgets.map(({ id }) => id));
  let suffix = 1;
  while (ids.has(`w-${type}-${suffix}`)) suffix += 1;
  const base = { id: `w-${type}-${suffix}`, title: null, visible: true };
  switch (type) {
    case "overview": return { ...base, type, span: "full", config: {} };
    case "columns": return { ...base, type, span: "wide", config: { group_by: "tag", limit_per_col: 6 } };
    case "clusters": return { ...base, type, span: "wide", config: { window: "72h", limit: 6, multi_source_only: true } };
    case "stream": return { ...base, type, span: "narrow", config: { limit: 6 } };
    case "trends": return { ...base, type, span: "narrow", config: { window: "24h", view: "chart" } };
    case "source_health": return { ...base, type, span: "narrow", config: { limit: 6, unhealthy_only: false } };
    case "tag_feed": return { ...base, type, span: "narrow", config: { tag_ids: [], tag_mode: "or", min_importance: null, limit: 6 } };
    case "source_feed": return { ...base, type, span: "narrow", config: { source_ids: [], min_importance: null, limit: 6 } };
  }
}

export function moveWallWidget(widgets: WallWidget[], from: number, to: number) {
  if (from === to || !widgets[from] || !widgets[to]) return widgets;
  const ordered = [...widgets];
  const [moved] = ordered.splice(from, 1);
  ordered.splice(to, 0, moved);
  return ordered;
}

export function groupWallBands(widgets: readonly WallWidgetView[]): WallBand[] {
  const bands: WallBand[] = [];
  let main: WallWidgetView[] = [];
  let aside: WallWidgetView[] = [];

  function flush() {
    if (main.length && aside.length) {
      bands.push({ kind: "split", main, aside });
    } else if (main.length) {
      bands.push({ kind: "wide-only", widgets: main });
    } else if (aside.length) {
      bands.push({ kind: "narrow-only", widgets: aside });
    }
    main = [];
    aside = [];
  }

  for (const widget of widgets) {
    if (!widget.visible) continue;
    if (widget.span === "full") {
      flush();
      bands.push({ kind: "full", widget });
    } else if (widget.span === "wide") {
      main.push(widget);
    } else {
      aside.push(widget);
    }
  }
  flush();
  return bands;
}

export function layoutErrors({ widgets }: WallLayoutConfig) {
  const errors: Record<string, string> = {};
  if (!widgets.some(({ visible }) => visible)) errors.widgets = "请至少保留一个显示中的组件。";
  widgets.forEach((widget, index) => {
    if (widget.type === "tag_feed" && !widget.config.tag_ids.length) {
      errors[`widgets.${index}.config.tag_ids`] = "请至少选择一个标签。";
    }
    if (widget.type === "source_feed" && !widget.config.source_ids.length) {
      errors[`widgets.${index}.config.source_ids`] = "请至少选择一个信息源。";
    }
  });
  return errors;
}
