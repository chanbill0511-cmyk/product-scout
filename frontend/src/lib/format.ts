/**
 * v4.9: 统一利润率格式化工具
 *
 * 后端已统一提供 profit_margin_pct 字段（百分比数值，如 33.1 = 33.1%）。
 * 前端所有页面必须使用此工具函数，不允许各自猜乘不乘 100。
 */

/**
 * 格式化利润率百分比数值为显示字符串
 * @param pct - 百分比数值，如 33.1 表示 33.1%
 * @param fallback - 空值时的占位文本，默认 "—"
 * @returns 格式化后的字符串，如 "33.1%"
 */
export function formatProfitMarginPct(
  pct: number | null | undefined,
  fallback: string = "—",
): string {
  if (pct == null || isNaN(pct)) return fallback;
  return `${pct.toFixed(1)}%`;
}

/**
 * 从对象中安全提取利润率百分比
 * 优先使用 profit_margin_pct，回退到 profit_margin（乘以 100 转换）
 * @param obj - 包含利润率字段的对象
 * @returns 百分比数值，或 null
 */
export function extractProfitMarginPct(
  obj: Record<string, unknown> | null | undefined,
): number | null {
  if (!obj) return null;
  // 优先使用显式百分比字段
  if (typeof obj.profit_margin_pct === "number") {
    return obj.profit_margin_pct;
  }
  // 回退：profit_margin 可能是 ratio（0.33）或 pct（33.1）
  if (typeof obj.profit_margin === "number") {
    const val = obj.profit_margin;
    // 启发式判断：如果 > 5，大概率已经是百分比；否则是 ratio
    if (val > 5) return val;
    return val * 100;
  }
  return null;
}