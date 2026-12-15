import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Pencil, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ActionMenu, ActionMenuItem, ActionMenuSeparator } from "../src/components/ui/ActionMenu";
import { Button } from "../src/components/ui/Button";
import { Dialog } from "../src/components/ui/Overlay";

describe("ActionMenu 操作菜单原语", () => {
  it("支持方向键/Home/End 循环导航、跳过禁用项，以及 Enter/Space 激活与关闭回焦", async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn();
    const onDelete = vi.fn();
    const onDisabled = vi.fn();

    render(
      <MemoryRouter>
        <ActionMenu
          label="信息源操作"
          trigger={<Button variant="secondary">更多操作</Button>}
        >
          <ActionMenuItem disabled onSelect={onDisabled}>已禁用前置项</ActionMenuItem>
          <ActionMenuItem icon={<Pencil aria-hidden="true" />} onSelect={onRefresh}>
            立即抓取
          </ActionMenuItem>
          <ActionMenuItem disabled onSelect={onDisabled}>暂不可用</ActionMenuItem>
          <ActionMenuSeparator />
          <ActionMenuItem icon={<Trash2 aria-hidden="true" />} tone="danger" onSelect={onDelete}>
            取消订阅
          </ActionMenuItem>
        </ActionMenu>
      </MemoryRouter>,
    );

    const trigger = screen.getByRole("button", { name: "更多操作" });
    expect(trigger).toHaveAttribute("aria-haspopup", "menu");
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    await user.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const menu = screen.getByRole("menu", { name: "信息源操作" });
    expect(menu).toBeInTheDocument();
    expect(screen.getByRole("separator")).toBeInTheDocument();

    const refreshItem = screen.getByRole("menuitem", { name: "立即抓取" });
    const deleteItem = screen.getByRole("menuitem", { name: "取消订阅" });
    const disabledItem = screen.getByRole("menuitem", { name: "暂不可用" });
    expect(disabledItem).toBeDisabled();
    expect(deleteItem).toHaveAttribute("data-tone", "danger");

    // 打开时自动跳过开头禁用项，聚焦首个可用项
    expect(refreshItem).toHaveFocus();

    // ArrowDown 跳过禁用项直达危险项，再次 ArrowDown 循环回首项
    await user.keyboard("{ArrowDown}");
    expect(deleteItem).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(refreshItem).toHaveFocus();

    // ArrowUp 反向循环至末项
    await user.keyboard("{ArrowUp}");
    expect(deleteItem).toHaveFocus();

    // Home / End 跳至首/尾可用项
    await user.keyboard("{Home}");
    expect(refreshItem).toHaveFocus();
    await user.keyboard("{End}");
    expect(deleteItem).toHaveFocus();

    // Enter 激活当前项、关闭菜单并将焦点回焦至触发按钮
    await user.keyboard("{Enter}");
    expect(onDelete).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();

    // 在触发按钮上按 ArrowUp 打开并聚焦最后可用项，再切到首项用 Space 激活
    await user.keyboard("{ArrowUp}");
    expect(screen.getByRole("menuitem", { name: "取消订阅" })).toHaveFocus();
    await user.keyboard("{Home}");
    expect(screen.getByRole("menuitem", { name: "立即抓取" })).toHaveFocus();
    await user.keyboard(" ");
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(onDisabled).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("支持触发器 ArrowDown 打开、Escape 与外部点击关闭回焦", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <div>
          <p>空白外部区域</p>
          <ActionMenu
            label="快捷操作"
            trigger={<Button variant="secondary">操作</Button>}
            items={[
              { key: "a", label: "选项一", onSelect: () => {} },
              { key: "sep", type: "separator" },
              { key: "b", label: "选项二", tone: "danger", onSelect: () => {} },
            ]}
          />
        </div>
      </MemoryRouter>,
    );

    const trigger = screen.getByRole("button", { name: "操作" });
    trigger.focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "选项一" })).toHaveFocus();
    expect(screen.getByRole("menuitem", { name: "选项二" })).toHaveAttribute("data-tone", "danger");

    // Escape 关闭并回焦触发按钮
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();

    // 点击外部非交互区域关闭并回焦触发按钮
    await user.click(trigger);
    expect(screen.getByRole("menu", { name: "快捷操作" })).toBeInTheDocument();
    await user.click(screen.getByText("空白外部区域"));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("支持 React Router 链接项点击、Enter 与 Space 导航，以及禁用链接项不可导航", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/sources"]}>
        <Routes>
          <Route
            path="/sources"
            element={
              <ActionMenu
                label="页面导航"
                trigger={<Button variant="secondary">跳转菜单</Button>}
              >
                <ActionMenuItem to="/sources/1/edit">编辑信息源</ActionMenuItem>
                <ActionMenuItem to="/sources/2/edit" disabled>不可编辑</ActionMenuItem>
                <ActionMenuItem to="/sources/studio">抓取器工作室</ActionMenuItem>
              </ActionMenu>
            }
          />
          <Route path="/sources/1/edit" element={<h1>编辑页</h1>} />
          <Route path="/sources/studio" element={<h1>工作室页</h1>} />
        </Routes>
      </MemoryRouter>,
    );

    const trigger = screen.getByRole("button", { name: "跳转菜单" });
    await user.click(trigger);

    const editLink = screen.getByRole("menuitem", { name: "编辑信息源" });
    expect(editLink.tagName).toBe("A");
    expect(editLink).toHaveFocus();

    const disabledLink = screen.getByRole("menuitem", { name: "不可编辑" });
    expect(disabledLink).toBeDisabled();

    // ArrowDown 跳过禁用链接，Space 激活链接跳转
    await user.keyboard("{ArrowDown}");
    const studioLink = screen.getByRole("menuitem", { name: "抓取器工作室" });
    expect(studioLink).toHaveFocus();
    await user.keyboard(" ");

    expect(screen.getByRole("heading", { name: "工作室页" })).toBeInTheDocument();
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("菜单项触发 Dialog 时通过 triggerRef 在弹窗关闭后稳定回焦至菜单触发按钮", async () => {
    const user = userEvent.setup();

    function MenuWithDialog() {
      const [dialogOpen, setDialogOpen] = useState(false);
      const triggerRef = useRef<HTMLButtonElement>(null);
      return (
        <MemoryRouter>
          <ActionMenu
            label="行操作"
            triggerRef={triggerRef}
            trigger={<Button variant="ghost">更多操作</Button>}
          >
            <ActionMenuItem onSelect={() => setDialogOpen(true)}>打开设置</ActionMenuItem>
          </ActionMenu>
          <Dialog
            open={dialogOpen}
            onOpenChange={setDialogOpen}
            title="订阅设置"
            description="修改当前订阅选项。"
            focusOnClose={() => triggerRef.current}
          >
            <div className="overlay-body">
              <Button variant="secondary" onClick={() => setDialogOpen(false)}>完成</Button>
            </div>
          </Dialog>
        </MemoryRouter>
      );
    }

    render(<MenuWithDialog />);

    const trigger = screen.getByRole("button", { name: "更多操作" });
    await user.click(trigger);
    await user.click(screen.getByRole("menuitem", { name: "打开设置" }));

    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("dialog", { name: "订阅设置" })).toBeInTheDocument();

    // 关闭弹窗后稳定回焦到菜单触发按钮
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(trigger).toHaveFocus();
  });
});
