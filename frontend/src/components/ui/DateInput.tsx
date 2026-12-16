import * as PopoverPrimitive from "@radix-ui/react-popover";
import { Calendar, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type FocusEvent,
  type FocusEventHandler,
  type KeyboardEvent,
  type Ref,
} from "react";
import { Button } from "./Button";
import {
  addDaysClamped,
  addMonthsClamped,
  buildCalendarMonth,
  formatIsoDate,
  getTodayIsoDate,
  getTodayIsoDateInTimeZone,
  getWeekdayMon0,
  ISO_DATE_FORMAT_HINT,
  MAX_CALENDAR_YEAR,
  MIN_CALENDAR_YEAR,
  parseIsoDate,
  type IsoDateParts,
  type TodayMode,
} from "./dateValue";

const WEEKDAYS: readonly { short: string; full: string }[] = [
  { short: "一", full: "星期一" },
  { short: "二", full: "星期二" },
  { short: "三", full: "星期三" },
  { short: "四", full: "星期四" },
  { short: "五", full: "星期五" },
  { short: "六", full: "星期六" },
  { short: "日", full: "星期日" },
];

export type DateInputProps = {
  id?: string;
  name?: string;
  value: string;
  onValueChange: (value: string) => void;
  onBlur?: FocusEventHandler<HTMLInputElement>;
  placeholder?: string;
  disabled?: boolean;
  required?: boolean;
  readOnly?: boolean;
  className?: string;
  ref?: Ref<HTMLInputElement>;
  todayMode?: TodayMode;
  today?: string;
  todayTimeZone?: string;
  todayFallback?: string;
  calendarLabel: string;
  "aria-invalid"?: boolean | "true" | "false";
  "aria-describedby"?: string;
  "aria-label"?: string;
};

