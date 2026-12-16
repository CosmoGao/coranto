import * as Popover from "@radix-ui/react-popover";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, Inbox, Search, SlidersHorizontal } from "lucide-react";
import { useId, useRef, useState, type FocusEvent, type FormEvent } from "react";
import { Link } from "react-router";
import type { User } from "../../api/accounts";
import { errorMessage } from "../../api/client";
import { listQuery, readerSourcesQuery, tagOptions, tagQuery, type ArticleFilters, type ArticleSort } from "../../api/reader";
import { formatTime } from "../../api/sources";
import { Button } from "../../components/ui/Button";
import { Checkbox, DateInput, Field, Input, Select } from "../../components/ui/Fields";
import { Badge, Card, EmptyState, Skeleton } from "../../components/ui/Surfaces";
import { INVALID_RANGE_MESSAGE, validateDateInput, validateDateRange } from "../../components/ui/dateValue";
import { useBasket } from "./Basket";
import { ReportPagination, ReportReadError } from "./ReportControls";

const DATES = [
  { value: "all", label: "不限日期" },
  { value: "24h", label: "近 24 小时" },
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

type FilterDraft = typeof DEFAULTS;
const EMPTY_DATE_ERRORS = { start: "", end: "" };

function BoolSelection(value: string) {
  return value === "any" || value === "all" ? undefined : value === "true";
}

function selectDate(preset: string, start: string, end: string) {
  if (preset === "all") return {};
  if (preset === "24h") {
    const now = new Date();
    const first = new Date(now.getTime() - 24 * 60 * 60 * 1000);
    return {
      date_from: first.toISOString(),
      date_to: now.toISOString(),
    };
  }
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

function toArticleFilters(state: FilterDraft): ArticleFilters {
  return {
    q: state.q.trim() || undefined,
    source_id: state.sources.length ? state.sources : undefined,
    tag_ids: state.tags.length ? state.tags : undefined,
    tag_mode: state.tags.length ? state.mode : undefined,
    exclude_tag_ids: state.exclude.length ? state.exclude : undefined,
    date_field: state.preset === "all" ? undefined : state.dateField,
    ...selectDate(state.preset, state.start, state.end),
    is_read: BoolSelection(state.read),
    is_starred: BoolSelection(state.starred),
    min_importance: state.minimum === "all" ? undefined : Number(state.minimum),
    in_basket: BoolSelection(state.basket),
  };
}

export function countAdvancedFilters(filters: ArticleFilters): number {
  let count = 0;
  if (Array.isArray(filters.source_id) ? filters.source_id.length > 0 : Boolean(filters.source_id)) count += 1;
  const hasTags = Array.isArray(filters.tag_ids) ? filters.tag_ids.length > 0 : Boolean(filters.tag_ids);
  if (hasTags) count += 1;
  if (hasTags && filters.tag_mode === "and") count += 1;
  if (filters.exclude_tag_ids && filters.exclude_tag_ids.length > 0) count += 1;
  const hasDate = Boolean(filters.date_from || filters.date_to);
  if (hasDate) count += 1;
  if (hasDate && filters.date_field && filters.date_field !== "published_at") count += 1;
  if (filters.is_read !== undefined && filters.is_read !== "") count += 1;
  if (filters.is_starred !== undefined && filters.is_starred !== "") count += 1;
  if (filters.min_importance !== undefined) count += 1;
  if (filters.in_basket !== undefined) count += 1;
  return count;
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
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [dateErrors, setDateErrors] = useState(EMPTY_DATE_ERRORS);
  const [checked, setChecked] = useState<string[]>([]);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [sort, setSort] = useState<ArticleSort>("published_desc");
  const searchId = useId();
  const advancedPanelId = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const startDateRef = useRef<HTMLInputElement>(null);
  const endDateRef = useRef<HTMLInputElement>(null);
  const resetButtonRef = useRef<HTMLButtonElement>(null);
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
  const activeAdvancedCount = countAdvancedFilters(filters);

  function setField<K extends keyof FilterDraft>(name: K, value: FilterDraft[K]) {
    setDraft((current) => ({ ...current, [name]: value }));
  }
  function clearDateErrorsFor(side: "start" | "end") {
    setDateErrors((current) => ({
      start: side === "start" ? "" : current.start,
      end: side === "end" || current.end === INVALID_RANGE_MESSAGE ? "" : current.end,
    }));
  }
  function handleDateBlur(side: "start" | "end", event: FocusEvent<HTMLInputElement>) {
    const nextTarget = event.relatedTarget as Node | null;
    // 点击本表单重置或提交按钮时跳过失焦校验，避免报错行撑开导致点击落空，由重置/提交统一处理。
    if (
      nextTarget
      && (resetButtonRef.current?.contains(nextTarget)
        || (nextTarget instanceof Element
          && Boolean(nextTarget.closest('button[type="submit"]'))
          && Boolean(formRef.current?.contains(nextTarget))))
    ) {
      return;
    }
    const raw = draft[side];
    const error = validateDateInput(raw);
    if (!error) {
      const trimmed = raw.trim();
      if (trimmed !== raw) setField(side, trimmed);
      setDateErrors((current) => {
        if (side === "start") return current.start ? { ...current, start: "" } : current;
        if (current.end === INVALID_RANGE_MESSAGE) {
          const startTrimmed = draft.start.trim();
          if (startTrimmed && trimmed && startTrimmed > trimmed) return current;
        }
        return current.end ? { ...current, end: "" } : current;
      });
      return;
    }
    setDateErrors((current) => ({ ...current, [side]: error }));
  }
  function pageTo(value: number) {
    setPage(value);
    setChecked([]);
  }
  function applyDraft(nextDraft: FilterDraft) {
    if (nextDraft.preset === "custom") {
      const { startError, endError } = validateDateRange(nextDraft.start, nextDraft.end);
      if (startError || endError) {
        const targetRef = startError ? startDateRef : endDateRef;
        setDateErrors({ start: startError, end: endError });
        if (advancedOpen) {
          targetRef.current?.focus();
        } else {
          setAdvancedOpen(true);
          requestAnimationFrame(() => targetRef.current?.focus());
        }
        return;
      }
    }
    const normalizedDraft = nextDraft.preset === "custom"
      ? { ...nextDraft, start: nextDraft.start.trim(), end: nextDraft.end.trim() }
      : nextDraft;
    setDateErrors(EMPTY_DATE_ERRORS);
    setDraft(normalizedDraft);
    setFilters(toArticleFilters(normalizedDraft));
    pageTo(1);
  }
  function apply(event: FormEvent) {
    event.preventDefault();
    applyDraft(draft);
  }
  function toggleQuick(patch: Partial<FilterDraft>) {
    applyDraft({ ...draft, ...patch });
  }
  function reset() {
    setDraft(DEFAULTS);
    setDateErrors(EMPTY_DATE_ERRORS);
    setFilters({});
    setSort("published_desc");
    pageTo(1);
  }

  return <Card className="report-block" aria-labelledby="report-selection-title">
    <h2 id="report-selection-title">筛选文章</h2>
    <form ref={formRef} className="report-filters" role="search" aria-label="报告文章筛选" onSubmit={apply}>
      <div className="report-search-row">
        <label htmlFor={searchId} className="visually-hidden">关键词</label>
        <Input id={searchId} value={draft.q} maxLength={255} onChange={(event) => setField("q", event.target.value)}
          placeholder="搜索标题、译文、摘要或正文" />
        <Button type="submit" variant="secondary"><Search aria-hidden="true" />搜索</Button>
      </div>
      <div className="report-quick-filters" role="group" aria-label="快捷筛选">
        <Button type="button" variant="secondary" size="compact" className="report-filter-chip"
          aria-pressed={draft.preset === "24h"}
          onClick={() => toggleQuick({ preset: draft.preset === "24h" ? "all" : "24h" })}>
          近 24 小时
        </Button>
        <Button type="button" variant="secondary" size="compact" className="report-filter-chip"
          aria-pressed={draft.preset === "week"}
          onClick={() => toggleQuick({ preset: draft.preset === "week" ? "all" : "week" })}>
          最近 7 天
        </Button>
        <Button type="button" variant="secondary" size="compact" className="report-filter-chip"
          aria-pressed={draft.minimum === "4"}
          onClick={() => toggleQuick({ minimum: draft.minimum === "4" ? "all" : "4" })}>
          高重要度 ≥4
        </Button>
        <Button type="button" variant="secondary" size="compact" className="report-filter-chip"
          aria-pressed={draft.read === "false"}
          onClick={() => toggleQuick({ read: draft.read === "false" ? "any" : "false" })}>
          仅未读
        </Button>
        <Button type="button" variant="secondary" size="compact" className="report-advanced-toggle"
          data-has-filters={activeAdvancedCount > 0 || undefined}
          aria-expanded={advancedOpen} aria-controls={advancedPanelId}
          onClick={() => setAdvancedOpen((open) => !open)}>
          <SlidersHorizontal aria-hidden="true" />
          {activeAdvancedCount > 0 ? <>高级筛选 <span className="number">({activeAdvancedCount})</span></> : "高级筛选"}
          <ChevronDown aria-hidden="true" className={`report-chevron${advancedOpen ? " report-chevron-open" : ""}`} />
        </Button>
        {filtered && !advancedOpen && <Button type="button" variant="ghost" size="compact" onClick={reset}>重置筛选</Button>}
      </div>
      <div id={advancedPanelId} className="report-advanced-panel" hidden={!advancedOpen}>
        {advancedOpen && <>
          <div className="report-filter-grid">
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
              onValueChange={(value) => { setField("preset", value); setDateErrors(EMPTY_DATE_ERRORS); }} />}</Field>
            <Field label="日期字段">{(field) => <Select {...field} value={draft.dateField} options={DATE_FIELDS}
              onValueChange={(value) => setField("dateField", value as typeof draft.dateField)} />}</Field>
            {draft.preset === "custom" && <>
              <Field label="开始日期" error={dateErrors.start || undefined}>{(field) => (
                <DateInput
                  {...field}
                  ref={startDateRef}
                  todayMode="local"
                  calendarLabel="开始日期"
                  value={draft.start}
                  onValueChange={(value) => {
                    setField("start", value);
                    clearDateErrorsFor("start");
                  }}
                  onBlur={(event) => handleDateBlur("start", event)}
                />
              )}</Field>
              <Field label="结束日期" error={dateErrors.end || undefined}>{(field) => (
                <DateInput
                  {...field}
                  ref={endDateRef}
                  todayMode="local"
                  calendarLabel="结束日期"
                  value={draft.end}
                  onValueChange={(value) => {
                    setField("end", value);
                    clearDateErrorsFor("end");
                  }}
                  onBlur={(event) => handleDateBlur("end", event)}
                />
              )}</Field>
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
            <Button ref={resetButtonRef} type="button" variant="ghost" onClick={reset}>重置筛选</Button>
          </div>
        </>}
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
            <div className="report-result-body">
              <Link className="report-result-title" to={"/reader?article=" + article.id}>{title}</Link>
              <p className="muted report-result-meta">{article.source_title} · {formatTime(article.published_at ?? article.fetched_at)}</p>
              {article.one_liner && <p className="report-result-summary">{article.one_liner}</p>}
              {(included || article.tags.length > 0) && <div className="report-actions report-result-badges">
                {included && <Badge tone="info">已加入选材篮</Badge>}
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
