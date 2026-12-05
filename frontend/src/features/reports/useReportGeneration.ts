import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, errorMessage } from "../../api/client";
import {
  basketKey, reportEvents, reportsKey, reportQuery,
  type Citations, type CreateReport, type Progress, type ReportCreated, type Strategy,
} from "../../api/reports";

type LiveReport = {
  status: "idle" | "connecting" | "streaming" | "completed" | "interrupted" | "failed" | "cancelled";
  id?: string;
  citations: Citations;
  strategy?: Strategy;
  markdown: string;
  progress?: Progress;
  message?: string;
  cleanedCitations?: number;
};

const empty: LiveReport = { status: "idle", markdown: "", citations: {} };

export function useReportGeneration(userId: string) {
  const client = useQueryClient();
  const controller = useRef<AbortController | null>(null);
  const [live, setLive] = useState(empty);
  const [cancelError, setCancelError] = useState("");
  const [cancelling, setCancelling] = useState(false);
  useEffect(() => () => controller.current?.abort(), []);

  async function connect(input: CreateReport | string) {
    if (controller.current) return;
    const request = new AbortController();
    controller.current = request;
    const { signal } = request;
    setCancelError("");
    setLive({ ...empty, status: "connecting" });
    let id = typeof input === "string" ? input : undefined;
    try {
      if (typeof input !== "string") {
        const created = await api<ReportCreated>("/reports", { method: "POST", body: input, signal });
        id = created.id;
        setLive((current) => ({ ...current, id, citations: created.citations, strategy: created.synthesis_strategy }));
      } else {
        setLive((current) => ({ ...current, id }));
      }
      if (!id) return;
      let completed = false;
      await reportEvents(id, signal, (event) => {
        switch (event.type) {
          case "meta":
            setLive((current) => ({ ...current, status: "streaming", strategy: event.data.synthesis_strategy, citations: event.data.citations }));
            break;
          case "progress":
            setLive((current) => ({ ...current, progress: event.data }));
            break;
          case "delta":
            setLive((current) => ({ ...current, markdown: current.markdown + event.data.text }));
            break;
          case "done":
            completed = true;
            setLive((current) => ({ ...current, cleanedCitations: event.data.invalid_citations_stripped }));
            break;
          case "error":
            setLive((current) => ({ ...current, status: event.data.code === "REPORT_CANCELLED" ? "cancelled" : "failed",
              markdown: "", message: event.data.message }));
            break;
        }
      });
      if (completed) {
        const query = reportQuery(userId, id);
        // 已校验的归档正文可能移除了模型生成的越界引用。
        const saved = await api<Awaited<ReturnType<typeof query.queryFn>>>("/reports/" + id, { signal });
        client.setQueryData(query.queryKey, saved);
        setLive((current) => ({ ...current, status: "completed", markdown: saved.content_markdown, citations: saved.citations }));
      }
    } catch (error) {
      if (!signal.aborted) {
        setLive((current) => ({ ...current, id, status: id ? "interrupted" : "failed", message: errorMessage(error) }));
      }
    } finally {
      if (controller.current === request) controller.current = null;
      if (id) {
        void client.invalidateQueries({ queryKey: [...reportsKey(userId), "history"] });
        void client.invalidateQueries({ queryKey: basketKey(userId) });
      }
    }
  }

  async function cancel() {
    if (!live.id || cancelling) return;
    setCancelError("");
    setCancelling(true);
    try {
      await api("/reports/" + live.id + "/cancel", { method: "POST" });
      controller.current?.abort();
      controller.current = null;
      setLive((current) => ({ ...current, status: "cancelled", markdown: "", message: "报告生成已取消。" }));
      void client.invalidateQueries({ queryKey: reportsKey(userId) });
    } catch (error) {
      setCancelError(errorMessage(error));
    } finally {
      setCancelling(false);
    }
  }

  return { live, connect, cancelling, cancel, cancelError, busy: live.status === "connecting" || live.status === "streaming" };
}
