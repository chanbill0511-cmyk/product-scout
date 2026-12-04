/** Render an instant in the viewer's local calendar day. */
export function displayDate(value?: string | null): string {
  if (!value) return "日期未知";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString("zh-CN");
}
