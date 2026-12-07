import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { NotificationChannels } from "../src/features/reports/NotificationChannels";

const channel = {
  id: "fixture-channel", name: "测试通道", channel_type: "generic_webhook", config: {},
  target_hint: "hooks.example.org/…", is_enabled: true, credential_configured: true,
  credential_updated_at: null,
};

afterEach(() => vi.unstubAllGlobals());

it("密钥字段只写，留空保留与显式清空使用不同请求", async () => {
  const patch = vi.fn<(data: object) => void>();
  const fetcher = vi.fn<typeof fetch>().mockImplementation(async (_url, options) => {
    if (options?.method === "PATCH") {
      patch(JSON.parse(options.body as string));
      return Response.json(channel);
    }
    return Response.json([channel]);
  });
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
  vi.stubGlobal("fetch", fetcher);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(<QueryClientProvider client={client}><FeedbackProvider>
    <NotificationChannels userId="fixture-user" />
  </FeedbackProvider></QueryClientProvider>);
  const edit = await screen.findByRole("button", { name: "编辑 测试通道" });
  await user.click(edit);
  let dialog = within(screen.getByRole("dialog", { name: "编辑推送通道" }));
  for (const label of ["Webhook URL", "加签密钥", "自定义请求头"]) {
    const field = dialog.getByLabelText(label);
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveAttribute("autocomplete", "new-password");
    expect(field).toHaveValue("");
  }
  await user.click(dialog.getByRole("button", { name: "保存通道" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(expect.objectContaining({
    config: {}, credentials: {}, clear_credentials: false,
  })));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await user.click(edit);
  dialog = within(screen.getByRole("dialog", { name: "编辑推送通道" }));
  await user.click(dialog.getByRole("checkbox", { name: "清空凭据" }));
  expect(dialog.getByLabelText("Webhook URL")).toBeDisabled();
  await user.click(dialog.getByRole("button", { name: "保存通道" }));
  await waitFor(() => expect(patch).toHaveBeenLastCalledWith(expect.objectContaining({
    credentials: {}, clear_credentials: true,
  })));
});
