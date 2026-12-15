import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ActionMenu } from "../src/components/ui/ActionMenu";
import { Button } from "../src/components/ui/Button";
import { WechatImportDialog } from "../src/features/sources/WechatImportDialog";

const url = "https://mp.weixin.qq.com/s/fixture";

async function openDialog(fetcher: typeof fetch) {
  vi.stubGlobal("fetch", fetcher);
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(<QueryClientProvider client={query}><MemoryRouter>
    <WechatImportDialog userId="test-user" trigger={<Button>导入公众号文章</Button>} />
  </MemoryRouter></QueryClientProvider>);
  const opener = screen.getByRole("button", { name: "导入公众号文章" });
  await user.click(opener);
  const dialog = within(screen.getByRole("dialog", { name: "导入公众号文章" }));
  return { user, opener, input: dialog.getByRole("textbox", { name: "公众号文章链接" }), dialog };
}

afterEach(() => vi.unstubAllGlobals());

it("保留有误的链接并把错误与字段关联，关闭后恢复焦点", async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json({
    error: { code: "VALIDATION_ERROR", message: "链接无效。", details: { fields: { url: "请填写分享链接。" } } },
  }, { status: 422 }));
  const { user, input, opener, dialog } = await openDialog(fetcher);
  expect(input).toHaveFocus();
  const submit = dialog.getByRole("button", { name: "导入文章" });
  expect(submit).toBeDisabled();
  await user.paste(url);
  await user.click(submit);
  await dialog.findByText("请填写分享链接。");
  expect(input).toHaveValue(url);
  expect(input).toHaveAccessibleDescription(/请填写分享链接/);
  expect(input).toHaveAttribute("aria-invalid", "true");
  expect(input).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(opener).toHaveFocus();
});

it("重复文章直接提供阅读入口，无需轮询", async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json({
    status: "duplicate", duplicate: true, article_id: "fixture-article",
  }));
  const { user, dialog } = await openDialog(fetcher);
  await user.paste(url);
  await user.click(dialog.getByRole("button", { name: "导入文章" }));
  expect(await dialog.findByRole("link", { name: "前往阅读器查看" })).toHaveAttribute(
    "href", "/reader?article=fixture-article",
  );
  expect(dialog.getByRole("status")).toHaveTextContent("这篇文章已导入。");
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it("支持受控 open/onOpenChange 模式，从 ActionMenu 打开并关闭后回焦到菜单触发按钮", async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json({
    status: "duplicate", duplicate: true, article_id: "controlled-article",
  }));
  vi.stubGlobal("fetch", fetcher);
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();

  function ControlledHarness() {
    const [open, setOpen] = useState(false);
    const triggerRef = useRef<HTMLButtonElement>(null);
    return (
      <QueryClientProvider client={query}>
        <MemoryRouter>
          <ActionMenu
            label="更多操作"
            triggerRef={triggerRef}
            trigger={<Button variant="secondary">更多操作</Button>}
            items={[
              { key: "wechat", label: "导入公众号文章", onSelect: () => setOpen(true) },
            ]}
          />
          <WechatImportDialog
            userId="test-user"
            open={open}
            onOpenChange={setOpen}
            focusOnClose={() => triggerRef.current}
          />
        </MemoryRouter>
      </QueryClientProvider>
    );
  }

  render(<ControlledHarness />);
  const trigger = screen.getByRole("button", { name: "更多操作" });
  expect(screen.queryByRole("dialog")).toBeNull();

  await user.click(trigger);
  await user.click(screen.getByRole("menuitem", { name: "导入公众号文章" }));

  const dialog = within(screen.getByRole("dialog", { name: "导入公众号文章" }));
  const input = dialog.getByRole("textbox", { name: "公众号文章链接" });
  expect(input).toHaveFocus();
  await user.paste(url);

  // Escape 关闭后焦点回焦至菜单触发按钮，且重新打开保留输入内容
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(trigger).toHaveFocus();

  await user.click(trigger);
  await user.click(screen.getByRole("menuitem", { name: "导入公众号文章" }));
  const reopened = within(screen.getByRole("dialog", { name: "导入公众号文章" }));
  expect(reopened.getByRole("textbox", { name: "公众号文章链接" })).toHaveValue(url);

  // 点击取消按钮同样触发受控关闭并回焦
  await user.click(reopened.getByRole("button", { name: "取消" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(trigger).toHaveFocus();

  // 重新打开并完成提交
  await user.click(trigger);
  await user.click(screen.getByRole("menuitem", { name: "导入公众号文章" }));
  const submitDialog = within(screen.getByRole("dialog", { name: "导入公众号文章" }));
  await user.click(submitDialog.getByRole("button", { name: "导入文章" }));
  expect(await submitDialog.findByRole("status")).toHaveTextContent("这篇文章已导入。");
  expect(fetcher).toHaveBeenCalledTimes(1);
});
