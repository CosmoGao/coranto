import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Info, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { sessionKey } from "../../api/accounts";
import {
  sharedQuotaKey,
  type SharedQuotaMode,
  type SharedQuotaUpdate,
  type SharedQuotaView,
} from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, Card, FormError, Skeleton } from "../../components/ui/Surfaces";

const PATH = "/admin/shared-quota";
const MAX_SAFE_QUOTA = 9_007_199_254_740_991;
const FALLBACK_LIMITED_INPUT = "2000000";
const number = new Intl.NumberFormat("zh-CN");

const MODE_OPTIONS: { value: SharedQuotaMode; label: string; description: string }[] = [
  { value: "limited", label: "按日限额", description: "设定每日共享加工 Token 正整数上限" },
  { value: "unlimited", label: "不限", description: "不限制共享加工每日 Token 预算" },
  { value: "disabled", label: "暂停共享加工（0）", description: "拦截所有新的共享加工调用" },
];

export type SharedQuotaBadgeSpec = {
  label: string;
  tone: "success" | "warning" | "danger" | "info";
};

export function sharedQuotaBadge(quota: SharedQuotaView): SharedQuotaBadgeSpec {
  if (quota.mode === "unlimited") return { label: "不限", tone: "info" };
  if (quota.mode === "disabled") return { label: "已暂停（0）", tone: "warning" };
  const limit = quota.daily_token_quota ?? 0;
  if (limit > 0 && quota.used_today >= limit) return { label: "已用尽", tone: "danger" };
  if (limit > 0 && quota.used_today / limit >= 0.8) return { label: "接近上限", tone: "warning" };
  return { label: "按日限额", tone: "success" };
}

export function formatSharedQuotaUsage(quota: SharedQuotaView): string {
  const used = number.format(quota.used_today);
  if (quota.mode === "unlimited") return `${used} / 不限`;
  if (quota.mode === "disabled") return `${used} / 已暂停（0）`;
  return `${used} / ${number.format(quota.daily_token_quota ?? 0)} Token`;
}

export function formatSharedQuotaEnvDefault(quota: SharedQuotaView): string {
  if (quota.env_default_mode === "disabled") return "暂停共享加工（0）";
  return `按日限额 ${number.format(quota.env_default_quota)} Token`;
}

function defaultLimitInput(quota: SharedQuotaView): string {
  if (quota.mode === "limited" && quota.daily_token_quota !== null && quota.daily_token_quota > 0) {
    return String(quota.daily_token_quota);
  }
  if (quota.env_default_quota > 0) return String(quota.env_default_quota);
  return FALLBACK_LIMITED_INPUT;
}

function validateLimitedInput(raw: string): { value: number | null; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { value: null, error: "请输入正整数限额；如需不限或暂停请切换上方模式。" };
  }
  if (/^0+$/.test(trimmed)) {
    return { value: null, error: "禁止输入 0；如需不限或暂停请切换上方模式。" };
  }
  if (!/^\d+$/.test(trimmed)) {
    return { value: null, error: "请输入正整数，不支持负数、小数或非数字字符。" };
  }
  const parsed = Number(trimmed);
  if (!Number.isSafeInteger(parsed) || parsed > MAX_SAFE_QUOTA) {
    return { value: null, error: `数值不能超过 ${MAX_SAFE_QUOTA}（2^53 - 1）。` };
  }
  if (parsed < 1) {
    return { value: null, error: "禁止输入 0；如需不限或暂停请切换上方模式。" };
  }
  return { value: parsed, error: "" };
}

type Draft = { mode: SharedQuotaMode; limitInput: string };

