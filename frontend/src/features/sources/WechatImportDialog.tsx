import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent, type ReactElement } from "react";
import { Link } from "react-router";
import { api, ApiError, errorMessage } from "../../api/client";
import { readerKey } from "../../api/reader";
import { sourcesKey } from "../../api/sources";
import { wechatKey, type WechatImport } from "../../api/wechat";
import { Button } from "../../components/ui/Button";
import { Field, Input } from "../../components/ui/Fields";
import { Dialog } from "../../components/ui/Overlay";
import { FormError } from "../../components/ui/Surfaces";

const inProgress = (job?: WechatImport) => job?.status === "queued" || job?.status === "running";

export type WechatImportDialogProps = {
  userId: string;
  trigger?: ReactElement;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  focusOnClose?: () => HTMLElement | null;
};

export function WechatImportDialog({
  userId,
  trigger,
  open: controlledOpen,
  onOpenChange,
  focusOnClose,
}: WechatImportDialogProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const isControlled = controlledOpen !== undefined;
  const open = isControlled ? controlledOpen : uncontrolledOpen;
  const [url, setUrl] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const feedback = useRef<HTMLDivElement>(null);
  const cache = useQueryClient();
  const submit = useMutation({
    mutationFn: (link: string) => api<WechatImport>("/wechat/import", { method: "POST", body: { url: link } }),
  });
  const jobId = submit.data?.job_id;
  const poll = useQuery({
    queryKey: [...wechatKey(userId), "imports", jobId],
    enabled: open && !!jobId && inProgress(submit.data),
    queryFn: ({ signal }) => api<WechatImport>("/wechat/imports/" + jobId, { signal }),
    refetchInterval: ({ state }) => state.status !== "error" && inProgress(state.data ?? submit.data) ? 1200 : false,
    retry: false,
  });
  const job = poll.data ?? submit.data;
  const articleId = job?.article_id;
  const active = inProgress(job);
  const error = submit.error;
  const invalidUrl = error instanceof ApiError ? error.fields.url : undefined;
  useEffect(() => {
    if (!articleId) return;
    void cache.invalidateQueries({ queryKey: readerKey(userId) });
    void cache.invalidateQueries({ queryKey: sourcesKey(userId) });
    void cache.invalidateQueries({ queryKey: ["wall", userId] });
  }, [articleId, cache, userId]);
  useEffect(() => {
    if (open && articleId) feedback.current?.focus();
  }, [articleId, open]);
  useEffect(() => {
    if (open && invalidUrl) input.current?.focus();
  }, [invalidUrl, open]);

  function handleOpenChange(next: boolean) {
    if (!isControlled) setUncontrolledOpen(next);
    onOpenChange?.(next);
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (url.trim() && !submit.isPending && !active && !articleId) submit.mutate(url.trim());
  }

  return <Dialog open={open} onOpenChange={handleOpenChange} trigger={trigger}
    focusOnOpen={() => articleId ? feedback.current : input.current}
    focusOnClose={focusOnClose}
    title="导入公众号文章" description="粘贴微信分享链接，文章将保存到你的私有订阅。">
    <form onSubmit={save} className="overlay-form">
      <div className="overlay-body form-fields">
        {!articleId && <Field label="公众号文章链接" required error={invalidUrl} help="支持 mp.weixin.qq.com 的单篇文章链接。">
          {(props) => <Input {...props} ref={input} type="url" inputMode="url" autoComplete="off" required
            maxLength={2048} readOnly={active || submit.isPending} value={url}
            onChange={(event) => { setUrl(event.target.value); if (error) submit.reset(); }} />}
        </Field>}
        <div tabIndex={-1} ref={feedback} className="wechat-import-feedback">
          <p role="status">
            {articleId ? (job?.duplicate ? "这篇文章已导入。" : "导入完成，文章可在阅读器中查看。")
              : job?.status === "queued" ? "已排队，等待抓取文章。"
                : job?.status === "running" ? "正在抓取并提取正文…" : ""}
          </p>
          <FormError message={error && !invalidUrl ? errorMessage(error)
            : job?.status === "failed" ? job.error_summary || "导入失败，请重新提交链接。"
              : poll.isError ? errorMessage(poll.error) : ""} />
          {active && poll.isError && <Button variant="secondary" onClick={() => void poll.refetch()}>重试进度</Button>}
        </div>
      </div>
      <div className="form-actions">
        {articleId ? <>
          <Button variant="secondary" onClick={() => { setUrl(""); submit.reset(); }}>继续导入</Button>
          <Link to={"/reader?article=" + articleId} className="button" data-variant="primary"
            onClick={() => handleOpenChange(false)}>前往阅读器查看</Link>
        </> : <>
          <Button variant="secondary" onClick={() => handleOpenChange(false)}>{active ? "关闭" : "取消"}</Button>
          <Button type="submit" disabled={active || !url.trim()} loading={submit.isPending} loadingLabel="正在提交…">导入文章</Button>
        </>}
      </div>
    </form>
  </Dialog>;
}
