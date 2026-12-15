import * as PopoverPrimitive from "@radix-ui/react-popover";
import {
  createContext,
  useCallback,
  useContext,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactElement,
  type ReactNode,
  type Ref,
  type RefObject,
} from "react";
import { Link } from "react-router";

type ActionMenuContextValue = {
  close: (reason?: "select" | "dismiss" | "tab") => void;
};

const ActionMenuContext = createContext<ActionMenuContextValue>({
  close: () => {},
});

export type ActionMenuItemEntry =
  | {
      type?: "item";
      key?: string;
      label: ReactNode;
      icon?: ReactNode;
      tone?: "default" | "danger";
      disabled?: boolean;
      to?: string;
      onSelect?: () => void;
      "aria-label"?: string;
    }
  | {
      type: "separator";
      key?: string;
    };

export type ActionMenuProps = {
  trigger: ReactElement<Record<string, unknown>>;
  label: string;
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  align?: "start" | "center" | "end";
  side?: "top" | "right" | "bottom" | "left";
  sideOffset?: number;
  triggerRef?: Ref<HTMLButtonElement> | RefObject<HTMLElement | null>;
  className?: string;
  items?: ActionMenuItemEntry[];
  children?: ReactNode;
};

function assignTriggerRef(
  ref: ActionMenuProps["triggerRef"],
  node: HTMLButtonElement | null,
) {
  if (!ref) return;
  if (typeof ref === "function") {
    ref(node);
  } else {
    (ref as { current: HTMLElement | null }).current = node;
  }
}

function getEnabledMenuItems(container: HTMLElement | null): HTMLElement[] {
  if (!container) return [];
  return Array.from(container.querySelectorAll<HTMLElement>('[role="menuitem"]')).filter(
    (item) => !item.hasAttribute("disabled") && item.getAttribute("aria-disabled") !== "true",
  );
}

export function ActionMenu({
  trigger,
  label,
  open: controlledOpen,
  defaultOpen = false,
  onOpenChange,
  align = "end",
  side,
  sideOffset = 6,
  triggerRef,
  className = "",
  items,
  children,
}: ActionMenuProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const isControlled = controlledOpen !== undefined;
  const isOpen = isControlled ? controlledOpen : uncontrolledOpen;
  const localTriggerRef = useRef<HTMLButtonElement | null>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const openEdgeRef = useRef<"first" | "last">("first");
  const closeReasonRef = useRef<"select" | "dismiss" | "tab">("dismiss");

  const setOpen = useCallback((next: boolean) => {
    if (!isControlled) setUncontrolledOpen(next);
    onOpenChange?.(next);
  }, [isControlled, onOpenChange]);

  const close = useCallback((reason: "select" | "dismiss" | "tab" = "dismiss") => {
    closeReasonRef.current = reason;
    setOpen(false);
  }, [setOpen]);

  const handleOpenChange = useCallback((next: boolean) => {
    if (next) {
      closeReasonRef.current = "dismiss";
    }
    setOpen(next);
  }, [setOpen]);

  const setTriggerNode = useCallback((node: HTMLButtonElement | null) => {
    localTriggerRef.current = node;
    assignTriggerRef(triggerRef, node);
  }, [triggerRef]);

  function handleTriggerKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (isOpen) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      openEdgeRef.current = event.key === "ArrowUp" ? "last" : "first";
      setOpen(true);
    }
  }

  function handleMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Tab") {
      close("tab");
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const enabled = getEnabledMenuItems(contentRef.current);
    if (!enabled.length) return;
    event.preventDefault();
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const currentIndex = active ? enabled.indexOf(active) : -1;
    let nextIndex = 0;
    if (event.key === "ArrowDown") {
      nextIndex = currentIndex < 0 ? 0 : (currentIndex + 1) % enabled.length;
    } else if (event.key === "ArrowUp") {
      nextIndex = currentIndex <= 0 ? enabled.length - 1 : currentIndex - 1;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = enabled.length - 1;
    }
    enabled[nextIndex]?.focus();
  }

  return (
    <ActionMenuContext.Provider value={{ close }}>
      <PopoverPrimitive.Root open={isOpen} onOpenChange={handleOpenChange}>
        <PopoverPrimitive.Trigger
          asChild
          ref={setTriggerNode}
          aria-haspopup="menu"
          onKeyDown={handleTriggerKeyDown}
        >
          {trigger}
        </PopoverPrimitive.Trigger>
        <PopoverPrimitive.Portal>
          <PopoverPrimitive.Content
            ref={contentRef}
            role="menu"
            aria-label={label}
            align={align}
            side={side}
            sideOffset={sideOffset}
            collisionPadding={8}
            tabIndex={-1}
            className={`menu-popover ${className}`.trim()}
            onKeyDown={handleMenuKeyDown}
            onOpenAutoFocus={(event) => {
              event.preventDefault();
              const enabled = getEnabledMenuItems(contentRef.current);
              const target = openEdgeRef.current === "last" ? enabled.at(-1) : enabled[0];
              openEdgeRef.current = "first";
              if (target) target.focus();
              else contentRef.current?.focus();
            }}
            onCloseAutoFocus={(event) => {
              const reason = closeReasonRef.current;
              closeReasonRef.current = "dismiss";
              if (reason === "tab") {
                event.preventDefault();
                return;
              }
              const active = document.activeElement;
              const movedToExternalControl =
                active instanceof HTMLElement
                && active !== document.body
                && active !== document.documentElement
                && !contentRef.current?.contains(active);
              if (movedToExternalControl) {
                event.preventDefault();
                return;
              }
              event.preventDefault();
              if (localTriggerRef.current?.isConnected) {
                localTriggerRef.current.focus();
              }
            }}
          >
            {items?.map((entry, index) => (
              entry.type === "separator" ? (
                <ActionMenuSeparator key={entry.key ?? `sep-${index}`} />
              ) : (
                <ActionMenuItem
                  key={entry.key ?? `item-${index}`}
                  icon={entry.icon}
                  tone={entry.tone}
                  disabled={entry.disabled}
                  to={entry.to}
                  aria-label={entry["aria-label"]}
                  onSelect={entry.onSelect}
                >
                  {entry.label}
                </ActionMenuItem>
              )
            ))}
            {children}
          </PopoverPrimitive.Content>
        </PopoverPrimitive.Portal>
      </PopoverPrimitive.Root>
    </ActionMenuContext.Provider>
  );
}

