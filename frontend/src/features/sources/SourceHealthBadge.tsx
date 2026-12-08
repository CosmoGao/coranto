import { CircleAlert, CircleCheck, CircleHelp, CirclePause, FileCheck, TriangleAlert } from "lucide-react";
import type { DriftAlertSummary } from "../../api/drift";
import type { Health } from "../../api/sources";
import { Badge } from "../../components/ui/Surfaces";

export const SOURCE_HEALTH = {
  healthy: { label: "健康", tone: "success", Icon: CircleCheck },
  degraded: { label: "异常", tone: "warning", Icon: TriangleAlert },
  failing: { label: "失败", tone: "danger", Icon: CircleAlert },
  paused: { label: "已暂停", tone: "neutral", Icon: CirclePause },
} as const;

export function SourceHealthBadge({ status }: { status: Health }) {
  const { label, tone, Icon } = typeof status === "string" && Object.hasOwn(SOURCE_HEALTH, status)
    ? SOURCE_HEALTH[status] : { label: "状态未知", tone: "neutral", Icon: CircleHelp } as const;
  return <Badge tone={tone}><Icon aria-hidden="true" />{label}</Badge>;
}

const SIGNALS = {
  consecutive_failures: "连续失败",
  parse_rate_drop: "解析率骤降",
  consecutive_empty: "连续空结果",
};

export function DriftAlertBadge({ alert }: { alert: DriftAlertSummary }) {
  if (alert.status === "proposal_ready") {
    return <Badge tone="info"><FileCheck aria-hidden="true" />修复提议就绪 · {SIGNALS[alert.signal_type]}</Badge>;
  }
  const critical = alert.severity === "critical";
  const Icon = critical ? CircleAlert : TriangleAlert;
  return <Badge tone={critical ? "danger" : "warning"}>
    <Icon aria-hidden="true" />漂移告警 · {SIGNALS[alert.signal_type]}
  </Badge>;
}

export function hasDriftDetails(status: Health, alert: DriftAlertSummary | null) {
  return !!alert || status === "degraded" || status === "failing";
}
