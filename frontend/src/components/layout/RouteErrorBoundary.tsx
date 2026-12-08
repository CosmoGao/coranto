import { CircleAlert } from "lucide-react";
import { useEffect, useRef } from "react";
import { Button } from "../ui/Button";
import { Card, EmptyState } from "../ui/Surfaces";

export function RouteErrorBoundary() {
  const main = useRef<HTMLElement>(null);
  const title = "页面加载失败";

  useEffect(() => {
    main.current?.focus();
  }, []);

  return (
    <main className="public-main route-error" aria-label={title} tabIndex={-1} ref={main}>
      <Card className="public-state">
        <EmptyState icon={CircleAlert} heading="h1" title={title}
          description="请重试当前页面，或返回阅读器。"
          action={<div className="route-error-actions">
            <Button onClick={() => window.location.reload()}>重新加载</Button>
            <a className="button" data-variant="secondary" href="/reader">返回阅读器</a>
          </div>} />
      </Card>
    </main>
  );
}