export function SharedQuotaCard({
  userId,
  focusOnMount = false,
  onFocusConsumed,
}: {
  userId: string;
  focusOnMount?: boolean;
  onFocusConsumed?: () => void;
}) {
  const client = useQueryClient();
  const notify = useToast();
  const queryKey = [...sharedQuotaKey, userId] as const;

  const [draft, setDraft] = useState<Draft | null>(null);
  const [liveLimitError, setLiveLimitError] = useState("");
  const [serverError, setServerError] = useState<string>();
  const [serverFields, setServerFields] = useState<Record<string, string>>({});
  const [confirmPause, setConfirmPause] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);

  const headingRef = useRef<HTMLHeadingElement>(null);
  const limitInputRef = useRef<HTMLInputElement>(null);
  const saveButtonRef = useRef<HTMLButtonElement>(null);
  const resetButtonRef = useRef<HTMLButtonElement>(null);
  const pauseCancelRef = useRef<HTMLButtonElement>(null);
  const resetCancelRef = useRef<HTMLButtonElement>(null);
  const resetSucceededRef = useRef(false);

  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => api<SharedQuotaView>(PATH, { signal }),
    retry: false,
  });

  const denied = query.error instanceof ApiError ? query.error.status : null;
  useEffect(() => {
    if (denied === 401) client.setQueryData(sessionKey, null);
  }, [denied, client]);

  useEffect(() => {
    if (!focusOnMount) return;
    const heading = headingRef.current;
    if (heading) {
      heading.focus();
      heading.scrollIntoView?.({ block: "nearest" });
    }
    onFocusConsumed?.();
  }, [focusOnMount, onFocusConsumed]);

  async function syncCaches(result: SharedQuotaView) {
    await client.cancelQueries({ queryKey });
    client.setQueryData(queryKey, result);
    void client.invalidateQueries({ queryKey: sharedQuotaKey });
    void client.invalidateQueries({ queryKey: ["admin", "llm-usage"] });
  }

  const saveMutation = useMutation({
    mutationFn: (body: SharedQuotaUpdate) => api<SharedQuotaView>(PATH, { method: "PUT", body }),
    onSuccess: async (result) => {
      setDraft(null);
      setLiveLimitError("");
      setServerError(undefined);
      setServerFields({});
      setConfirmPause(false);
      await syncCaches(result);
      notify("共享加工日配额已保存");
    },
    onError: (error) => {
      setConfirmPause(false);
      setServerError(errorMessage(error));
      setServerFields(error instanceof ApiError ? error.fields : {});
    },
  });

  const resetMutation = useMutation({
    mutationFn: () => api<SharedQuotaView>(PATH, { method: "DELETE" }),
    onSuccess: async (result) => {
      resetSucceededRef.current = true;
      setDraft(null);
      setLiveLimitError("");
      setServerError(undefined);
      setServerFields({});
      await syncCaches(result);
      setConfirmReset(false);
      notify("已恢复环境变量默认共享配额");
    },
    onError: (error) => {
      resetSucceededRef.current = false;
      setConfirmReset(false);
      setServerError(errorMessage(error));
      setServerFields({});
    },
  });

  const data = query.data;
  const busy = saveMutation.isPending || resetMutation.isPending;
  const activeMode: SharedQuotaMode = draft?.mode ?? data?.mode ?? "limited";
  const activeLimitInput = draft?.limitInput ?? (data ? defaultLimitInput(data) : FALLBACK_LIMITED_INPUT);
  const badge = data ? sharedQuotaBadge(data) : null;
  const limitError = activeMode === "limited" ? (liveLimitError || serverFields.daily_token_quota || "") : "";

  function selectMode(nextMode: SharedQuotaMode) {
    if (!data || busy) return;
    setDraft({ mode: nextMode, limitInput: activeLimitInput });
    setServerError(undefined);
    setServerFields({});
    if (nextMode === "limited") {
      setLiveLimitError(validateLimitedInput(activeLimitInput).error);
    } else {
      setLiveLimitError("");
    }
  }

  function changeLimit(value: string) {
    if (!data || busy) return;
    setDraft({ mode: "limited", limitInput: value });
    setServerError(undefined);
    setServerFields({});
    setLiveLimitError(validateLimitedInput(value).error);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data || busy) return;
    setServerError(undefined);
    setServerFields({});

    if (activeMode === "limited") {
      const check = validateLimitedInput(activeLimitInput);
      if (check.error || check.value === null) {
        setLiveLimitError(check.error);
        limitInputRef.current?.focus();
        return;
      }
      saveMutation.mutate({ mode: "limited", daily_token_quota: check.value });
      return;
    }

    if (activeMode === "unlimited") {
      saveMutation.mutate({ mode: "unlimited", daily_token_quota: null });
      return;
    }

    // 从非暂停态切换至暂停态时弹出二次确认，避免误触阻断全部共享加工。
    if (data.mode !== "disabled") {
      setConfirmPause(true);
      return;
    }
    saveMutation.mutate({ mode: "disabled", daily_token_quota: 0 });
  }

  function confirmPauseSave() {
    if (busy) return;
    saveMutation.mutate({ mode: "disabled", daily_token_quota: 0 });
  }

  function openResetDialog() {
    if (busy) return;
    resetSucceededRef.current = false;
    setConfirmReset(true);
  }

  const operatorText = data?.source === "database"
    ? (data.updated_by
      ? `${data.updated_by.display_name}（@${data.updated_by.username}）`
      : "已删除账号")
    : null;

  return (
    <Card className="shared-quota-card">
      <div className="shared-quota-header">
        <h3 id="shared-quota-title" ref={headingRef} tabIndex={-1}>共享加工日配额</h3>
        {badge && <Badge tone={badge.tone}>{badge.label}</Badge>}
      </div>

      {query.isPending && <Skeleton label="正在加载共享加工日配额…" rows={2} variant="list" />}

      {query.isError && !data && (
        <div className="shared-quota-error">
          <FormError message={errorMessage(query.error)} />
          <div>
            <Button variant="secondary" onClick={() => void query.refetch()}>重新读取</Button>
          </div>
        </div>
      )}

      {data && (
        <>
          <div className="shared-quota-summary">
            <div className="shared-quota-usage-row">
              <span className="shared-quota-usage-label">
                今日已用（<span className="number">{data.usage_date}</span> · {data.timezone}）
              </span>
              <strong className="shared-quota-usage-value number">
                {formatSharedQuotaUsage(data)}
              </strong>
            </div>
            <p className="shared-quota-meta">
              生效来源：<strong>{data.source === "database" ? "页面自定义" : "环境变量默认"}</strong>
              <span className="muted">
                {" "}（环境变量回退值：{formatSharedQuotaEnvDefault(data)}）
              </span>
              {data.source === "database" && (
                <span className="muted">
                  {" · "}最近更新：{data.updated_at ? formatTime(data.updated_at) : "—"}
                  {" · "}操作人：{operatorText}
                </span>
              )}
            </p>
            <p className="shared-quota-scope muted">
              计费范围：共享信息源后台自动摘要/打标、向量化与管理员重试共享加工；个人手动触发、全文翻译、报告生成及私有源加工计入个人日配额。按当前实例时区（{data.timezone}）每日 00:00 重置，保存后即时生效，无需重启。
            </p>
          </div>

          <form noValidate className="shared-quota-form" onSubmit={submit}>
            <FormError message={serverError} />
            <fieldset className="shared-quota-modes" disabled={busy}>
              <legend className="shared-quota-legend">配额模式</legend>
              <div className="shared-quota-options">
                {MODE_OPTIONS.map((option) => {
                  const checked = activeMode === option.value;
                  return (
                    <label
                      key={option.value}
                      className="shared-quota-option"
                      data-checked={checked || undefined}
                    >
                      <input
                        type="radio"
                        name="shared-quota-mode"
                        value={option.value}
                        checked={checked}
                        onChange={() => selectMode(option.value)}
                      />
                      <span className="shared-quota-option-copy">
                        <strong>{option.label}</strong>
                        <span className="muted">{option.description}</span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            {activeMode === "limited" && (
              <div className="shared-quota-input-field">
                <Field
                  label="每日共享加工上限（Token）"
                  required
                  error={limitError}
                  help="请输入正整数（1 至 9,007,199,254,740,991）；禁止输入 0。"
                >
                  {(props) => (
                    <Input
                      {...props}
                      ref={limitInputRef}
                      inputMode="numeric"
                      maxLength={16}
                      disabled={busy}
                      value={activeLimitInput}
                      onChange={(event) => changeLimit(event.target.value)}
                    />
                  )}
                </Field>
              </div>
            )}

            {activeMode === "unlimited" && (
              <div className="shared-quota-notice" data-tone="info" role="note">
                <Info aria-hidden="true" />
                <p>不限制共享加工每日 Token 预算；仍受各模型服务速率限制与原生 CLI 每日调用次数上限约束，用量照常入账审计。</p>
              </div>
            )}

            {activeMode === "disabled" && (
              <div className="shared-quota-notice" data-tone="warning" role="note">
                <TriangleAlert aria-hidden="true" />
                <p>将拦截所有新的共享加工调用（已有摘要仍可正常阅读，不影响个人手动触发与私有源加工）。切换选项不会自动保存，请点击下方「保存配置」确认生效。</p>
              </div>
            )}

            <div className="shared-quota-actions">
              <Button
                ref={saveButtonRef}
                type="submit"
                loading={saveMutation.isPending}
                loadingLabel="正在保存…"
                disabled={resetMutation.isPending}
              >
                保存配置
              </Button>
              {data.source === "database" && (
                <Button
                  ref={resetButtonRef}
                  variant="danger-ghost"
                  disabled={busy}
                  onClick={openResetDialog}
                >
                  恢复环境变量默认
                </Button>
              )}
            </div>
          </form>
        </>
      )}

      <Dialog
        open={confirmPause}
        onOpenChange={(open) => {
          if (!open && !saveMutation.isPending) setConfirmPause(false);
        }}
        title="确认暂停共享加工？"
        description="暂停后，共享信息源的后台自动摘要/打标、向量化及管理员共享补跑都会被拦截（提示共享加工已暂停），直至管理员重新调整配额。已有摘要及个人配额任务不受影响。"
        focusOnOpen={() => pauseCancelRef.current}
        focusOnClose={() => saveButtonRef.current}
      >
        <div className="form-actions">
          <Button
            ref={pauseCancelRef}
            variant="secondary"
            disabled={saveMutation.isPending}
            onClick={() => setConfirmPause(false)}
          >
            继续调整
          </Button>
          <Button
            variant="danger"
            loading={saveMutation.isPending}
            loadingLabel="正在保存…"
            onClick={confirmPauseSave}
          >
            确认暂停
          </Button>
        </div>
      </Dialog>

      {data && (
        <Dialog
          open={confirmReset}
          onOpenChange={(open) => {
            if (!open && !resetMutation.isPending) setConfirmReset(false);
          }}
          title="恢复环境变量默认？"
          description={`将清除页面自定义配置，并立即回退至当前部署环境变量 CORANTO_SHARED_DAILY_TOKEN_QUOTA 的默认值：${formatSharedQuotaEnvDefault(data)}。`}
          focusOnOpen={() => resetCancelRef.current}
          focusOnClose={() =>
            resetSucceededRef.current || !resetButtonRef.current?.isConnected
              ? saveButtonRef.current
              : resetButtonRef.current
          }
        >
          <div className="form-actions">
            <Button
              ref={resetCancelRef}
              variant="secondary"
              disabled={resetMutation.isPending}
              onClick={() => setConfirmReset(false)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              loading={resetMutation.isPending}
              loadingLabel="正在恢复…"
              onClick={() => {
                if (!busy) resetMutation.mutate();
              }}
            >
              确认恢复默认
            </Button>
          </div>
        </Dialog>
      )}
    </Card>
  );
}
