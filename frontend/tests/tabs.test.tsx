import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../src/components/ui/Tabs";

describe("公共 Tabs 原语", () => {
  it("默认手动激活模式支持方向键/Home/End 移焦与 Enter/Space 切换", async () => {
    const user = userEvent.setup();
    render(
      <Tabs defaultValue="first">
        <TabsList aria-label="视图切换">
          <TabsTrigger value="first">概览</TabsTrigger>
          <TabsTrigger value="second">模板</TabsTrigger>
          <TabsTrigger value="third">归档</TabsTrigger>
        </TabsList>
        <TabsContent value="first">概览面板</TabsContent>
        <TabsContent value="second">模板面板</TabsContent>
        <TabsContent value="third">归档面板</TabsContent>
      </Tabs>,
    );

    const first = screen.getByRole("tab", { name: "概览" });
    const second = screen.getByRole("tab", { name: "模板" });
    const third = screen.getByRole("tab", { name: "归档" });

    expect(first).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("概览面板")).toBeVisible();

    await user.tab();
    expect(first).toHaveFocus();

    // 手动激活：仅移动焦点，不立即切换内容
    await user.keyboard("{ArrowRight}");
    expect(second).toHaveFocus();
    expect(first).toHaveAttribute("aria-selected", "true");
    expect(second).toHaveAttribute("aria-selected", "false");

    await user.keyboard("{Enter}");
    expect(second).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("模板面板")).toBeVisible();

    await user.keyboard("{End}");
    expect(third).toHaveFocus();
    await user.keyboard(" ");
    expect(third).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("归档面板")).toBeVisible();

    await user.keyboard("{Home}");
    expect(first).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(third).toHaveFocus();
  });

  it("支持受控模式、点击切换、forceMount 保留节点与禁用项跳过", async () => {
    const user = userEvent.setup();
    const onValueChange = vi.fn();

    function Controlled() {
      const [value, setValue] = useState("a");
      return (
        <Tabs
          value={value}
          onValueChange={(next) => {
            onValueChange(next);
            setValue(next);
          }}
        >
          <TabsList aria-label="测试分组">
            <TabsTrigger value="a">选项一</TabsTrigger>
            <TabsTrigger value="b" disabled>已禁用</TabsTrigger>
            <TabsTrigger value="c">选项三</TabsTrigger>
          </TabsList>
          <TabsContent value="a" forceMount>面板一内容</TabsContent>
          <TabsContent value="b">面板二内容</TabsContent>
          <TabsContent value="c">面板三内容</TabsContent>
        </Tabs>
      );
    }

    render(<Controlled />);
    const tabA = screen.getByRole("tab", { name: "选项一" });
    const tabB = screen.getByRole("tab", { name: "已禁用" });
    const tabC = screen.getByRole("tab", { name: "选项三" });
    expect(tabB).toBeDisabled();

    await user.click(tabC);
    expect(onValueChange).toHaveBeenCalledWith("c");
    expect(tabC).toHaveAttribute("aria-selected", "true");
    expect(tabA).toHaveAttribute("aria-selected", "false");
    expect(screen.getByText("面板三内容")).toBeVisible();

    // forceMount 面板保留在 DOM 中并标记 data-state="inactive"
    const mountedPanelA = screen.getByText("面板一内容");
    expect(mountedPanelA).toHaveAttribute("data-state", "inactive");
  });
});
