import * as ToastPrimitive from "@radix-ui/react-toast";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { CircleCheck, Info, X } from "lucide-react";
import { createContext, useCallback, useContext, useRef, useState, type ReactElement, type ReactNode } from "react";
import { Button } from "./Button";

type Notice = { id: number; title: string; tone: "success" | "info" };
const ToastContext = createContext<(title: string, tone?: Notice["tone"]) => void>(() => {});

export function FeedbackProvider({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<Notice | null>(null);
  const next = useRef(0);
  const notify = useCallback((title: string, tone: Notice["tone"] = "success") => {
    setNotice({ id: ++next.current, title, tone });
  }, []);
  return (
    <ToastContext.Provider value={notify}>
      <TooltipPrimitive.Provider delayDuration={350} skipDelayDuration={200}>
        <ToastPrimitive.Provider duration={5000} swipeDirection="right">
          {children}
          {notice && (
            <ToastPrimitive.Root
              className="toast" key={notice.id} type="background" open
              onOpenChange={(open) => { if (!open) setNotice(null); }}
            >
              {notice.tone === "success" ? <CircleCheck aria-hidden="true" /> : <Info aria-hidden="true" />}
              <ToastPrimitive.Title>{notice.title}</ToastPrimitive.Title>
              <ToastPrimitive.Close asChild>
                <Button variant="ghost" iconOnly aria-label="关闭提示"><X aria-hidden="true" /></Button>
              </ToastPrimitive.Close>
            </ToastPrimitive.Root>
          )}
          <ToastPrimitive.Viewport className="toast-viewport" label="通知（F8）" />
        </ToastPrimitive.Provider>
      </TooltipPrimitive.Provider>
    </ToastContext.Provider>
  );
}

export function useToast() {
  return useContext(ToastContext);
}

export function Tooltip({ label, children }: { label: string; children: ReactElement }) {
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content className="tooltip" sideOffset={6}>{label}</TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  );
}
