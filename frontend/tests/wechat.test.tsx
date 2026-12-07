import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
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
