import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import { driftHealthQuery, submitDriftAction } from "../src/api/drift";
import { DriftRepairDrawer } from "../src/features/sources/DriftRepairDrawer";
import { DriftAlertBadge } from "../src/features/sources/SourceHealthBadge";
import { FIXTURE_HEALTH, NEW_SELECTOR, OLD_SELECTOR, PROPOSAL, SOURCE_ID } from "./fixtures/drift";

function renderDrawer(canRepair: boolean, version: number) {
  const client = new QueryClient();
  client.setQueryDefaults(["drift"], { staleTime: Infinity });
  client.setQueryData(driftHealthQuery("user", SOURCE_ID).queryKey, {
    ...FIXTURE_HEALTH, can_repair: canRepair, active_spec_version: version,
    drift_state: "repair_proposed", drift_alert: PROPOSAL,
  });
  render(<QueryClientProvider client={client}><MemoryRouter>
    <DriftRepairDrawer sourceId={SOURCE_ID} userId="user" close={() => {}} focusOnClose={() => null} />
  </MemoryRouter></QueryClientProvider>);
}

it("告警用图标和文字展示触发信号", () => {
  render(<DriftAlertBadge alert={{ ...PROPOSAL, status: "open", signal_type: "consecutive_empty" }} />);
  const badge = screen.getByText("漂移告警 · 连续空结果");
  expect(badge).toBeVisible();
  expect(badge.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
});

it("共享源成员可以阅读差异和样本，操作提供可见权限说明", () => {
  renderDrawer(false, 1);
  const diff = within(screen.getByRole("table", { name: "修复前后抓取规范的字段差异" }));
  expect(diff.getByText(JSON.stringify(OLD_SELECTOR))).toBeVisible();
  expect(diff.getByText(JSON.stringify(NEW_SELECTOR))).toBeVisible();
  expect(screen.getByText("公共源由管理员执行诊断与修复。")).toBeVisible();
  expect(screen.getByRole("button", { name: "重新诊断" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "确认应用" })).toBeDisabled();
  expect(screen.getByText("HTTP 304 · 未修改")).toBeVisible();
});

it("生效版本变化后提示重新诊断", () => {
  renderDrawer(true, 2);
  expect(screen.getByText("生效规范已变更，请重新诊断后再应用。")).toBeVisible();
  expect(screen.getByRole("button", { name: "确认应用" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "重新诊断" })).toBeEnabled();
});

it("确认应用携带用户查看的告警、提议时间和版本", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json(PROPOSAL));
  vi.stubGlobal("fetch", fetch);
  try {
    await submitDriftAction(SOURCE_ID, { kind: "apply", alert: PROPOSAL });
    const [url, options] = fetch.mock.calls[0];
    expect(url).toBe(`/api/v1/sources/${SOURCE_ID}/drift/apply`);
    expect(JSON.parse(options.body)).toEqual({
      alert_id: PROPOSAL.id, expected_from_version: 1, expected_diagnosed_at: PROPOSAL.diagnosed_at,
    });
  } finally {
    vi.unstubAllGlobals();
  }
});
