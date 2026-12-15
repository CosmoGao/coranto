import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, FileText, LayoutGrid, LogOut, Menu, Rss, Settings, Tags, UserRound } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router";
import brand from "../../../../docs/frontend-standard/project-brand.json";
import { roleLabels, sessionKey, type User } from "../../api/accounts";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatBuildVersion, versionQuery } from "../../api/system";
import {
  ProcessingQueueDrawer,
  ProcessingQueueProvider,
  ProcessingQueueTrigger,
} from "../../features/queue/ProcessingQueue";
import { BasketDrawer, BasketProvider, BasketTrigger } from "../../features/reports/Basket";
import { Button } from "../ui/Button";
import { Drawer } from "../ui/Overlay";
import { ThemeControl } from "./Theme";

const navigation = [
  { label: "阅读器", path: "/reader", icon: BookOpen },
  { label: "情报大屏", path: "/wall", icon: LayoutGrid },
  { label: "选材与报告", path: "/reports", icon: FileText },
  { label: "信息源", path: "/sources", icon: Rss },
  { label: "标签管理", path: "/tags", icon: Tags },
  { label: "系统管理", path: "/admin", icon: Settings, admin: true },
];

export function BrandMark({ className = "brand-mark" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <rect x="4" y="4" width="56" height="56" rx="12" fill="var(--color-brand-seal)" />
      <rect x="12" y="12" width="40" height="8" rx="2" fill="var(--color-brand-seal-fg)" />
      <rect x="12" y="24" width="16" height="28" rx="2" fill="var(--color-brand-seal-fg)" />
      <rect x="32" y="24" width="20" height="12" rx="2" fill="var(--color-brand-seal-fg)" />
      <rect x="32" y="40" width="20" height="4" rx="2" fill="var(--color-brand-seal-fg)" />
      <rect x="32" y="48" width="12" height="4" rx="2" fill="var(--color-brand-seal-fg)" />
    </svg>
  );
}

export function Brand() {
  return (
    <span className="brand">
      <BrandMark />
      <span className="brand-name">{brand.nameZh}</span>
      <span className="brand-subtitle" lang="en">{brand.nameEn}</span>
    </span>
  );
}

export function SkipLink() {
  return <a className="skip-link" href="#main-content">跳到主内容</a>;
}

function useBuildVersionLabel() {
  const { data, isSuccess } = useQuery(versionQuery);
  return formatBuildVersion(isSuccess ? data : undefined);
}

