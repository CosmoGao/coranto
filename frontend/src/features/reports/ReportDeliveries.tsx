import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Send } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { api, errorMessage } from "../../api/client";
import {
  channelsQuery, deliveriesQuery, deliveryKey, isDeliveryActive, type Delivery,
} from "../../api/schedules";
import { Button } from "../../components/ui/Button";
import { Checkbox } from "../../components/ui/Fields";
import { useToast } from "../../components/ui/Feedback";
import { Drawer } from "../../components/ui/Overlay";
import { Card, EmptyState, FormError, Skeleton } from "../../components/ui/Surfaces";
import { ReportPagination, ReportReadError } from "./ReportControls";
import { DeliveryTable } from "./ScheduleControls";

function PushReport({ userId, reportId, close, focusOnClose }: {
  userId: string; reportId: string; close: () => void; focusOnClose: () => HTMLElement | null;
}) {
  const cache = useQueryClient();
  const toast = useToast();
  const channels = useQuery(channelsQuery(userId));
  const [selected, select] = useState<string[]>([]);
  const usable = channels.data?.filter((channel) => channel.is_enabled);
  const targets = selected.filter((id) => usable?.some((channel) => channel.id === id));
  const deliver = useMutation({
    mutationFn: () => api<Delivery[]>(`/reports/${reportId}/deliver`, {
      method: "POST", body: { channel_ids: targets },
    }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: deliveryKey(userId) });
      toast("报告推送已排队");
      close();
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!deliver.isPending && targets.length) deliver.mutate();
  }

  return <Drawer open title="推送此报告" description="选择接收此报告的推送通道。" focusOnClose={focusOnClose}
    onOpenChange={(open) => { if (!open && !deliver.isPending) close(); }}>
    <form onSubmit={submit} className="overlay-form" aria-busy={deliver.isPending}>
      <div className="overlay-body form-fields">
        {channels.isPending && <Skeleton label="正在加载推送通道…" />}
        {channels.isError && <ReportReadError title="无法加载推送通道" error={channels.error} retry={() => void channels.refetch()} />}
        {usable?.length === 0 && <EmptyState icon={Send} title="没有已启用的推送通道" description="创建或启用通道后即可推送。"
          action={<Link to="/reports?tab=channels">管理推送通道</Link>} />}
        {usable?.map((channel) => <Checkbox key={channel.id} label={channel.name} checked={selected.includes(channel.id)}
          disabled={deliver.isPending || (selected.length >= 30 && !selected.includes(channel.id))}
          onCheckedChange={(checked) => select(checked ? [...selected, channel.id] : selected.filter((id) => id !== channel.id))} />)}
        <FormError message={deliver.error ? errorMessage(deliver.error) : undefined} />
      </div>
      <div className="form-actions">
        <Button variant="secondary" disabled={deliver.isPending} onClick={close}>取消</Button>
        <Button type="submit" disabled={!targets.length} loading={deliver.isPending} loadingLabel="正在安排…">安排推送</Button>
      </div>
    </form>
  </Drawer>;
}

export function ReportDeliveries({ userId, reportId }: { userId: string; reportId: string }) {
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const deliveries = useQuery({
    ...deliveriesQuery(userId, reportId, page, size),
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => state.data?.items.some(isDeliveryActive) ? 3000 : false,
  });
  return <Card className="report-block">
    <div className="report-toolbar">
      <h2>推送历史</h2>
      <Button ref={opener} onClick={() => setOpen(true)}><Send aria-hidden="true" />推送此报告</Button>
    </div>
    {deliveries.isPending && <Skeleton label="正在加载推送历史…" />}
    {deliveries.isError && <ReportReadError title="无法加载推送历史" error={deliveries.error} retry={() => void deliveries.refetch()} />}
    {deliveries.data && <>
      <DeliveryTable items={deliveries.data.items} userId={userId} />
      {deliveries.data.total > 0 && <ReportPagination label="推送历史分页" unit="条" page={page} size={size}
        total={deliveries.data.total} hasNext={deliveries.data.has_next} updating={deliveries.isPlaceholderData}
        onPage={setPage} onSize={(value) => { setSize(value); setPage(1); }} />}
    </>}
    {open && <PushReport userId={userId} reportId={reportId} close={() => { setOpen(false); setPage(1); }}
      focusOnClose={() => opener.current} />}
  </Card>;
}
