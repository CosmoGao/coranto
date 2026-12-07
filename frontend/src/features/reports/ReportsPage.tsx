import * as Tabs from "@radix-ui/react-tabs";
import { useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import type { ArticleFilters } from "../../api/reader";
import { Button } from "../../components/ui/Button";
import { NotificationChannels } from "./NotificationChannels";
import { ReportSchedules } from "./ReportSchedules";
import { ArticleSelection } from "./ArticleSelection";
import { ReportGenerator } from "./ReportGenerator";
import { ReportHistory } from "./ReportHistory";
import { ReportTemplates } from "./ReportTemplates";
import "./reports.css";

export function ReportsPage({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  const [filters, setFilters] = useState<ArticleFilters>({});
  const current = params.get("tab");
  const tab = current === "templates" || current === "history" || current === "schedules" || current === "channels" ? current : "generate";

  return <div className="report-page">
    <header className="page-header"><h1>选材与报告</h1></header>
    <Tabs.Root value={tab} onValueChange={(value) => setParams(value === "generate" ? {} : { tab: value })}
      activationMode="manual">
      <Tabs.List className="report-tabs" aria-label="报告工作台">
        <Tabs.Trigger value="generate" asChild><Button variant="ghost">筛选与生成</Button></Tabs.Trigger>
        <Tabs.Trigger value="templates" asChild><Button variant="ghost">提示词模板</Button></Tabs.Trigger>
        <Tabs.Trigger value="history" asChild><Button variant="ghost">历史报告归档</Button></Tabs.Trigger>
        <Tabs.Trigger value="schedules" asChild><Button variant="ghost">定时简报</Button></Tabs.Trigger>
        <Tabs.Trigger value="channels" asChild><Button variant="ghost">推送通道</Button></Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content className="report-tab-panel" value="generate" forceMount>
        <div className="report-workbench">
          <ArticleSelection user={user} filters={filters} setFilters={setFilters} />
          <ReportGenerator userId={user.id} filters={filters} focus={tab === "generate" && hash === "#report-generator"} />
        </div>
      </Tabs.Content>
      <Tabs.Content className="report-tab-panel" value="templates">
        <ReportTemplates userId={user.id} />
      </Tabs.Content>
      <Tabs.Content className="report-tab-panel" value="history">
        <ReportHistory userId={user.id} />
      </Tabs.Content>
      <Tabs.Content className="report-tab-panel" value="schedules">
        <ReportSchedules userId={user.id} />
      </Tabs.Content>
      <Tabs.Content className="report-tab-panel" value="channels">
        <NotificationChannels userId={user.id} />
      </Tabs.Content>
    </Tabs.Root>
  </div>;
}
