import type { ComponentPropsWithRef } from "react";

type ButtonProps = ComponentPropsWithRef<"button"> & {
  variant?: "primary" | "secondary" | "ghost" | "text" | "danger" | "danger-ghost" | "danger-text";
  size?: "default" | "compact";
  iconOnly?: boolean;
  loading?: boolean;
  loadingLabel?: string;
};

export function Button({
  type = "button",
  variant = "primary",
  size = "default",
  iconOnly = false,
  loading = false,
  loadingLabel,
  disabled,
  className = "",
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      type={type}
      className={`button ${className}`}
      data-variant={variant}
      data-size={size}
      data-icon-only={iconOnly || undefined}
      data-loading={(loading && !!loadingLabel) || undefined}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      aria-label={loading ? loadingLabel ?? props["aria-label"] : props["aria-label"]}
    >
      <span className="button-content" aria-hidden={loading || undefined}>{children}</span>
      {!iconOnly && loadingLabel && <span className="button-progress" aria-hidden="true">{loadingLabel}</span>}
    </button>
  );
}
