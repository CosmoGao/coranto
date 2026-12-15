import { CircleAlert, type LucideIcon } from "lucide-react";
import { useEffect, useRef, type ComponentPropsWithRef, type ReactNode } from "react";

export function Card({ className = "", ...props }: ComponentPropsWithRef<"div">) {
  return <div {...props} className={`card ${className}`} />;
}

export function Badge({
  tone = "neutral", children,
}: { tone?: "neutral" | "info" | "success" | "warning" | "danger" | "emphasis"; children: ReactNode }) {
  return <span className="badge" data-tone={tone}>{children}</span>;
}

export function Table({ label, caption, children, className = "" }: {
  label: string; caption: string; children: ReactNode; className?: string;
}) {
  return (
    <div className={`table-scroll ${className}`} role="region" aria-label={label} tabIndex={0}>
      <table className="table" role="table">
        <caption className="visually-hidden">{caption}</caption>
        {children}
      </table>
    </div>
  );
}

export function EmptyState({
  icon: Icon, title, description, action, heading = "h2",
}: { icon: LucideIcon; title: string; description: string; action?: ReactNode; heading?: "h1" | "h2" | "h3" }) {
  const Heading = heading;
  return (
    <div className="empty-state">
      <span className="empty-icon"><Icon aria-hidden="true" /></span>
      <Heading>{title}</Heading>
      <p>{description}</p>
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function Skeleton({ label = "正在加载…", rows = 4 }: { label?: string; rows?: number }) {
  return (
    <div className="skeleton" role="status" aria-busy="true">
      <span>{label}</span>
      {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton-row" aria-hidden="true" />)}
    </div>
  );
}

export function FormError({ message }: { message?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (message) ref.current?.focus();
  }, [message]);
  if (!message) return null;
  return (
    <div className="form-error" role="alert" tabIndex={-1} ref={ref}>
      <CircleAlert aria-hidden="true" />
      {message}
    </div>
  );
}
