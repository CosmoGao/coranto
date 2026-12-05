import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Button } from "../src/components/ui/Button";
import { Field, Input } from "../src/components/ui/Fields";
import { FormError } from "../src/components/ui/Surfaces";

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
});
