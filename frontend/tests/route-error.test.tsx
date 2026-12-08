import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { expect, it, vi } from "vitest";
import { RouteErrorBoundary } from "../src/components/layout/RouteErrorBoundary";

it("路由渲染异常时显示中文错误页并聚焦恢复入口", async () => {
  const error = new Error("Untranslated internal error details");
  function BrokenPage(): never {
    throw error;
  }
  const onError = vi.fn();
  const router = createMemoryRouter([{ path: "*", element: <BrokenPage />, errorElement: <RouteErrorBoundary /> }]);
  const user = userEvent.setup();

  render(<RouterProvider router={router} onError={onError} />, { onCaughtError: vi.fn() });

  const main = screen.getByRole("main", { name: "页面加载失败" });
  expect(main).toHaveFocus();
  expect(screen.getByRole("heading", { name: "页面加载失败", level: 1 })).toBeVisible();
  expect(main).not.toHaveTextContent(/Untranslated internal error details|Unexpected Application Error/);
  expect(onError).toHaveBeenCalledWith(error, expect.anything());
  await user.tab();
  expect(screen.getByRole("button", { name: "重新加载" })).toHaveFocus();
  await user.tab();
  const reader = screen.getByRole("link", { name: "返回阅读器" });
  expect(reader).toHaveFocus();
  expect(reader).toHaveAttribute("href", "/reader");
});
