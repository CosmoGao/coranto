import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { User } from "../src/api/accounts";
import type { Template } from "../src/api/reports";
import { FeedbackProvider } from "../src/components/ui/Feedback";
import { ReportTemplates } from "../src/features/reports/ReportTemplates";
import { PackEditor } from "../src/features/sources/SourcePackDialogs";

const account = { id: "current-user", role: "member" } as User;
const shared: Template = {
  id: "shared-id", is_system: false, slug: null, visibility: "shared",
  name: "行业摘要", description: "", system_prompt: "整理", user_prompt_template: "输出要点。",
  output_structure_hint: null, default_language: "zh-CN", model_tier: "reasoning",
  owner_user_id: "other-user", owner_display_name: "编辑组", can_edit: false, forked_from_id: null,
};
const copy: Template = {
  ...shared, id: "local-copy", name: "行业摘要 副本", visibility: "private", owner_user_id: account.id,
  owner_display_name: "本机用户", can_edit: true, forked_from_id: shared.id,
};

afterEach(() => {
  onlineManager.setOnline(true);
  vi.unstubAllGlobals();
});
beforeEach(() => vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} }));

it("发布只列出合规的公开源，服务端拒绝或断网时保留输入", async () => {
  const posts = vi.fn();
  const saved = vi.fn();
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, options) => {
    if (options?.method === "POST") {
      posts(JSON.parse(String(options.body)));
      if (!onlineManager.isOnline()) return Promise.reject(new TypeError("Network offline"));
      if (posts.mock.calls.length > 1) return Promise.resolve(Response.json({ id: "saved-pack" }, { status: 201 }));
      return Promise.resolve(Response.json({
        error: {
          code: "PRIVATE_SOURCE_FORBIDDEN", message: "所选信息源已不可用。",
          details: { fields: { source_ids: "请重新选择公开信息源。" } },
        },
      }, { status: 422 }));
    }
    expect(String(input)).toContain("pack_eligible=true");
    return Promise.resolve(Response.json({
      items: [
        { id: "public", title: "公开源", visibility: "shared", credential_configured: false, config_json: {} },
        { id: "private", title: "私有源", visibility: "private", credential_configured: false, config_json: {} },
        { id: "credentialed", title: "凭据源", visibility: "shared", credential_configured: true, config_json: {} },
        { id: "single", title: "公众号单篇", visibility: "shared", credential_configured: false, config_json: { mode: "single_import" } },
      ], total: 4, page: 1, page_size: 20, has_next: false,
    }));
  }));
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider>
    <PackEditor user={account} close={vi.fn()} focusOnClose={() => null} saved={saved} />
  </FeedbackProvider></QueryClientProvider>);
  const editor = within(screen.getByRole("dialog", { name: "发布源包" }));
  const openSource = await editor.findByRole("checkbox", { name: "公开源" });
  expect(editor.getAllByRole("checkbox")).toEqual([openSource]);
  const submit = editor.getByRole("button", { name: "发布源包" });
  expect(submit).toBeDisabled();
  await user.type(editor.getByLabelText(/^源包名称/), "公开来源");
  await user.click(openSource);
  await user.type(editor.getByLabelText("推荐说明"), "月度观测");
  await user.click(submit);
  const error = await editor.findByRole("alert");
  await waitFor(() => expect(error).toHaveFocus());
  expect(error).toHaveTextContent("所选信息源已不可用。");
  expect(editor.getByRole("group", { name: "源包内容" })).toHaveAttribute("aria-invalid", "true");
  expect(openSource).toBeChecked();
  expect(editor.getByLabelText("推荐说明")).toHaveValue("月度观测");
  onlineManager.setOnline(false);
  await user.click(submit);
  await waitFor(() => expect(editor.getByRole("alert")).toHaveTextContent("无法连接到邸报"));
  expect(editor.getByLabelText("推荐说明")).toHaveValue("月度观测");
  onlineManager.setOnline(true);
  expect(posts).toHaveBeenCalledTimes(2);
  await user.click(submit);
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  expect(posts).toHaveBeenLastCalledWith({
    name: "公开来源", description: "", category: "", source_ids: ["public"], notes: { public: "月度观测" },
  });
});

it("非作者共享模板可用派生端点，私有副本可以继续编辑", async () => {
  let rows = [shared];
  const fork = vi.fn();
  vi.stubGlobal("fetch", vi.fn<typeof fetch>((input, options) => {
    if (options?.method === "POST") {
      fork(String(input));
      rows = [...rows, copy];
      return Promise.resolve(Response.json(copy, { status: 201 }));
    }
    return Promise.resolve(Response.json(rows));
  }));
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient()}><FeedbackProvider>
    <ReportTemplates userId={account.id} />
  </FeedbackProvider></QueryClientProvider>);
  const team = within(await screen.findByRole("region", { name: "团队共享模板" }));
  expect(team.getByText("作者 编辑组")).toBeVisible();
  expect(team.queryByRole("button", { name: "编辑模板" })).toBeNull();
  expect(team.queryByRole("button", { name: "删除模板" })).toBeNull();
  const opener = team.getByRole("button", { name: "复制为个人模板" });
  await user.click(opener);
  const editor = within(await screen.findByRole("dialog", { name: "复制为个人模板" }));
  expect(editor.getByLabelText(/^模板名称/)).toHaveValue(copy.name);
  expect(fork).toHaveBeenCalledWith("/api/v1/report-templates/shared-id/fork");
  await user.keyboard("{Escape}");
  await waitFor(() => expect(opener).toHaveFocus());
  const personal = within(screen.getByRole("region", { name: "个人模板" }));
  expect(personal.getByRole("heading", { name: copy.name })).toBeVisible();
  expect(personal.getByRole("button", { name: "编辑模板" })).toBeVisible();
});
