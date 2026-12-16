export const ISO_DATE_FORMAT_HINT = "YYYY-MM-DD";
export const INVALID_DATE_MESSAGE = "请输入有效日期，格式为 YYYY-MM-DD。";
export const INVALID_RANGE_MESSAGE = "开始日期须早于或等于结束日期。";

export const MIN_CALENDAR_YEAR = 1;
export const MAX_CALENDAR_YEAR = 9999;

export type TodayMode = "local" | "utc";

export type IsoDateParts = {
  year: number;
  month: number;
  day: number;
};

export type CalendarCell = {
  iso: string;
  year: number;
  month: number;
  day: number;
  inCurrentMonth: boolean;
  outOfRange: boolean;
};

export type DateRangeErrors = {
  startError: string;
  endError: string;
};

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

export function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

export function daysInMonth(year: number, month: number): number {
  if (month === 2) return isLeapYear(year) ? 29 : 28;
  if (month === 4 || month === 6 || month === 9 || month === 11) return 30;
  return 31;
}

export function formatIsoDate(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

export function parseIsoDate(raw: string): IsoDateParts | null {
  const trimmed = raw.trim();
  const match = ISO_DATE_RE.exec(trimmed);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (year < MIN_CALENDAR_YEAR || year > MAX_CALENDAR_YEAR) return null;
  if (month < 1 || month > 12) return null;
  if (day < 1 || day > daysInMonth(year, month)) return null;
  return { year, month, day };
}

// 通过 setUTCFullYear 避开 JS 对 0001–0099 两位数年份的 1900 偏移陷阱。
function makeUtcDate(year: number, month: number, day: number): Date {
  const date = new Date(Date.UTC(2000, 0, 1));
  date.setUTCFullYear(year, month - 1, day);
  return date;
}

/** 返回周一为 0、周日为 6 的星期序号。 */
export function getWeekdayMon0(year: number, month: number, day: number): number {
  return (makeUtcDate(year, month, day).getUTCDay() + 6) % 7;
}

const isoDateFormatterCache = new Map<string, Intl.DateTimeFormat>();

export function getTodayIsoDate(mode: TodayMode = "local", now: Date = new Date()): string {
  if (mode === "utc") {
    return formatIsoDate(now.getUTCFullYear(), now.getUTCMonth() + 1, now.getUTCDate());
  }
  return formatIsoDate(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

export function getTodayIsoDateInTimeZone(timeZone: string, now: Date = new Date()): string | null {
  const trimmed = timeZone.trim();
  if (!trimmed) return null;
  let formatter = isoDateFormatterCache.get(trimmed);
  if (!formatter) {
    try {
      formatter = new Intl.DateTimeFormat("en-US", {
        timeZone: trimmed,
        calendar: "gregory",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      });
      isoDateFormatterCache.set(trimmed, formatter);
    } catch {
      return null;
    }
  }
  const parts = formatter.formatToParts(now);
  const year = Number(parts.find((part) => part.type === "year")?.value);
  const month = Number(parts.find((part) => part.type === "month")?.value);
  const day = Number(parts.find((part) => part.type === "day")?.value);
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) {
    return null;
  }
  return formatIsoDate(year, month, day);
}

export function getBrowserTimeZone(): string | null {
  try {
    const resolved = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return resolved || null;
  } catch {
    return null;
  }
}

function canonicalTimeZone(value: string | null | undefined): string | null {
  const trimmed = value?.trim();
  if (!trimmed) return null;
  try {
    const resolved = new Intl.DateTimeFormat("en-US", { timeZone: trimmed }).resolvedOptions().timeZone;
    if (resolved === "Etc/UTC" || resolved === "Etc/GMT" || resolved === "GMT") {
      return "UTC";
    }
    return resolved;
  } catch {
    return null;
  }
}

export function isSameTimeZone(a: string | null | undefined, b: string | null | undefined): boolean {
  const left = canonicalTimeZone(a);
  const right = canonicalTimeZone(b);
  if (!left || !right) return false;
  return left === right;
}

export function addDaysClamped(parts: IsoDateParts, deltaDays: number): IsoDateParts {
  const date = makeUtcDate(parts.year, parts.month, parts.day + deltaDays);
  const year = date.getUTCFullYear();
  if (year < MIN_CALENDAR_YEAR) return { year: MIN_CALENDAR_YEAR, month: 1, day: 1 };
  if (year > MAX_CALENDAR_YEAR) return { year: MAX_CALENDAR_YEAR, month: 12, day: 31 };
  return { year, month: date.getUTCMonth() + 1, day: date.getUTCDate() };
}

export function addMonthsClamped(parts: IsoDateParts, deltaMonths: number): IsoDateParts {
  const minIndex = 0;
  const maxIndex = (MAX_CALENDAR_YEAR - MIN_CALENDAR_YEAR + 1) * 12 - 1;
  const rawIndex = (parts.year - MIN_CALENDAR_YEAR) * 12 + (parts.month - 1) + deltaMonths;
  const clampedIndex = Math.max(minIndex, Math.min(maxIndex, rawIndex));
  const year = MIN_CALENDAR_YEAR + Math.floor(clampedIndex / 12);
  const month = (clampedIndex % 12) + 1;
  const day = Math.min(parts.day, daysInMonth(year, month));
  return { year, month, day };
}

export function buildCalendarMonth(year: number, month: number): CalendarCell[] {
  const lead = getWeekdayMon0(year, month, 1);
  const cells: CalendarCell[] = [];
  for (let index = 0; index < 42; index++) {
    const date = makeUtcDate(year, month, 1 + index - lead);
    const cellYear = date.getUTCFullYear();
    const cellMonth = date.getUTCMonth() + 1;
    const cellDay = date.getUTCDate();
    const outOfRange = cellYear < MIN_CALENDAR_YEAR || cellYear > MAX_CALENDAR_YEAR;
    cells.push({
      iso: formatIsoDate(cellYear, cellMonth, cellDay),
      year: cellYear,
      month: cellMonth,
      day: cellDay,
      inCurrentMonth: !outOfRange && cellYear === year && cellMonth === month,
      outOfRange,
    });
  }
  return cells;
}

export function validateDateInput(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return "";
  return parseIsoDate(trimmed) ? "" : INVALID_DATE_MESSAGE;
}

export function validateDateRange(start: string, end: string): DateRangeErrors {
  const startError = validateDateInput(start);
  const endError = validateDateInput(end);
  if (startError || endError) {
    return { startError, endError };
  }
  const trimmedStart = start.trim();
  const trimmedEnd = end.trim();
  if (trimmedStart && trimmedEnd && trimmedStart > trimmedEnd) {
    return { startError: "", endError: INVALID_RANGE_MESSAGE };
  }
  return { startError: "", endError: "" };
}