function Navigation({ user, close }: { user: User; close?: () => void }) {
  return (
    <nav className="navigation" aria-label="主导航">
      {navigation.filter((item) => !item.admin || user.role === "admin").map(({ label, path, icon: Icon }) => (
        <NavLink key={path} to={path} end={path !== "/sources" && path !== "/reports"} onClick={close}>
          <Icon aria-hidden="true" /><span>{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

function AccountActions({
  user, actions, close, compact = false,
}: { user: User; actions?: ReactNode; close?: () => void; compact?: boolean }) {
  const query = useQueryClient();
  const [themeError, setThemeError] = useState<string | null>(null);
  const loggedOut = () => {
    query.removeQueries({ queryKey: ["admin"] });
    query.removeQueries({ queryKey: ["sources"] });
    query.removeQueries({ queryKey: ["source-packs"] });
    query.removeQueries({ queryKey: ["studio"] });
    query.removeQueries({ queryKey: ["drift"] });
    query.removeQueries({ queryKey: ["wechat"] });
    query.removeQueries({ queryKey: ["reader"] });
    query.removeQueries({ queryKey: ["tags"] });
    query.removeQueries({ queryKey: ["wall"] });
    query.removeQueries({ queryKey: ["wall-layout"] });
    query.removeQueries({ queryKey: ["clusters"] });
    query.removeQueries({ queryKey: ["basket"] });
    query.removeQueries({ queryKey: ["processing-queue"] });
    query.removeQueries({ queryKey: ["reports"] });
    query.removeQueries({ queryKey: ["report-templates"] });
    query.removeQueries({ queryKey: ["report-schedules"] });
    query.removeQueries({ queryKey: ["notification-channels"] });
    query.removeQueries({ queryKey: ["report-deliveries"] });
    query.removeQueries({ queryKey: ["api-keys"] });
    query.removeQueries({ queryKey: ["oauth-identities"] });
    query.removeQueries({ queryKey: ["oauth-providers"] });
    query.setQueryData(sessionKey, null);
  };
  const logout = useMutation({
    mutationFn: () => api<void>("/auth/logout", { method: "POST" }),
    onSuccess: loggedOut,
    onError: (error) => {
      if (error instanceof ApiError && error.status === 401) loggedOut();
    },
  });
  if (compact) {
    return (
      <div className="account-actions account-actions-compact">
        {actions}
        <div className="sidebar-account-row">
          <NavLink to="/settings" end className="sidebar-account" onClick={close}>
            <span className="account-icon"><UserRound aria-hidden="true" /></span>
            <div className="sidebar-account-info">
              <p>{user.display_name}</p>
              <span>{roleLabels[user.role]} · 个人设置</span>
            </div>
          </NavLink>
          <div className="sidebar-account-controls">
            <ThemeControl user={user} compact onErrorChange={setThemeError} />
            <Button
              variant="ghost"
              size="compact"
              iconOnly
              className="logout-action"
              aria-label="退出登录"
              loading={logout.isPending}
              loadingLabel="正在退出…"
              onClick={() => logout.mutate()}
            >
              <LogOut aria-hidden="true" />
            </Button>
          </div>
        </div>
        {themeError && <p className="field-error sidebar-footer-error" role="alert">{themeError}</p>}
        {logout.error && <p className="field-error sidebar-footer-error" role="alert">{errorMessage(logout.error)}</p>}
      </div>
    );
  }
  return (
    <div className="account-actions">
      {actions}
      <NavLink to="/settings" end className="sidebar-account" onClick={close}>
        <span className="account-icon"><UserRound aria-hidden="true" /></span>
        <div className="sidebar-account-info">
          <p>{user.display_name}</p>
          <span>{roleLabels[user.role]} · 个人设置</span>
        </div>
      </NavLink>
      <ThemeControl user={user} />
      <Button variant="ghost" className="logout-action" loading={logout.isPending} loadingLabel="正在退出…"
        onClick={() => logout.mutate()}>
        <LogOut aria-hidden="true" />退出登录
      </Button>
      {logout.error && <p className="field-error" role="alert">{errorMessage(logout.error)}</p>}
    </div>
  );
}

type ShellProps = { user: User; children: ReactNode; fixedForm?: boolean };

export function AppShell(props: ShellProps) {
  return <BasketProvider key={props.user.id} userId={props.user.id}><Shell {...props} /></BasketProvider>;
}

function Shell({ user, children, fixedForm = false }: ShellProps) {
  const versionLabel = useBuildVersionLabel();
  const [mobileOpen, setMobileOpen] = useState(false);
  const navigatingFromDrawer = useRef(false);
  const [basketOpen, setBasketOpen] = useState(false);
  const basketOpener = useRef<HTMLButtonElement>(null);
  const [queueOpen, setQueueOpen] = useState(false);
  const queueOpener = useRef<HTMLElement | null>(null);
  const main = useRef<HTMLElement>(null);
  const { pathname, hash } = useLocation();
  const previousPath = useRef(pathname);
  const openBasket = (button: HTMLButtonElement) => {
    setMobileOpen(false);
    setQueueOpen(false);
    basketOpener.current = button;
    setBasketOpen(true);
  };
  const openQueue = (opener?: HTMLElement | null) => {
    setMobileOpen(false);
    setBasketOpen(false);
    queueOpener.current = opener ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setQueueOpen(true);
  };
  const closeForNavigation = () => {
    navigatingFromDrawer.current = true;
    setMobileOpen(false);
  };

  useEffect(() => {
    if (pathname !== previousPath.current) {
      previousPath.current = pathname;
      main.current?.scrollTo(0, 0);
      main.current?.focus({ preventScroll: true });
    }
  }, [pathname]);

  useEffect(() => {
    const desktop = matchMedia("(min-width: 1200px)");
    const closeOnDesktop = () => { if (desktop.matches) setMobileOpen(false); };
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, []);

  return (
    <ProcessingQueueProvider userId={user.id} open={queueOpen} onOpen={openQueue}>
      <div className="app-shell">
        <SkipLink />
        <aside className="sidebar" aria-label="应用侧栏">
          <div className="sidebar-brand"><Brand /></div>
          <Navigation user={user} />
          <AccountActions
            user={user}
            compact
            actions={
              <div className="sidebar-utility-row">
                <ProcessingQueueTrigger onClick={openQueue} />
                <BasketTrigger onClick={openBasket} />
              </div>
            }
          />
          <footer className="build-version" data-testid="sidebar-build-version" lang="en">{versionLabel}</footer>
        </aside>
        <header className="mobile-header">
          <Drawer
            open={mobileOpen}
            onOpenChange={(next) => {
              if (next) {
                setBasketOpen(false);
                setQueueOpen(false);
              }
              setMobileOpen(next);
            }}
            side="left"
            title="主导航"
            description="切换页面或管理当前会话。"
            focusOnClose={() => {
              if (!navigatingFromDrawer.current) return null;
              navigatingFromDrawer.current = false;
              return main.current;
            }}
            trigger={<Button variant="ghost" iconOnly aria-label="打开导航"><Menu aria-hidden="true" /></Button>}
          >
            <div className="mobile-navigation-body">
              <div className="mobile-navigation-scroll">
                <Navigation user={user} close={closeForNavigation} />
                <AccountActions user={user} close={closeForNavigation} />
              </div>
              <footer className="build-version" data-testid="mobile-build-version" lang="en">{versionLabel}</footer>
            </div>
          </Drawer>
          <Brand />
          <div className="mobile-header-actions">
            <ProcessingQueueTrigger mobile onClick={openQueue} />
            <BasketTrigger mobile onClick={openBasket} />
          </div>
        </header>
        <main id="main-content" className={fixedForm ? "main-scroll fixed-form-main" : "main-scroll"} ref={main} tabIndex={-1}>
          {fixedForm ? children : <div className="content">{children}</div>}
        </main>
        <BasketDrawer open={basketOpen} onOpenChange={setBasketOpen}
          onNavigate={() => { basketOpener.current = null; setBasketOpen(false); }}
          focusOnClose={() => {
            if (basketOpener.current?.getClientRects().length) return basketOpener.current;
            if (hash === "#report-generator") {
              return document.getElementById("report-generator-heading") ?? main.current;
            }
            return main.current;
          }} />
        <ProcessingQueueDrawer open={queueOpen} onOpenChange={setQueueOpen}
          onNavigate={() => { queueOpener.current = null; setQueueOpen(false); }}
          focusOnClose={() => {
            if (queueOpener.current?.isConnected && queueOpener.current.getClientRects().length) {
              return queueOpener.current;
            }
            return main.current;
          }} />
      </div>
    </ProcessingQueueProvider>
  );
}

export function PublicShell({ children }: { children: ReactNode }) {
  const versionLabel = useBuildVersionLabel();
  return (
    <div className="public-shell">
      <SkipLink />
      <header className="public-header">
        <Brand />
        <ThemeControl compact popoverSide="bottom" />
      </header>
      <main id="main-content" className="public-main" tabIndex={-1}>{children}</main>
      <footer className="build-version public-build-version" data-testid="public-build-version" lang="en">{versionLabel}</footer>
    </div>
  );
}
