import { expect, it, vi } from "vitest";
import type { User } from "../src/api/accounts";
import { wallFeedQuery, wallLayoutKey, type WallLayoutView, type WallWidget } from "../src/api/wall";
import { createWallWidget, layoutDraft, layoutErrors, moveWallWidget } from "../src/features/wall/wallLayout";

it("排序保留组件配置，同类组件可独立拥有筛选条件", () => {
  const first = createWallWidget("tag_feed", []);
  const second = createWallWidget("tag_feed", [first]);
  const overview = createWallWidget("overview", [first, second]);
  const widgets = [first, second, overview];
  expect(first.id).not.toBe(second.id);
  expect(moveWallWidget(widgets, 0, 2)).toEqual([second, overview, first]);
  expect(moveWallWidget(widgets, 1, 0)).toEqual([second, first, overview]);
  expect(moveWallWidget(widgets, 0, -1)).toBe(widgets);
  expect(moveWallWidget(widgets, 2, 3)).toBe(widgets);
  expect(widgets).toEqual([first, second, overview]);
});

it("清除响应专用标记并校验空引用和可见组件", () => {
  const view: WallLayoutView = {
    schema_version: 1,
    presentation: { refresh_interval_seconds: 15, show_clock: false, density: "compact" },
    is_default: false,
    widgets: [{ ...createWallWidget("source_feed", []), visible: false, stale_refs_pruned: true }],
  };
  const draft = layoutDraft(view);
  expect(draft).not.toHaveProperty("is_default");
  expect(draft.widgets[0]).not.toHaveProperty("stale_refs_pruned");
  expect(layoutErrors(draft)).toEqual({
    widgets: "请至少保留一个显示中的组件。", "widgets.0.config.source_ids": "请至少选择一个信息源。",
  });
});

it("聚焦流传递多值筛选、重要度与轮询间隔，引用全失效时暂停读取", async () => {
  const user = { id: "fixture", preferred_lang: "zh-CN" } as User;
  const widget: WallWidget<"tag_feed"> = {
    id: "tags", title: null, span: "wide", visible: true, type: "tag_feed",
    config: { tag_ids: ["a", "b"], tag_mode: "and", min_importance: 4, limit: 12 },
  };
  const fetch = vi.fn<(url: string, options: RequestInit) => Promise<Response>>(
    async () => Response.json({ items: [] }),
  );
  vi.stubGlobal("fetch", fetch);
  try {
    const query = wallFeedQuery(user, widget, 120);
    expect(query.enabled).toBe(true);
    expect(query.refetchInterval).toBe(120_000);
    expect(query.refetchIntervalInBackground).toBe(false);
    await query.queryFn({ signal: new AbortController().signal });
    const params = new URL(fetch.mock.calls[0][0], "https://fixture.test").searchParams;
    expect(params.getAll("tag_ids")).toEqual(["a", "b"]);
    expect(params.get("tag_mode")).toBe("and");
    expect(params.get("limit")).toBe("12");
    expect(params.get("min_importance")).toBe("4");
    expect(wallFeedQuery(user, { ...widget, config: { ...widget.config, tag_ids: [] } }).enabled).toBe(false);
    expect(wallFeedQuery({ ...user, id: "other" }, widget).queryKey).not.toEqual(query.queryKey);
    expect(wallLayoutKey("fixture")).not.toEqual(wallLayoutKey("other"));
  } finally {
    vi.unstubAllGlobals();
  }
});
