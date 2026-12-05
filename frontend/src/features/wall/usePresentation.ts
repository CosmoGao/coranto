import { useCallback, useEffect, useRef, useState } from "react";

export function usePresentation(drawerOpen: boolean) {
  const [presenting, setPresenting] = useState(false);
  const request = useRef<Promise<void> | null>(null);

  const exit = useCallback(() => {
    setPresenting(false);
    const pending = request.current;
    if (pending) void pending.then(() => {
      if (request.current === pending && document.fullscreenElement === document.documentElement) {
        return document.exitFullscreen();
      }
    }).catch(() => {});
  }, []);

  useEffect(() => {
    function onFullscreenChange() {
      if (!document.fullscreenElement && request.current) {
        request.current = null;
        setPresenting(false);
      }
    }
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => {
      document.removeEventListener("fullscreenchange", onFullscreenChange);
      // 跳转时即使全屏请求仍在进行，也要归还浏览器的全屏状态。
      const pending = request.current;
      request.current = null;
      if (pending) void pending.then(() => {
        if (document.fullscreenElement === document.documentElement) return document.exitFullscreen();
      }).catch(() => {});
    };
  }, []);

  useEffect(() => {
    if (!presenting || drawerOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.defaultPrevented) exit();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [presenting, drawerOpen, exit]);

  function toggle() {
    if (presenting) {
      exit();
      return;
    }
    setPresenting(true);
    if (document.fullscreenEnabled && document.fullscreenElement === null) {
      const pending = document.documentElement.requestFullscreen();
      request.current = pending;
      // 全屏不可用时，继续在当前浏览器窗口内隐藏应用导航。
      void pending.catch(() => { if (request.current === pending) request.current = null; });
    }
  }

  return { presenting, toggle };
}
