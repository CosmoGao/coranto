import { useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import type { User } from "../../api/accounts";
import type { ArticleFilters } from "../../api/reader";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/Tabs";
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
    <Tabs value={tab} onValueChange={(value) => setParams(value === "generate" ? {} : { tab: value })}
      activationMode="manual">
      <TabsList aria-label="报告工作台">
        <TabsTrigger value="generate">筛选与生成</TabsTrigger>
        <TabsTrigger value="templates">提示词模板</TabsTrigger>
        <TabsTrigger value="history">历史报告归档</TabsTrigger>
        <TabsTrigger value="schedules">定时简报</TabsTrigger>
        <TabsTrigger value="channels">推送通道</TabsTrigger>
      </TabsList>
      <TabsContent value="generate" forceMount>
        <div className="report-workbench">
          <ArticleSelection user={user} filters={filters} setFilters={setFilters} />
          <ReportGenerator userId={user.id} filters={filters} focus={tab === "generate" && hash === "#report-generator"} />
        </div>
      </TabsContent>
      <TabsContent value="templates">
        <ReportTemplates userId={user.id} />
      </TabsContent>
      <TabsContent value="history">
        <ReportHistory userId={user.id} />
      </TabsContent>
      <TabsContent value="schedules">
        <ReportSchedules userId={user.id} />
      </TabsContent>
      <TabsContent value="channels">
        <NotificationChannels userId={user.id} />
      </TabsContent>
    </Tabs>
  </div>;
}
