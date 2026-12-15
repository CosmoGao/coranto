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

export type SkeletonVariant = "list" | "article" | "cards" | "table";

const ARTICLE_LINE_WIDTHS = ["full", "wide", "medium", "wide", "short"] as const;

export function EmptyState({
  icon: Icon, title, description, action, heading = "h2",
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: ReactNode;
  heading?: "h1" | "h2" | "h3" | "h4";
}) {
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

export function Skeleton({
  label = "正在加载…",
  rows = 4,
  variant = "list",
}: {
  label?: string;
  rows?: number;
  variant?: SkeletonVariant;
}) {
  const count = Math.max(0, rows);
  return (
    <div className="skeleton" data-variant={variant} role="status" aria-busy="true">
      <span className="skeleton-label">{label}</span>
      {variant === "list" && Array.from({ length: count }, (_, i) => (
        <div key={i} className="skeleton-row" aria-hidden="true">
          <span className="skeleton-line skeleton-line-title" data-skeleton-block="true" />
          <span className="skeleton-line skeleton-line-meta" data-skeleton-block="true" />
        </div>
      ))}
      {variant === "article" && (
        <div className="skeleton-article" aria-hidden="true">
          <span className="skeleton-line skeleton-line-kicker" data-skeleton-block="true" />
          <span className="skeleton-line skeleton-line-heading" data-skeleton-block="true" />
          <div className="skeleton-summary" data-skeleton-block="true" />
          <div className="skeleton-paragraphs">
            {Array.from({ length: Math.max(1, count) }, (_, i) => (
              <span
                key={i}
                className="skeleton-line skeleton-line-body"
                data-width={ARTICLE_LINE_WIDTHS[i % ARTICLE_LINE_WIDTHS.length]}
                data-skeleton-block="true"
              />
            ))}
          </div>
        </div>
      )}
      {variant === "cards" && (
        <div className="skeleton-cards" aria-hidden="true">
          {Array.from({ length: count }, (_, i) => (
            <div key={i} className="skeleton-card">
              <span className="skeleton-line skeleton-line-title" data-skeleton-block="true" />
              <span className="skeleton-line skeleton-line-body" data-width="full" data-skeleton-block="true" />
              <span className="skeleton-line skeleton-line-meta" data-skeleton-block="true" />
            </div>
          ))}
        </div>
      )}
      {variant === "table" && (
        <div className="skeleton-table" aria-hidden="true">
          <div className="skeleton-table-head">
            <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
            <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
            <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
            <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
          </div>
          {Array.from({ length: count }, (_, i) => (
            <div key={i} className="skeleton-table-row">
              <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
              <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
              <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
              <span className="skeleton-line skeleton-line-cell" data-skeleton-block="true" />
            </div>
          ))}
        </div>
      )}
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
