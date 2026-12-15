export const COMPACT_COUNT_MAX = 99;

export function formatCompactCount(
  count: number | null | undefined,
  max: number = COMPACT_COUNT_MAX,
): string | null {
  if (count === null || count === undefined || !Number.isFinite(count)) {
    return null;
  }
  const normalized = Math.max(0, Math.floor(count));
  return normalized > max ? `${max}+` : String(normalized);
}
