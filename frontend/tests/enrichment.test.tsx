import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { LLMProviders } from "../src/features/admin/LLMProviders";
import { AutoEnrichField } from "../src/features/sources/AutoEnrichField";
import { FIXTURE_SOURCE } from "./fixtures/drift";

afterEach(() => vi.unstubAllGlobals());

it("摘要策略保存失败保留实际值，再次保存才切换并提示", async () => {
  const patch = vi.fn()
    .mockResolvedValueOnce(Response.json({ error: { code: "FAILED", message: "保存失败" } }, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ auto_enrich_enabled: false }));
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((path, options) =>
    options?.method === "PATCH" ? patch(JSON.parse(String(options.body))) :
      Promise.resolve(Response.json(String(path).endsWith("system-settings") ? { auto_enrich_enabled: true } : []))));
  const client = new QueryClient();
  const user = userEvent.setup();
  render(<QueryClientProvider client={client}><FeedbackProvider><LLMProviders userId="admin" /></FeedbackProvider></QueryClientProvider>);
  const toggle = await screen.findByRole("checkbox", { name: "新入库文章自动生成 AI 摘要" });
  await user.click(toggle);
  await screen.findByText("保存失败");
  expect(toggle).toBeChecked();
  await user.click(toggle);
  await waitFor(() => expect(toggle).not.toBeChecked());
  expect(patch).toHaveBeenLastCalledWith({ auto_enrich_enabled: false });
  expect(await screen.findByText("AI 摘要策略已保存")).toBeVisible();
});

it("共享源普通成员可读生效策略", () => {
  render(<AutoEnrichField source={{ ...FIXTURE_SOURCE, effective_auto_enrich: false }} value="inherit" editable={false} change={vi.fn()} />);
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.getByText(/当前生效：已关闭（跟随全局设置）/)).toBeVisible();
});
