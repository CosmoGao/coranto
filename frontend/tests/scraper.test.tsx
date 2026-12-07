import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { PreviewSamples, SpecPreviewPanel } from "../src/features/scraper/SpecPreviewPanel";
import { parseSourceCredentials } from "../src/api/sources";

describe("声明式抓取试跑", () => {
  it("显示标题、时间和可复制链接，正文片段按纯文本渲染", () => {
    render(<PreviewSamples samples={[{
      title: "新闻样本", published_at: "2026-12-05T12:00:00Z", link: "https://fixture.test/story",
      body_excerpt: "<b>上游文本</b>",
    }, {
      title: "缺失字段", published_at: null, link: "javascript:void(0)", body_excerpt: "",
    }]} />);
    expect(screen.getByRole("heading", { name: "新闻样本" })).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", "https://fixture.test/story");
    expect(screen.getByRole("button", { name: "复制文章链接" })).toBeEnabled();
    expect(screen.getByText("<b>上游文本</b>")).toBeInTheDocument();
    expect(screen.getByText("发布时间 —")).toBeInTheDocument();
  });

  it("区分初始空态、加载中和试跑无匹配", () => {
    const { rerender } = render(<SpecPreviewPanel spec={null} preview={null} />);
    expect(screen.getByText("暂无试跑样本")).toBeVisible();
    rerender(<SpecPreviewPanel spec={null} preview={null} updating />);
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    rerender(<SpecPreviewPanel spec={null} preview={{
      samples: [], diagnostics: { items_matched: 0, items_parsed: 0, duration_ms: 10, warnings: [] },
    }} />);
    expect(screen.getByText("试跑未提取到样本。请检查页面类型和字段定位。")).toBeVisible();
  });

  it("凭据只接受字符串 JSON 对象并提供字段级错误", () => {
    expect(parseSourceCredentials({ headers: "", cookies: "" })).toBeUndefined();
    expect(parseSourceCredentials({ headers: '{"X-Fixture":"value"}', cookies: "" }))
      .toEqual({ headers: { "X-Fixture": "value" } });
    expect(() => parseSourceCredentials({ headers: "", cookies: '{"local":2}' })).toThrow("请检查凭据格式。");
  });
});

it("展示沙箱动作、捕获方式及试跑禁用状态", async () => {
  const user = userEvent.setup();
  render(<SpecPreviewPanel spec={{
    schema_version: 1, entry_url: "https://fixture.test", mode: "playwright_xhr_json",
    render: {
      wait_until: "networkidle", wait_for_selector: "article", extra_wait_ms: 800,
      timeout_ms: 15000, detail_render: true, xhr_url_pattern: "/items$",
      actions: [{ type: "scroll", times: 2, delay_ms: 100 }, { type: "wait_ms", ms: 200 }],
    },
  }} preview={null} retry={() => undefined} retryDisabled />);
  await user.click(screen.getByText("查看 2 项渲染动作"));
  expect(screen.getByText(/捕获 JSON 请求.*网络空闲.*15 秒.*渲染详情页/)).toBeVisible();
  expect(screen.getByText("向下滚动 2 次，每次间隔 100 毫秒")).toBeVisible();
  expect(screen.getByText("最后等待 800 毫秒")).toBeVisible();
  expect(screen.getByRole("button", { name: "重新试跑" })).toBeDisabled();
});
