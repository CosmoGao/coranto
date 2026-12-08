import { render, screen } from "@testing-library/react";
import type { Root } from "hast";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { ArticleMarkdown } from "../src/components/ArticleMarkdown";
import { ReportMarkdown } from "../src/features/reports/ReportMarkdown";
import { citations, markdown } from "./fixtures/markdown";

function expectMarkdownContent(container: HTMLElement, headingLevel: number) {
  for (const name of ["一级", "二级", "三级"]) {
    expect(screen.getByRole("heading", { name, level: headingLevel })).toBeVisible();
  }
  expect(screen.getByRole("heading", { name: "四级", level: 4 })).toBeVisible();
  expect(screen.getByRole("region", { name: "正文表格" })).toContainElement(screen.getByRole("table"));
  expect(screen.getByRole("cell", { name: "通过" })).toBeVisible();
  expect(screen.getByRole("link", { name: "查看原文" })).toHaveAttribute("href", "https://example.com/article");
  expect(container).toHaveTextContent("原始标签内的文字");
  expect(container.querySelector("[data-raw]")).toBeNull();
}

describe("Markdown 渲染", () => {
  it.each([false, true])("文章保留标题层级与正文内容（preview=%s）", (preview) => {
    const { container } = render(<ArticleMarkdown value={markdown} preview={preview} />);
    expectMarkdownContent(container, preview ? 4 : 3);
    expect(container).toHaveTextContent("正文引用 [1]");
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

  it("报告保留标题、表格和可交互的行内引用", () => {
    const { container } = render(<MemoryRouter><ReportMarkdown markdown={markdown} citations={citations} /></MemoryRouter>);
    expectMarkdownContent(container, 3);
    expect(screen.getByRole("button", { name: "查看引用 [1]" })).toBeVisible();
  });
});
