import dayjs from 'dayjs';

/** 把 UTC ISO 8601 时间格式化为本地时间；空值显示占位符。 */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = dayjs(value);
  return parsed.isValid() ? parsed.format('YYYY-MM-DD HH:mm:ss') : value;
}
