import { render, screen } from "@testing-library/react";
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