export function DateInput({
  id,
  name,
  value,
  onValueChange,
  onBlur,
  placeholder = ISO_DATE_FORMAT_HINT,
  disabled = false,
  required,
  readOnly = false,
  className = "",
  ref,
  todayMode = "local",
  today,
  todayTimeZone,
  todayFallback,
  calendarLabel,
  "aria-invalid": ariaInvalid,
  "aria-describedby": ariaDescribedBy,
  "aria-label": ariaLabel,
}: DateInputProps) {
  const headingId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const pendingFocusIsoRef = useRef<string | null>(null);

  const parsedToday = today ? parseIsoDate(today) : null;
  const parsedFallback = todayFallback ? parseIsoDate(todayFallback) : null;

  function resolveTodayIso(): string {
    if (parsedToday) {
      return formatIsoDate(parsedToday.year, parsedToday.month, parsedToday.day);
    }
    if (todayTimeZone) {
      const zonedToday = getTodayIsoDateInTimeZone(todayTimeZone);
      if (zonedToday) return zonedToday;
    }
    if (parsedFallback) {
      return formatIsoDate(parsedFallback.year, parsedFallback.month, parsedFallback.day);
    }
    return getTodayIsoDate(todayMode);
  }

  const todayIso = resolveTodayIso();
  const todayParts = parseIsoDate(todayIso)!;

  const parsedValue = parseIsoDate(value);
  const selectedIso = parsedValue
    ? formatIsoDate(parsedValue.year, parsedValue.month, parsedValue.day)
    : null;

  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState(todayParts.year);
  const [viewMonth, setViewMonth] = useState(todayParts.month);
  const [activeDate, setActiveDate] = useState(todayIso);

  const cells = buildCalendarMonth(viewYear, viewMonth);
  const weeks = Array.from({ length: 6 }, (_, rowIndex) => cells.slice(rowIndex * 7, rowIndex * 7 + 7));
  const rovingIso = cells.some((cell) => !cell.outOfRange && cell.iso === activeDate)
    ? activeDate
    : cells.find((cell) => cell.inCurrentMonth && !cell.outOfRange)?.iso ?? "";

  useEffect(() => {
    if (!open || !pendingFocusIsoRef.current) return;
    const targetIso = pendingFocusIsoRef.current;
    pendingFocusIsoRef.current = null;
    popoverRef.current?.querySelector<HTMLButtonElement>(`button[data-iso="${targetIso}"]`)?.focus();
  }, [open, activeDate, viewYear, viewMonth]);

  function handleOpenChange(nextOpen: boolean) {
    if (nextOpen) {
      if (disabled || readOnly) return;
      const liveToday = resolveTodayIso();
      const initialParts = parsedValue ?? parseIsoDate(liveToday)!;
      const initialIso = formatIsoDate(initialParts.year, initialParts.month, initialParts.day);
      setViewYear(initialParts.year);
      setViewMonth(initialParts.month);
      setActiveDate(initialIso);
      pendingFocusIsoRef.current = null;
    }
    setOpen(nextOpen);
  }

  function handleOpenAutoFocus(event: Event) {
    event.preventDefault();
    const target = popoverRef.current?.querySelector<HTMLButtonElement>(`button[data-iso="${rovingIso}"]`)
      ?? popoverRef.current?.querySelector<HTMLButtonElement>('button.date-picker-day[tabindex="0"]');
    target?.focus();
  }

  function handleInputBlur(event: FocusEvent<HTMLInputElement>) {
    const next = event.relatedTarget as Node | null;
    if (next && (triggerRef.current?.contains(next) || popoverRef.current?.contains(next))) {
      return;
    }
    onBlur?.(event);
  }

  function handleTriggerKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "ArrowDown" && !open && !disabled && !readOnly) {
      event.preventDefault();
      handleOpenChange(true);
    }
  }

  function shiftView(deltaMonths: number) {
    const currentParts = parseIsoDate(activeDate) ?? { year: viewYear, month: viewMonth, day: 1 };
    const nextParts = addMonthsClamped({ year: viewYear, month: viewMonth, day: currentParts.day }, deltaMonths);
    setViewYear(nextParts.year);
    setViewMonth(nextParts.month);
    setActiveDate(formatIsoDate(nextParts.year, nextParts.month, nextParts.day));
  }

  function moveActiveDate(nextParts: IsoDateParts) {
    const nextIso = formatIsoDate(nextParts.year, nextParts.month, nextParts.day);
    if (nextIso === activeDate && nextParts.year === viewYear && nextParts.month === viewMonth) return;
    pendingFocusIsoRef.current = nextIso;
    setActiveDate(nextIso);
    if (nextParts.year !== viewYear || nextParts.month !== viewMonth) {
      setViewYear(nextParts.year);
      setViewMonth(nextParts.month);
    }
  }

  function handleDayKeyDown(cellParts: IsoDateParts, event: KeyboardEvent<HTMLButtonElement>) {
    switch (event.key) {
      case "ArrowLeft":
        event.preventDefault();
        moveActiveDate(addDaysClamped(cellParts, -1));
        break;
      case "ArrowRight":
        event.preventDefault();
        moveActiveDate(addDaysClamped(cellParts, 1));
        break;
      case "ArrowUp":
        event.preventDefault();
        moveActiveDate(addDaysClamped(cellParts, -7));
        break;
      case "ArrowDown":
        event.preventDefault();
        moveActiveDate(addDaysClamped(cellParts, 7));
        break;
      case "Home": {
        event.preventDefault();
        const weekday = getWeekdayMon0(cellParts.year, cellParts.month, cellParts.day);
        moveActiveDate(addDaysClamped(cellParts, -weekday));
        break;
      }
      case "End": {
        event.preventDefault();
        const weekday = getWeekdayMon0(cellParts.year, cellParts.month, cellParts.day);
        moveActiveDate(addDaysClamped(cellParts, 6 - weekday));
        break;
      }
      case "PageUp":
        event.preventDefault();
        moveActiveDate(addMonthsClamped(cellParts, event.shiftKey ? -12 : -1));
        break;
      case "PageDown":
        event.preventDefault();
        moveActiveDate(addMonthsClamped(cellParts, event.shiftKey ? 12 : 1));
        break;
      default:
        break;
    }
  }

  function selectDate(iso: string) {
    onValueChange(iso);
    setOpen(false);
  }

  const atMinYear = viewYear <= MIN_CALENDAR_YEAR;
  const atMinMonth = viewYear <= MIN_CALENDAR_YEAR && viewMonth <= 1;
  const atMaxYear = viewYear >= MAX_CALENDAR_YEAR;
  const atMaxMonth = viewYear >= MAX_CALENDAR_YEAR && viewMonth >= 12;
  const triggerText = `选择${calendarLabel}`;
  const useUtcTodayLabel = !todayTimeZone && todayMode === "utc";
  const todayLabel = useUtcTodayLabel ? "今天（UTC）" : "今天";

  return (
    <PopoverPrimitive.Root modal open={open} onOpenChange={handleOpenChange}>
      <PopoverPrimitive.Anchor asChild>
        <div className={`date-input-wrap${className ? ` ${className}` : ""}`}>
          <input
            ref={ref}
            id={id}
            name={name}
            type="text"
            autoComplete="off"
            spellCheck={false}
            maxLength={32}
            placeholder={placeholder}
            value={value}
            disabled={disabled}
            required={required}
            readOnly={readOnly}
            aria-invalid={ariaInvalid}
            aria-describedby={ariaDescribedBy}
            aria-label={ariaLabel}
            className="control input date-input-control number"
            onChange={(event) => onValueChange(event.target.value)}
            onBlur={handleInputBlur}
          />
          <PopoverPrimitive.Trigger asChild>
            {/* 使用 visually-hidden 提供按钮可访问名称，避免非精确 getByLabel("开始日期") 与 labelable button 的 aria-label 冲突。 */}
            <button
              ref={triggerRef}
              type="button"
              className="date-input-trigger"
              disabled={disabled || readOnly}
              onKeyDown={handleTriggerKeyDown}
            >
              <Calendar aria-hidden="true" />
              <span className="visually-hidden">{triggerText}</span>
            </button>
          </PopoverPrimitive.Trigger>
        </div>
      </PopoverPrimitive.Anchor>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          ref={popoverRef}
          role="dialog"
          aria-label={triggerText}
          align="start"
          sideOffset={4}
          collisionPadding={8}
          className="date-picker-popover"
          onOpenAutoFocus={handleOpenAutoFocus}
        >
          <div className="date-picker-header">
            <button
              type="button"
              className="date-picker-nav"
              aria-label="上一年"
              disabled={atMinYear}
              onClick={() => shiftView(-12)}
            >
              <ChevronsLeft aria-hidden="true" />
            </button>
            <button
              type="button"
              className="date-picker-nav"
              aria-label="上个月"
              disabled={atMinMonth}
              onClick={() => shiftView(-1)}
            >
              <ChevronLeft aria-hidden="true" />
            </button>
            <div id={headingId} className="date-picker-heading number" aria-live="polite">
              {`${viewYear} 年 ${viewMonth} 月`}
            </div>
            <button
              type="button"
              className="date-picker-nav"
              aria-label="下个月"
              disabled={atMaxMonth}
              onClick={() => shiftView(1)}
            >
              <ChevronRight aria-hidden="true" />
            </button>
            <button
              type="button"
              className="date-picker-nav"
              aria-label="下一年"
              disabled={atMaxYear}
              onClick={() => shiftView(12)}
            >
              <ChevronsRight aria-hidden="true" />
            </button>
          </div>
          <table role="grid" className="date-picker-grid" aria-labelledby={headingId}>
            <thead>
              <tr>
                {WEEKDAYS.map((weekday) => (
                  <th key={weekday.short} scope="col">
                    <span aria-hidden="true">{weekday.short}</span>
                    <span className="visually-hidden">{weekday.full}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {weeks.map((week, rowIndex) => (
                <tr key={rowIndex}>
                  {week.map((cell) => {
                    const isSelected = !cell.outOfRange && selectedIso === cell.iso;
                    const isToday = !cell.outOfRange && todayIso === cell.iso;
                    const isRoving = !cell.outOfRange && rovingIso === cell.iso;
                    return (
                      <td
                        key={cell.iso}
                        role="gridcell"
                        aria-selected={isSelected || undefined}
                      >
                        <button
                          type="button"
                          className="date-picker-day number"
                          data-iso={cell.iso}
                          data-outside={!cell.inCurrentMonth || undefined}
                          data-today={isToday || undefined}
                          data-selected={isSelected || undefined}
                          disabled={cell.outOfRange}
                          tabIndex={isRoving ? 0 : -1}
                          aria-current={isToday ? "date" : undefined}
                          aria-pressed={isSelected || undefined}
                          onClick={() => selectDate(cell.iso)}
                          onKeyDown={(event) => handleDayKeyDown(
                            { year: cell.year, month: cell.month, day: cell.day },
                            event,
                          )}
                        >
                          <span className="visually-hidden">{`${cell.year}年${cell.month}月`}</span>
                          {cell.day}
                          <span className="visually-hidden">
                            {`日${isToday ? (useUtcTodayLabel ? "，UTC 今天" : "，今天") : ""}`}
                          </span>
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="date-picker-footer">
            <Button
              type="button"
              variant="ghost"
              size="compact"
              onClick={() => selectDate(resolveTodayIso())}
            >
              {todayLabel}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="compact"
              disabled={value === ""}
              onClick={() => selectDate("")}
            >
              清除
            </Button>
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}
