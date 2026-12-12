import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactElement, ReactNode } from "react";
import { Button } from "./Button";

type OverlayProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  scrollableDescription?: boolean;
  children: ReactNode;
  trigger?: ReactElement;
  side?: "left" | "right";
  className?: string;
  focusOnClose?: () => HTMLElement | null;
  focusOnOpen?: () => HTMLElement | null;
  onEscapeKeyDown?: (event: KeyboardEvent) => void;
};

function Overlay({
  open, onOpenChange, title, description, scrollableDescription, trigger, side, focusOnClose, focusOnOpen,
  onEscapeKeyDown, children, className = "",
}: OverlayProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      {trigger && <DialogPrimitive.Trigger asChild>{trigger}</DialogPrimitive.Trigger>}
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="overlay-backdrop" />
        <DialogPrimitive.Content
          className={`overlay-panel ${side ? "drawer" : "dialog"} ${className}`}
          data-side={side}
          onEscapeKeyDown={onEscapeKeyDown}
          onOpenAutoFocus={(event) => {
            const target = focusOnOpen?.();
            if (target) {
              event.preventDefault();
              target.focus();
            }
          }}
          onCloseAutoFocus={(event) => {
            const target = focusOnClose?.();
            if (target?.isConnected) {
              event.preventDefault();
              target.focus();
            }
          }}
        >
          <div className="overlay-header">
            <div>
              <DialogPrimitive.Title>{title}</DialogPrimitive.Title>
              <DialogPrimitive.Description tabIndex={scrollableDescription ? 0 : undefined}>
                {description}
              </DialogPrimitive.Description>
            </div>
            <DialogPrimitive.Close asChild>
              <Button variant="ghost" iconOnly aria-label="关闭"><X aria-hidden="true" /></Button>
            </DialogPrimitive.Close>
          </div>
          {children}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

export function Dialog(props: Omit<OverlayProps, "side">) {
  return <Overlay {...props} />;
}

export function Drawer({ side = "right", ...props }: OverlayProps) {
  return <Overlay {...props} side={side} />;
}
