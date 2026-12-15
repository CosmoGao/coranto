import { render, screen } from "@testing-library/react";
import type { Root } from "hast";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { ArticleMarkdown, safeArticleLink } from "../src/components/ArticleMarkdown";
import { ReportMarkdown } from "../src/features/reports/ReportMarkdown";
import { citations, markdown } from "./fixtures/markdown";

function expectMarkdownHeadings(preview: boolean) {
  if (preview) {
    expect(screen.getByRole("heading", { name: "一级", level: 4 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "二级", level: 4 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "三级", level: 5 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "四级", level: 6 })).toBeVisible();
  } else {
    expect(screen.getByRole("heading", { name: "一级", level: 2 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "二级", level: 2 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "三级", level: 3 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "四级", level: 4 })).toBeVisible();
  }
}

function expectMarkdownContent(container: HTMLElement, preview: boolean) {
  expectMarkdownHeadings(preview);
  expect(screen.getByRole("region", { name: "正文表格" })).toContainElement(screen.getByRole("table"));
  expect(screen.getByRole("cell", { name: "通过" })).toBeVisible();
  const link = screen.getByRole("link", { name: "查看原文" });
  expect(link).toHaveAttribute("href", "https://example.com/article");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(container).toHaveTextContent("原始标签内的文字");
  expect(container.querySelector("[data-raw]")).toBeNull();
}

describe("Markdown 渲染", () => {
  it.each([false, true])("文章保留真实标题层级与安全防护（preview=%s）", (preview) => {
    const deepMarkdown = `${markdown}\n##### 五级\n\n###### 六级\n`;
    const { container } = render(<ArticleMarkdown value={deepMarkdown} preview={preview} />);
    expectMarkdownContent(container, preview);
    expect(screen.getByRole("heading", { name: "五级", level: preview ? 6 : 5 })).toBeVisible();
    expect(screen.getByRole("heading", { name: "六级", level: 6 })).toBeVisible();
    expect(container.querySelector("h1")).toBeNull();
    expect(container).toHaveTextContent("正文引用 [1]");
  });

  it("过滤危险协议链接并保留图片外链降级", () => {
    expect(safeArticleLink("javascript:alert(1)")).toBe("");
    expect(safeArticleLink("https://user:pass@example.com/a")).toBe("");
    expect(safeArticleLink("/post", "https://example.com/base/")).toBe("https://example.com/post");

    const unsafe = "[危险](javascript:alert(1)) ![插图](https://example.com/a.png)";
    const { container } = render(<ArticleMarkdown value={unsafe} />);
    expect(screen.queryByRole("link", { name: "危险" })).toBeNull();
    const imgLink = screen.getByRole("link", { name: "插图" });
    expect(imgLink).toHaveAttribute("href", "https://example.com/a.png");
    expect(imgLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(container.querySelector("img")).toBeNull();
  });

  it("没有自定义 span 渲染器时，使用原生标签渲染插件生成的 span", () => {
    function addSpan() {
      return (tree: Root) => {
        tree.children.push({
          type: "element", tagName: "span", properties: {},
          children: [{ type: "text", value: "插件生成的行内文字" }],
        });
      };
    }

    render(<ArticleMarkdown value="正文" preview={false} rehypePlugins={[addSpan]} />);
    expect(screen.getByText("插件生成的行内文字").tagName).toBe("SPAN");
  });

  it("报告保留标题层级、表格和可交互的行内引用", () => {
    const { container } = render(<MemoryRouter><ReportMarkdown markdown={markdown} citations={citations} /></MemoryRouter>);
    expectMarkdownContent(container, false);
    expect(screen.getByRole("button", { name: "查看引用 [1]" })).toBeVisible();
  });
});
