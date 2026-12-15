import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Inbox } from "lucide-react";
import { describe, expect, it, vi } from "vitest";
import type { ReportStatus } from "../src/api/reports";
import type { Health } from "../src/api/sources";
import { ThemeControl, ThemeProvider } from "../src/components/layout/Theme";
import { Button } from "../src/components/ui/Button";
import { Field, Input } from "../src/components/ui/Fields";
import { Badge, EmptyState, FormError, Skeleton, type SkeletonVariant } from "../src/components/ui/Surfaces";
import { ReportStatusBadge } from "../src/features/reports/ReportControls";
import { SourceHealthBadge } from "../src/features/sources/SourceHealthBadge";

describe("语义控件", () => {
  it("加载与禁用阻止鼠标和键盘重复触发", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    const { rerender } = render(<Button onClick={onClick}>保存</Button>);
    await user.tab();
    expect(screen.getByRole("button", { name: "保存" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onClick).toHaveBeenCalledTimes(1);

    rerender(<Button onClick={onClick} loading loadingLabel="正在保存…">保存</Button>);
    const pending = screen.getByRole("button", { name: "正在保存…" });
    expect(pending).toHaveAttribute("aria-busy", "true");
    expect(pending).toBeDisabled();
    await user.click(pending);
    await user.keyboard("{Enter}");
    expect(onClick).toHaveBeenCalledTimes(1);

    rerender(<Button onClick={onClick} disabled variant="danger">重置</Button>);
    expect(screen.getByRole("button", { name: "重置" })).toBeDisabled();
  });

  it("支持全部按钮语义变体（含 danger-ghost 与 danger-text）和 Badge emphasis 强调态", () => {
    const variants = ["primary", "secondary", "ghost", "text", "danger", "danger-ghost", "danger-text"] as const;
    const tones = ["neutral", "info", "success", "warning", "danger", "emphasis"] as const;
    render(<>
      {variants.map((variant) => (
        <Button key={variant} variant={variant}>{`按钮-${variant}`}</Button>
      ))}
      {tones.map((tone) => (
        <Badge key={tone} tone={tone}>{`徽标-${tone}`}</Badge>
      ))}
    </>);

    for (const variant of variants) {
      expect(screen.getByRole("button", { name: `按钮-${variant}` })).toHaveAttribute("data-variant", variant);
    }
    for (const tone of tones) {
      expect(screen.getByText(`徽标-${tone}`)).toHaveAttribute("data-tone", tone);
    }
  });

  it("输入框将名称、帮助和错误关联到原生控件", () => {
    render(
      <Field label="邮箱" required help="用于登录。" error="邮箱格式不正确。">
        {(props) => <Input {...props} type="email" required />}
      </Field>,
    );
    const input = screen.getByRole("textbox", { name: "邮箱" });
    expect(input).toBeRequired();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("用于登录。 邮箱格式不正确。");
  });

  it("提交失败将焦点移到错误摘要", () => {
    const { rerender } = render(<FormError />);
    expect(screen.queryByRole("alert")).toBeNull();
    rerender(<FormError message="请检查输入。" />);
    expect(screen.getByRole("alert")).toHaveFocus();
  });

  it.each<SkeletonVariant>(["list", "article", "cards", "table"])(
    "Skeleton 形态变体 %s 保留状态语义、aria-busy 与装饰性 aria-hidden",
    (variant) => {
      const { container } = render(<Skeleton label={`正在加载-${variant}`} rows={3} variant={variant} />);
      const status = screen.getByRole("status");
      expect(status).toHaveAttribute("aria-busy", "true");
      expect(status).toHaveAttribute("data-variant", variant);
      expect(status).toHaveTextContent(`正在加载-${variant}`);

      const blocks = container.querySelectorAll("[data-skeleton-block]");
      expect(blocks.length).toBeGreaterThan(0);
      for (const block of blocks) {
        expect(block.closest('[aria-hidden="true"]')).not.toBeNull();
      }
      if (variant === "list") expect(container.querySelectorAll(".skeleton-row")).toHaveLength(3);
      if (variant === "article") {
        expect(container.querySelector(".skeleton-article")).not.toBeNull();
        expect(container.querySelector(".skeleton-summary")).not.toBeNull();
      }
      if (variant === "cards") expect(container.querySelectorAll(".skeleton-card")).toHaveLength(3);
      if (variant === "table") {
        expect(container.querySelector(".skeleton-table-head")).not.toBeNull();
        expect(container.querySelectorAll(".skeleton-table-row")).toHaveLength(3);
      }
    },
  );

  it("Skeleton 默认变体为 list 且 EmptyState 支持 h4 标题层级", () => {
    render(<>
      <Skeleton />
      <EmptyState icon={Inbox} heading="h4" title="暂无记录" description="稍后重试。" />
    </>);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("data-variant", "list");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(status).toHaveTextContent("正在加载…");
    const heading = screen.getByRole("heading", { level: 4, name: "暂无记录" });
    expect(heading.tagName).toBe("H4");
  });

  it("ThemeControl compact 模式支持 popoverSide 向下弹出", () => {
    const queryClient = new QueryClient();
    const matchMediaMock = vi.fn().mockReturnValue({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
    vi.stubGlobal("matchMedia", matchMediaMock);
    try {
      render(
        <QueryClientProvider client={queryClient}>
          <ThemeProvider>
            <ThemeControl compact popoverSide="bottom" />
          </ThemeProvider>
        </QueryClientProvider>,
      );
      expect(screen.getByRole("combobox", { name: "界面主题" })).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

it.each(["future_status", "__proto__", null])("报告与信息源收到未知状态 %s 时显示中性图标", (status) => {
  render(<>
    <ReportStatusBadge status={status as ReportStatus} />
    <SourceHealthBadge status={status as Health} />
  </>);
  const badges = screen.getAllByText("状态未知");
  expect(badges).toHaveLength(2);
  for (const badge of badges) {
    expect(badge).toHaveAttribute("data-tone", "neutral");
    expect(badge.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  }
});
