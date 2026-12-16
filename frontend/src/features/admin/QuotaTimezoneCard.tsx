import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { adminKey, sessionKey } from "../../api/accounts";
import {
  quotaTimezoneKey,
  sharedQuotaKey,
  type QuotaTimezoneUpdate,
  type QuotaTimezoneView,
} from "../../api/ai";
import { api, ApiError, errorMessage } from "../../api/client";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Feedback";
import { Field, Input } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { Badge, Card, FormError, Skeleton } from "../../components/ui/Surfaces";

const PATH = "/admin/quota-timezone";

export const COMMON_QUOTA_TIMEZONES = [
  { value: "Asia/Shanghai", label: "北京" },
  { value: "UTC", label: "协调世界时" },
  { value: "Asia/Tokyo", label: "东京" },
  { value: "Asia/Singapore", label: "新加坡" },
  { value: "America/New_York", label: "纽约" },
  { value: "America/Los_Angeles", label: "洛杉矶" },
  { value: "Europe/London", label: "伦敦" },
] as const;

export function QuotaTimezoneCard({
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
  const queryKey = [...quotaTimezoneKey, userId] as const;

  const [draft, setDraft] = useState<string | null>(null);
  const [liveError, setLiveError] = useState("");
  const [serverError, setServerError] = useState<string>();
  const [serverFields, setServerFields] = useState<Record<string, string>>({});
  const [confirmReset, setConfirmReset] = useState(false);

  const headingRef = useRef<HTMLHeadingElement>(null);
  const timezoneInputRef = useRef<HTMLInputElement>(null);
  const saveButtonRef = useRef<HTMLButtonElement>(null);
  const resetButtonRef = useRef<HTMLButtonElement>(null);
  const resetCancelRef = useRef<HTMLButtonElement>(null);
  const resetSucceededRef = useRef(false);

  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => api<QuotaTimezoneView>(PATH, { signal }),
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

  async function syncCaches(result: QuotaTimezoneView) {
    await client.cancelQueries({ queryKey });
    client.setQueryData(queryKey, result);
    void client.invalidateQueries({ queryKey: quotaTimezoneKey });
    void client.invalidateQueries({ queryKey: sharedQuotaKey });
    void client.invalidateQueries({ queryKey: adminKey });
    void client.invalidateQueries({ queryKey: sessionKey });
    void client.invalidateQueries({ queryKey: ["admin", "llm-usage"] });
  }

  const saveMutation = useMutation({
    mutationFn: (body: QuotaTimezoneUpdate) => api<QuotaTimezoneView>(PATH, { method: "PUT", body }),
    onSuccess: async (result) => {
      setDraft(null);
      setLiveError("");
      setServerError(undefined);
      setServerFields({});
      await syncCaches(result);
      notify(`配额与审计时区已保存（${result.timezone}）`);
    },
    onError: (error) => {
      setServerError(errorMessage(error));
      setServerFields(error instanceof ApiError ? error.fields : {});
    },
  });

  const resetMutation = useMutation({
    mutationFn: () => api<QuotaTimezoneView>(PATH, { method: "DELETE" }),
    onSuccess: async (result) => {
      resetSucceededRef.current = true;
      setDraft(null);
      setLiveError("");
      setServerError(undefined);
      setServerFields({});
      await syncCaches(result);
      setConfirmReset(false);
      notify(`已恢复环境变量默认时区（${result.timezone}）`);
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
  const activeTimezone = draft ?? data?.timezone ?? "";
  const trimmedDraft = activeTimezone.trim();
  const fieldError = liveError || serverFields.timezone || "";

  function selectPreset(value: string) {
    if (!data || busy) return;
    setDraft(value);
    setLiveError("");
    setServerError(undefined);
    setServerFields({});
  }

  function changeInput(value: string) {
    if (!data || busy) return;
    setDraft(value);
    setLiveError("");
    setServerError(undefined);
    setServerFields({});
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data || busy) return;
    setServerError(undefined);
    setServerFields({});
    if (!trimmedDraft) {
      setLiveError("请输入标准 IANA 时区名称（例如 Asia/Shanghai、UTC）。");
      timezoneInputRef.current?.focus();
      return;
    }
    setLiveError("");
    saveMutation.mutate({ timezone: trimmedDraft });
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
    <Card className="quota-timezone-card">
      <div className="quota-timezone-header">
        <h3 id="quota-timezone-title" ref={headingRef} tabIndex={-1}>配额与审计时区</h3>
        {data && (
          <Badge tone={data.source === "database" ? "info" : "neutral"}>
            <span className="number">UTC{data.utc_offset}</span>
          </Badge>
        )}
      </div>

      {query.isPending && <Skeleton label="正在加载配额与审计时区…" rows={2} variant="list" />}

      {query.isError && !data && (
        <div className="quota-timezone-error">
          <FormError message={errorMessage(query.error)} />
          <div>
            <Button variant="secondary" onClick={() => void query.refetch()}>重新读取</Button>
          </div>
        </div>
      )}

      {data && (
        <>
          <div className="quota-timezone-summary">
            <div className="quota-timezone-current-row">
              <div className="quota-timezone-identity">
                <strong className="quota-timezone-current number">{data.timezone}</strong>
                <span className="quota-timezone-offset number">UTC{data.utc_offset}</span>
              </div>
              <span className="quota-timezone-date">
                当前结算自然日：<strong className="number">{data.usage_date}</strong>
              </span>
            </div>
            <p className="quota-timezone-meta">
              生效来源：<strong>{data.source === "database" ? "页面自定义" : "环境变量默认"}</strong>
              <span className="muted">
                {" "}（环境变量回退值：<code className="admin-inline-code">{data.env_default_timezone}</code>）
              </span>
              {data.source === "database" && (
                <span className="muted">
                  {" · "}最近更新：{data.updated_at ? formatTime(data.updated_at) : "—"}
                  {" · "}操作人：{operatorText}
                </span>
              )}
            </p>
            <p className="quota-timezone-scope muted">
              适用范围：个人日配额、共享加工日配额、原生 CLI 每日调用上限及 Token 用量审计筛选与按日汇总。切换时区后即时生效，无需重启；仅调整日配额重置边界与审计归日，不修改历史用量原始记录。
            </p>
          </div>

          <form noValidate className="quota-timezone-form" onSubmit={submit}>
            <FormError message={serverError} />
            <div className="quota-timezone-presets-group">
              <span className="quota-timezone-presets-label" id="quota-timezone-presets-label">
                常用 IANA 时区
              </span>
              <div
                className="quota-timezone-presets"
                role="group"
                aria-labelledby="quota-timezone-presets-label"
              >
                {COMMON_QUOTA_TIMEZONES.map((preset) => {
                  const selected = trimmedDraft === preset.value;
                  return (
                    <button
                      key={preset.value}
                      type="button"
                      className="quota-timezone-preset"
                      aria-pressed={selected}
                      disabled={busy}
                      onClick={() => selectPreset(preset.value)}
                    >
                      <span className="quota-timezone-preset-id">{preset.value}</span>
                      <span className="quota-timezone-preset-label">{preset.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="quota-timezone-input-field">
              <Field
                label="IANA 时区名称"
                required
                error={fieldError || undefined}
                help="点击上方快捷项仅填入草稿，可手填任意标准 IANA 时区（区分大小写，不支持纯偏移或缩写），点击下方「保存时区」生效。"
              >
                {(props) => (
                  <Input
                    {...props}
                    ref={timezoneInputRef}
                    autoComplete="off"
                    spellCheck={false}
                    maxLength={64}
                    placeholder="Asia/Shanghai"
                    disabled={busy}
                    value={activeTimezone}
                    onChange={(event) => changeInput(event.target.value)}
                  />
                )}
              </Field>
            </div>

            <div className="quota-timezone-actions">
              <Button
                ref={saveButtonRef}
                type="submit"
                loading={saveMutation.isPending}
                loadingLabel="正在保存…"
                disabled={resetMutation.isPending}
              >
                保存时区
              </Button>
              {data.source === "database" && (
                <Button
                  ref={resetButtonRef}
                  variant="danger-ghost"
                  disabled={busy}
                  onClick={openResetDialog}
                >
                  恢复默认时区
                </Button>
              )}
            </div>
          </form>
        </>
      )}

      {data && (
        <Dialog
          open={confirmReset}
          onOpenChange={(open) => {
            if (!open && !resetMutation.isPending) setConfirmReset(false);
          }}
          title="恢复环境变量默认时区？"
          description={`将清除页面自定义时区，并立即回退至当前部署环境变量默认时区：${data.env_default_timezone}。仅调整日配额重置边界与审计归日，不修改历史用量原始记录。`}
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
              确认恢复默认时区
            </Button>
          </div>
        </Dialog>
      )}
    </Card>
  );
}
