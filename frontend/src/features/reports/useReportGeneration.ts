import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, errorMessage } from "../../api/client";
import {
  basketKey, cancelReport, reportEvents, reportsKey,
  type Citations, type Progress, type Strategy,
} from "../../api/reports";

type LiveReport = {
  status: "idle" | "connecting" | "pending" | "streaming" | "completed" | "interrupted" | "failed" | "cancelled";
  id?: string;
  attempt?: number;
  citations: Citations;
  strategy?: Strategy;
  markdown: string;
  progress?: Progress;
  message?: string;
};

const empty: LiveReport = { status: "idle", markdown: "", citations: {} };

export function useReportGeneration(userId: string, id?: string) {
  const client = useQueryClient();
  const [state, setLive] = useState(empty);
  const [subscription, setSubscription] = useState(0);
  const live = state.id === id ? state : id ? { ...empty, id, status: "connecting" as const } : empty;
  const reconnect = () => setSubscription((current) => current + 1);

  useEffect(() => {
    if (!id) return;
    let connection: AbortController | undefined;
    let terminal = false;
    const offline = () => {
      if (terminal) return;
      connection?.abort();
      setLive((current) => ({ ...(current.id === id ? current : empty), id, status: "interrupted",
        message: "网络已断开，恢复后将重新连接报告。" }));
    };
    async function subscribe(reportId: string) {
      if (terminal) return;
      if (!navigator.onLine) {
        offline();
        return;
      }
      connection?.abort();
      connection = new AbortController();
      const { signal } = connection;
      setLive((current) => ({ ...(current.id === reportId ? current : empty), id: reportId, status: "connecting", message: undefined }));
      let markdown = "";
      try {
        await reportEvents(reportId, signal, (event) => {
          if (signal.aborted) return;
          switch (event.type) {
            case "meta":
              setLive((current) => ({
                ...(current.attempt === event.data.generation_attempt ? current : empty),
                id: reportId, attempt: event.data.generation_attempt, status: event.data.status === "pending" ? "pending" : "streaming",
                strategy: event.data.synthesis_strategy, citations: event.data.citations,
              }));
              break;
            case "progress":
              setLive((current) => ({ ...current, progress: event.data }));
              break;
            case "delta": {
              markdown += event.data.text;
              const preview = markdown;
              setLive((current) => ({ ...current, markdown: current.markdown.startsWith(preview) ? current.markdown : preview }));
              break;
            }
            case "done":
              terminal = true;
              setLive((current) => ({ ...current, status: "completed", markdown: event.data.content_markdown }));
              break;
            case "error":
              terminal = true;
              if (event.data.code === "REPORT_ATTEMPT_CHANGED") {
                setSubscription((current) => current + 1);
              } else {
                setLive((current) => ({ ...current, status: event.data.code === "REPORT_CANCELLED" ? "cancelled" : "failed",
                  markdown: "", message: event.data.message }));
              }
              break;
          }
        });
      } catch (error) {
        if (signal.aborted) return;
        terminal = error instanceof ApiError && [401, 403, 404].includes(error.status);
        setLive((current) => ({ ...current, status: terminal ? "failed" : "interrupted",
          ...(terminal ? { attempt: undefined, markdown: "" } : {}), message: errorMessage(error) }));
      } finally {
        if (!signal.aborted && terminal) {
          void client.invalidateQueries({ queryKey: reportsKey(userId) });
          void client.invalidateQueries({ queryKey: basketKey(userId) });
        }
      }
    }
    const online = () => { void subscribe(id); };
    window.addEventListener("offline", offline);
    window.addEventListener("online", online);
    online();
    return () => {
      connection?.abort();
      window.removeEventListener("offline", offline);
      window.removeEventListener("online", online);
    };
  }, [client, id, subscription, userId]);

  const cancellation = useMutation({
    mutationFn: cancelReport,
    networkMode: "always",
    onSuccess: reconnect,
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        void client.invalidateQueries({ queryKey: reportsKey(userId) });
      }
    },
  });

  function cancel() {
    if (id && live.attempt && !cancellation.isPending) cancellation.mutate({ id, generation_attempt: live.attempt });
  }

  return {
    live, reconnect, cancel, cancelling: cancellation.isPending,
    cancelError: cancellation.isError ? errorMessage(cancellation.error) : undefined,
    busy: live.status === "connecting" || live.status === "pending" || live.status === "streaming",
  };
}
