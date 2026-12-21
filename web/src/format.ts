export const TYPE_LABEL: Record<string, string> = {
  numeric: "Numbers that moved",
  restatement: "Restatements",
  risk_added: "Risk factors added",
  risk_removed: "Risk factors removed",
  risk_changed: "Risk factors materially changed",
};

export const STATUS_LABEL: Record<string, string> = {
  verified: "verified",
  unverified: "unverified: some claims could not be checked",
  unexplained: "unexplained: no verified explanation found",
  pending: "not explained yet",
};

/** Split CamelCase concept names: "OperatingCashFlow" → "Operating cash flow". */
export function conceptLabel(c: string): string {
  const s = c.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/EPS/, "EPS ");
  return (s.charAt(0) + s.slice(1).toLowerCase()).replace(/^Eps /, "EPS ");
}

export function money(v: string | null, unit: string | null): string {
  if (v === null) return "—";
  const n = Number(v);
  if (unit === "USD/shares") return `$${n.toFixed(2)}`;
  if (unit === "shares") return `${(n / 1e6).toLocaleString("en-US", { maximumFractionDigits: 1 })}M shares`;
  const a = Math.abs(n);
  const sign = n < 0 ? "−" : "";
  if (a >= 1e9) return `${sign}$${(a / 1e9).toLocaleString("en-US", { maximumFractionDigits: 2 })}B`;
  if (a >= 1e6) return `${sign}$${(a / 1e6).toLocaleString("en-US", { maximumFractionDigits: 1 })}M`;
  return `${sign}$${a.toLocaleString("en-US")}`;
}

export function pct(v: string | null): string {
  if (v === null) return "";
  const n = Number(v) * 100;
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(1)}%`;
}
