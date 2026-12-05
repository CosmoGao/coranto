import { CircleAlert, CircleCheck, CirclePause, TriangleAlert } from "lucide-react";
import type { Health } from "../../api/sources";
import { Badge } from "../../components/ui/Surfaces";

export const SOURCE_HEALTH = {
  healthy: { label: "健康", tone: "success", Icon: CircleCheck },
  degraded: { label: "异常", tone: "warning", Icon: TriangleAlert },
  failing: { label: "失败", tone: "danger", Icon: CircleAlert },
  paused: { label: "已暂停", tone: "neutral", Icon: CirclePause },
} as const;

export function SourceHealthBadge({ status }: { status: Health }) {
  const { label, tone, Icon } = SOURCE_HEALTH[status];
  return <Badge tone={tone}><Icon aria-hidden="true" />{label}</Badge>;
}
