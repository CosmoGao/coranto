import * as Popover from "@radix-ui/react-popover";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, Inbox, Search } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router";
import type { User } from "../../api/accounts";
import { errorMessage } from "../../api/client";
import { listQuery, readerSourcesQuery, tagOptions, tagQuery, type ArticleFilters, type ArticleSort } from "../../api/reader";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox, Field, Input, Select } from "../../components/ui/Fields";
import { Badge, Card, EmptyState, Skeleton } from "../../components/ui/Surfaces";
import { useBasket } from "./Basket";
import { ReportPagination, ReportReadError } from "./ReportControls";

const DATES = [
  { value: "all", label: "不限日期" },
  { value: "today", label: "今天" },
  { value: "week", label: "最近 7 天" },
  { value: "month", label: "最近 30 天" },
  { value: "custom", label: "自定义日期" },
];
const DATE_FIELDS = [
  { value: "published_at", label: "发布时间" },
  { value: "fetched_at", label: "入库时间" },
];
const STATES = [{ value: "any", label: "不限" }, { value: "true", label: "已读" }, { value: "false", label: "未读" }];
const STARRED = [{ value: "any", label: "不限" }, { value: "true", label: "已收藏" }, { value: "false", label: "未收藏" }];
const SORTS = [
  { value: "published_desc", label: "最近发布" },
  { value: "fetched_desc", label: "最近入库" },
  { value: "importance_desc", label: "重要度优先" },
];
const IMPORTANCE = [{ value: "all", label: "不限评分" },
  ...[1, 2, 3, 4, 5].map((score) => ({ value: String(score), label: String(score) + " 分及以上" })),
];
const BASKET_FILTERS = [
  { value: "all", label: "不限选材状态" },
  { value: "true", label: "在选材篮中" },
  { value: "false", label: "未加入选材篮" },
];
const DEFAULTS = {
  q: "",
  sources: [] as string[],
  tags: [] as string[],
  exclude: [] as string[],
  mode: "or" as "or" | "and",
  dateField: "published_at" as "published_at" | "fetched_at",
  preset: "all",
  start: "",
  end: "",
  read: "any",
  starred: "any",
  minimum: "all",
  basket: "all",
};

function BoolSelection(value: string) {
  return value === "any" || value === "all" ? undefined : value === "true";
}

function selectDate(preset: string, start: string, end: string) {
  if (preset === "all") return {};
  const first = preset === "custom" && start ? new Date(start + "T00:00:00") : new Date();
  const last = preset === "custom" && end ? new Date(end + "T00:00:00") : new Date();
  if (preset === "week") first.setDate(first.getDate() - 6);
  if (preset === "month") first.setDate(first.getDate() - 29);
  first.setHours(0, 0, 0, 0);
  last.setHours(23, 59, 59, 999);
  return {
    date_from: preset !== "custom" || start ? first.toISOString() : undefined,
    date_to: preset !== "custom" || end ? last.toISOString().replace(/\.999Z$/, ".999999Z") : undefined,
  };
}

export function MultiSelect({ label, options, selected, change, loading, error, retry }: {
  label: string; options: { value: string; label: string }[]; selected: string[];
  change: (ids: string[]) => void; loading?: boolean; error?: unknown; retry: () => void;
}) {
  const titleId = useId();
  return <Field label={label}>{(field) => <Popover.Root modal>
    <Popover.Trigger asChild>
      <Button {...field} variant="secondary" className="report-multi-trigger">
        {selected.length ? "已选 " + selected.length + " 项" : "不限"}<ChevronDown aria-hidden="true" />
      </Button>
    </Popover.Trigger>
    <Popover.Portal>
      <Popover.Content className="report-multi-options" align="start" sideOffset={4} collisionPadding={16} aria-labelledby={titleId}>
        <p id={titleId}><strong>{label}</strong></p>
        {loading && <Skeleton label={"正在加载" + label + "…"} rows={2} />}
        {!!error && <><p className="field-error" role="alert">{errorMessage(error)}</p>
          <Button variant="secondary" onClick={retry}>重试</Button></>}
        {!options.length && !loading && !error && <p className="muted">暂无可选项。</p>}
        {options.map((option) => <Checkbox key={option.value} label={option.label}
          checked={selected.includes(option.value)} disabled={selected.length >= 100 && !selected.includes(option.value)}
          onCheckedChange={(checked) => change(checked
            ? [...selected, option.value] : selected.filter((id) => id !== option.value))} />)}
        {selected.length >= 100 && <p className="muted">最多选择 100 项。</p>}
        <div className="report-actions">
          <Popover.Close asChild><Button variant="secondary">完成选择</Button></Popover.Close>
          {selected.length > 0 && <Button variant="ghost" onClick={() => change([])}>清除选择</Button>}
        </div>
      </Popover.Content>
    </Popover.Portal>
  </Popover.Root>}</Field>;
}