export type ActionMenuItemProps = {
  children: ReactNode;
  icon?: ReactNode;
  tone?: "default" | "danger";
  disabled?: boolean;
  to?: string;
  onSelect?: () => void;
  className?: string;
  "aria-label"?: string;
};

export function ActionMenuItem({
  children,
  icon,
  tone = "default",
  disabled = false,
  to,
  onSelect,
  className = "",
  "aria-label": ariaLabel,
}: ActionMenuItemProps) {
  const { close } = useContext(ActionMenuContext);
  const toneAttr = tone === "danger" ? "danger" : undefined;
  const itemClassName = `menu-item ${className}`.trim();

  function handleActivate(event: MouseEvent<HTMLElement>) {
    if (disabled) {
      event.preventDefault();
      return;
    }
    close("select");
    onSelect?.();
  }

  function handleLinkKeyDown(event: KeyboardEvent<HTMLAnchorElement>) {
    if (event.key === " ") {
      event.preventDefault();
      if (!disabled) event.currentTarget.click();
    }
  }

  if (to && !disabled) {
    return (
      <Link
        role="menuitem"
        tabIndex={-1}
        to={to}
        className={itemClassName}
        data-tone={toneAttr}
        aria-label={ariaLabel}
        onClick={handleActivate}
        onKeyDown={handleLinkKeyDown}
      >
        {icon}
        <span>{children}</span>
      </Link>
    );
  }

  return (
    <button
      type="button"
      role="menuitem"
      tabIndex={-1}
      disabled={disabled}
      aria-disabled={disabled || undefined}
      aria-label={ariaLabel}
      className={itemClassName}
      data-tone={toneAttr}
      onClick={handleActivate}
    >
      {icon}
      <span>{children}</span>
    </button>
  );
}

export function ActionMenuSeparator({ className = "" }: { className?: string }) {
  return <hr role="separator" className={`menu-separator ${className}`.trim()} />;
}
