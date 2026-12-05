import { useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { sessionQuery, setupQuery } from "./api/accounts";
import { errorMessage } from "./api/client";
import { AppShell, PublicShell } from "./components/layout/AppShell";
import { useUserTheme } from "./components/layout/Theme";
import { Button } from "./components/ui/Button";
import { Card, EmptyState, Skeleton } from "./components/ui/Surfaces";
import { AuthPage } from "./features/auth/AuthPage";
import { PermissionPage, WorkspacePlaceholder } from "./features/WorkspacePages";

const AdminPage = lazy(async () => ({ default: (await import("./features/admin/AdminPage")).AdminPage }));

export function AppRoutes() {
  const location = useLocation();
  const session = useQuery(sessionQuery);
  const setup = useQuery({ ...setupQuery, enabled: session.data === null });
  const user = session.data;
  useUserTheme(user);
  const from = location.state?.from;
  const next = typeof from === "string" && /^\/(reader|wall|reports|sources|tags|admin)$/.test(from)
    ? from
    : "/reader";

  if (user) {
    return (
      <Routes>
        <Route path="/" element={<Navigate to="/reader" replace />} />
        <Route path="/setup" element={<Navigate to={user.role === "admin" ? "/admin" : "/reader"} replace />} />
        <Route path="/login" element={<Navigate to={next} replace />} />
        <Route path="*" element={
          <AppShell user={user}>
            <Routes>
              <Route path="/reader" element={<WorkspacePlaceholder section="reader" />} />
              <Route path="/wall" element={<WorkspacePlaceholder section="wall" />} />
              <Route path="/reports" element={<WorkspacePlaceholder section="reports" />} />
              <Route path="/sources" element={<WorkspacePlaceholder section="sources" />} />
              <Route path="/tags" element={<WorkspacePlaceholder section="tags" />} />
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
    return <AuthPage key="login" setup={false} />;
  }
  return <Navigate to="/login" replace state={{ from: location.pathname === "/setup" ? undefined : location.pathname }} />;
}