export function ArticleSelection({ user, filters, setFilters }: {
  user: User; filters: ArticleFilters; setFilters: (filters: ArticleFilters) => void;
}) {
  const basket = useBasket();
  const [draft, setDraft] = useState(DEFAULTS);
  const [dateError, setDateError] = useState("");
  const [checked, setChecked] = useState<string[]>([]);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [sort, setSort] = useState<ArticleSort>("published_desc");
  const tags = useQuery(tagQuery(user.id));
  const sources = useQuery(readerSourcesQuery(user.id));
  const results = useQuery({ ...listQuery(user, filters, sort, page, size), placeholderData: keepPreviousData });
  const tagChoices = tagOptions(tags.data ?? []);
  const sourceChoices = (sources.data ?? []).map((source) => ({
    value: source.id, label: source.subscription.custom_title || source.title,
  }));

  const items = results.data?.items ?? [];
  const eligible = items.filter((article) => !basket.ids.has(article.id)).map((article) => article.id);
  const selectedIds = eligible.filter((id) => checked.includes(id));
  const changing = results.isPlaceholderData || basket.change.isPending;
  const filtered = Object.values(filters).some((value) => value !== undefined && value !== "");

  function setField<K extends keyof typeof DEFAULTS>(name: K, value: (typeof DEFAULTS)[K]) {
    setDraft((current) => ({ ...current, [name]: value }));
  }
  function pageTo(value: number) {
    setPage(value);
    setChecked([]);
  }
  function apply(event: FormEvent) {
    event.preventDefault();
    if (draft.preset === "custom" && draft.start && draft.end && draft.start > draft.end) {
      setDateError("开始日期须早于或等于结束日期。");
      return;
    }
    setDateError("");
    setFilters({
      q: draft.q.trim() || undefined,
      source_id: draft.sources.length ? draft.sources : undefined,
      tag_ids: draft.tags.length ? draft.tags : undefined,
      tag_mode: draft.tags.length ? draft.mode : undefined,
      exclude_tag_ids: draft.exclude.length ? draft.exclude : undefined,
      date_field: draft.preset === "all" ? undefined : draft.dateField,
      ...selectDate(draft.preset, draft.start, draft.end),
      is_read: BoolSelection(draft.read),
      is_starred: BoolSelection(draft.starred),
      min_importance: draft.minimum === "all" ? undefined : Number(draft.minimum),
      in_basket: BoolSelection(draft.basket),
    });
    pageTo(1);
  }
  function reset() {
    setDraft(DEFAULTS);
    setDateError("");
    setFilters({});
    setSort("published_desc");
    pageTo(1);
  }

  return <Card className="report-block" aria-labelledby="report-selection-title">
    <h2 id="report-selection-title">筛选文章</h2>
    <form className="report-filters" role="search" aria-label="报告文章筛选" onSubmit={apply}>
      <div className="report-filter-grid">
        <div className="report-filter-wide"><Field label="关键词">{(field) =>
          <Input {...field} value={draft.q} maxLength={255} onChange={(event) => setField("q", event.target.value)}
            placeholder="搜索标题、译文、摘要或正文" />
        }</Field></div>
        <MultiSelect label="信息源" options={sourceChoices} selected={draft.sources} change={(value) => setField("sources", value)}
          loading={sources.isPending} error={sources.error} retry={() => void sources.refetch()} />
        <MultiSelect label="包含标签" options={tagChoices} selected={draft.tags} change={(value) => setField("tags", value)}
          loading={tags.isPending} error={tags.error} retry={() => void tags.refetch()} />
        <Field label="标签组合方式">{(field) => <Select {...field} value={draft.mode}
          options={[{ value: "or", label: "满足任一标签（OR）" }, { value: "and", label: "满足全部标签（AND）" }]}
          onValueChange={(value) => setField("mode", value as typeof draft.mode)} />}</Field>
        <MultiSelect label="排除标签" options={tagChoices} selected={draft.exclude} change={(value) => setField("exclude", value)}
          loading={tags.isPending} error={tags.error} retry={() => void tags.refetch()} />
        <Field label="日期范围">{(field) => <Select {...field} value={draft.preset} options={DATES}
          onValueChange={(value) => { setField("preset", value); setDateError(""); }} />}</Field>
        <Field label="日期字段">{(field) => <Select {...field} value={draft.dateField} options={DATE_FIELDS}
          onValueChange={(value) => setField("dateField", value as typeof draft.dateField)} />}</Field>
        {draft.preset === "custom" && <>
          <Field label="开始日期">{(field) => <Input {...field} type="date" value={draft.start} max="9999-12-31"
            onChange={(event) => { setField("start", event.target.value); setDateError(""); }} />}</Field>
          <Field label="结束日期" error={dateError}>{(field) => <Input {...field} type="date" value={draft.end} max="9999-12-31"
            onChange={(event) => { setField("end", event.target.value); setDateError(""); }} />}</Field>
        </>}
        <Field label="阅读状态">{(field) => <Select {...field} value={draft.read} options={STATES}
          onValueChange={(value) => setField("read", value)} />}</Field>
        <Field label="收藏状态">{(field) => <Select {...field} value={draft.starred} options={STARRED}
          onValueChange={(value) => setField("starred", value)} />}</Field>
        <Field label="最低重要度">{(field) => <Select {...field} value={draft.minimum} options={IMPORTANCE}
          onValueChange={(value) => setField("minimum", value)} />}</Field>
        <Field label="选材状态">{(field) => <Select {...field} value={draft.basket} options={BASKET_FILTERS}
          onValueChange={(value) => setField("basket", value)} />}</Field>
      </div>
      <div className="report-actions">
        <Button type="submit" variant="secondary"><Search aria-hidden="true" />应用筛选</Button>
        <Button variant="ghost" onClick={reset}>重置筛选</Button>
      </div>
    </form>
    <div className="report-toolbar">
      <Select aria-label="筛选结果排序" value={sort} options={SORTS} onValueChange={(value) => {
        setSort(value as ArticleSort); pageTo(1);
      }} />
      {!!eligible.length && <Checkbox label="本页全选" disabled={changing || !basket.query.data}
        checked={selectedIds.length === eligible.length ? true : selectedIds.length ? "indeterminate" : false}
        onCheckedChange={(include) => setChecked(include ? eligible : [])} />}
    </div>
    {selectedIds.length > 0 && <div className="report-toolbar">
      <span className="number">{"本页已选 " + selectedIds.length + " 篇"}</span>
      <Button variant="secondary" disabled={changing || !basket.available}
        onClick={() => basket.change.mutate({ action: "add", ids: selectedIds }, { onSuccess: () => setChecked([]) })}>
        加入选材篮
      </Button>
    </div>}
    {results.isPending && <Skeleton label="正在筛选文章…" />}
    {results.isError && <ReportReadError title="无法加载筛选结果" error={results.error} retry={() => void results.refetch()} />}
    {results.data && <>
      {items.length > 0 ? <ul className="report-results" aria-label="报告筛选结果" aria-busy={results.isFetching}>
        {items.map((article) => {
          const title = article.title_translated || article.title;
          const included = basket.ids.has(article.id);
          return <li key={article.id} data-selected={included || checked.includes(article.id) || undefined}>
            <Checkbox label={"选择 " + title} className="report-result-checkbox"
              checked={included || checked.includes(article.id)} disabled={changing || included || !basket.query.data}
              onCheckedChange={(include) => setChecked((previous) => include
                ? [...previous, article.id] : previous.filter((id) => id !== article.id))} />
            <div>
              <Link to={"/reader?article=" + article.id}>{title}</Link>
              <p className="muted">{article.source_title} · {formatTime(article.published_at ?? article.fetched_at)}</p>
              {article.one_liner && <p>{article.one_liner}</p>}
              {(included || article.tags.length > 0) && <div className="report-actions">
                {included && <Badge>已加入选材篮</Badge>}
                {article.tags.map((tag) => <Badge key={tag.id}>{tag.name}</Badge>)}
              </div>}
            </div>
          </li>;
        })}
      </ul> : <EmptyState icon={Inbox} title={filtered ? "没有匹配的文章" : "暂无文章"}
        description={filtered ? "调整筛选条件可继续选材。" : "订阅的信息源采集完成后，文章会出现在这里。"}
        action={filtered ? <Button variant="secondary" onClick={reset}>清除筛选</Button>
          : page > 1 ? <Button variant="secondary" onClick={() => pageTo(page - 1)}>返回上一页</Button>
          : <Link to="/sources">管理信息源</Link>} />}
      <ReportPagination label="筛选结果分页" unit="篇" page={page} size={size}
        total={results.data.total} hasNext={results.data.has_next} updating={results.isPlaceholderData}
        onPage={pageTo} onSize={(value) => { setSize(value); pageTo(1); }} />
    </>}
  </Card>;
}
