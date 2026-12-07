import { useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { lazy, Suspense } from "react";
import { matchPath, Navigate, Route, Routes, useLocation } from "react-router";
import { sessionQuery, setupQuery } from "./api/accounts";
import { errorMessage } from "./api/client";
import { AppShell, PublicShell } from "./components/layout/AppShell";
import { useUserTheme } from "./components/layout/Theme";
import { Button } from "./components/ui/Button";
import { Card, EmptyState, Skeleton } from "./components/ui/Surfaces";
import { AuthPage } from "./features/auth/AuthPage";
import { PermissionPage } from "./features/WorkspacePages";

const AdminPage = lazy(async () => ({ default: (await import("./features/admin/AdminPage")).AdminPage }));
const SourcesPage = lazy(async () => ({ default: (await import("./features/sources/SourcesPage")).SourcesPage }));
const SourceEditor = lazy(async () => ({ default: (await import("./features/sources/SourceEditor")).SourceEditor }));
const ScraperStudioPage = lazy(async () => ({ default: (await import("./features/scraper/ScraperStudioPage")).ScraperStudioPage }));

const ReaderPage = lazy(async () => ({ default: (await import("./features/reader/ReaderPage")).ReaderPage }));
const TagsPage = lazy(async () => ({ default: (await import("./features/tags/TagsPage")).TagsPage }));
const WallPage = lazy(async () => ({ default: (await import("./features/wall/WallPage")).WallPage }));
const ReportsPage = lazy(async () => ({ default: (await import("./features/reports/ReportsPage")).ReportsPage }));
const ReportDetail = lazy(async () => ({ default: (await import("./features/reports/ReportDetail")).ReportDetail }));
const SettingsPage = lazy(async () => ({ default: (await import("./features/settings/SettingsPage")).SettingsPage }));

export function AppRoutes() {
  const location = useLocation();
  const session = useQuery(sessionQuery);
  const setup = useQuery({ ...setupQuery, enabled: session.data === null });
  const user = session.data;
  useUserTheme(user);
  const from = location.state?.from;
  const next = typeof from === "string" && /^\/(reader|wall|reports(?:\/[\da-f-]{36})?|tags|settings|admin|sources(?:\/new|\/studio|\/[\da-f-]{36}\/edit)?)(?:\?[^#\s]*)?(?:#[^\s]*)?$/i.test(from)
    ? from
    : "/reader";

  if (user) {
    const fixedForm = ["/reader", "/sources/new", "/sources/studio", "/sources/:id/edit"]
      .some((path) => matchPath(path, location.pathname));
    return (
      <Routes>
        <Route path="/" element={<Navigate to="/reader" replace />} />
        <Route path="/setup" element={<Navigate to={user.role === "admin" ? "/admin" : "/reader"} replace />} />
        <Route path="/login" element={<Navigate to={next} replace />} />
        <Route path="*" element={
          <AppShell user={user} fixedForm={fixedForm}>
            <Routes>
              <Route path="/reader" element={<Suspense fallback={<Skeleton label="正在加载阅读器…" />}><ReaderPage user={user} /></Suspense>} />
              <Route path="/wall" element={<Suspense fallback={<Skeleton label="正在加载情报大屏…" />}><WallPage key={user.id} user={user} /></Suspense>} />
              <Route path="/reports" element={<Suspense fallback={<Skeleton label="正在加载报告工作台…" />}><ReportsPage user={user} /></Suspense>} />
              <Route path="/reports/:id" element={<Suspense fallback={<Skeleton label="正在加载报告详情…" />}><ReportDetail user={user} /></Suspense>} />
              <Route path="/sources" element={<Suspense fallback={<Skeleton label="正在加载信息源…" />}>
                <SourcesPage user={user} />
              </Suspense>} />
              <Route path="/sources/new" element={<Suspense fallback={<Skeleton label="正在加载信息源表单…" />}>
                <SourceEditor user={user} />
              </Suspense>} />
              <Route path="/sources/studio" element={<Suspense fallback={<Skeleton label="正在加载抓取器工作室…" />}>
                <ScraperStudioPage key={user.id} user={user} />
              </Suspense>} />
              <Route path="/sources/:id/edit" element={<Suspense fallback={<Skeleton label="正在加载信息源表单…" />}>
                <SourceEditor user={user} />
              </Suspense>} />
              <Route path="/tags" element={<Suspense fallback={<Skeleton label="正在加载标签管理…" />}><TagsPage user={user} /></Suspense>} />
              <Route path="/settings" element={<Suspense fallback={<Skeleton label="正在加载个人设置…" />}><SettingsPage key={user.id} user={user} /></Suspense>} />
              <Route path="/admin" element={user.role === "admin"
                ? <Suspense fallback={<Card><Skeleton label="正在加载管理页面…" /></Card>}><AdminPage user={user} /></Suspense>
                : <PermissionPage />} />
              <Route path="*" element={<Navigate to="/reader" replace />} />
            </Routes>
          </AppShell>
        } />
      </Routes>
    );
  }

  const error = session.error ?? setup.error;
  if (setup.data === undefined) {
    return (
      <PublicShell>
        <Card className="public-state">
          {error ? <EmptyState icon={CircleAlert} heading="h1" title="无法连接到邸报" description={errorMessage(error)}
            action={<Button variant="secondary" onClick={() => void (session.error ? session.refetch() : setup.refetch())}>重试</Button>} />
            : <Skeleton label="正在连接邸报…" rows={2} />}
        </Card>
      </PublicShell>
    );
  }

  if (!setup.data.initialized) {
    return location.pathname === "/setup" ? <AuthPage key="setup" setup /> : <Navigate to="/setup" replace />;
  }
  if (location.pathname === "/login") {
    return <AuthPage key="login" setup={false} next={next} />;
  }
  return <Navigate to="/login" replace state={{
    from: location.pathname === "/setup" ? undefined : location.pathname + location.search + location.hash,
  }} />;
}
