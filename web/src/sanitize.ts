/**
 * Output sanitization for model text (BRIEF.md › Security: exfiltration via rendered output).
 *
 * Model text is never rendered as HTML or markdown. It is split into plain-text segments
 * plus whitelisted tokens: citation ids ([C3], [F1], [K2]) and the ⚠ marker. Markdown
 * images are removed outright and markdown links keep only their text, so nothing in an
 * explanation can make the browser fetch a remote URL. Real links (e.g. a filing's
 * source_url) go through `safeLink`, which allows only sec.gov, the four stage-7 municipal
 * sites (ADR 0064) and the app itself.
 */

export type Segment =
  | { kind: "text"; value: string }
  | { kind: "cite"; value: string }
  | { kind: "warn"; value: string };

const MD_IMAGE = /!\[[^\]]*\]\([^)]*\)/g;
const MD_LINK = /\[([^\]]+)\]\((?:[^)]*)\)/g;
const HTML_TAG = /<\/?[a-z][^>]*>/gi;
const TOKEN = /(\[(?:C|F|K)\d+\]|⚠)/g;
const CITE_LIST = /\[((?:C|F|K)\d+(?:,\s*(?:C|F|K)\d+)+)\]/g; // "[F1, F2]" → "[F1][F2]"
const CITE = /^\[(?:C|F|K)\d+\]$/;

export const ALLOWED_HOSTS = [
  "sec.gov",
  // stage-7 municipalities (ADR 0064): statements and budget books
  "burlington.ca",
  "oakville.ca",
  "stcatharines.ca",
  "niagarafalls.ca",
];

export function cleanText(text: string): string {
  return text
    .replace(MD_IMAGE, "")
    .replace(MD_LINK, (_m, label: string) => (CITE.test(`[${label}]`) ? `[${label}]` : label))
    .replace(HTML_TAG, "")
    .replace(CITE_LIST, (_m, ids: string) => ids.split(/,\s*/).map((i) => `[${i}]`).join(""))
    .replace(/\*\*/g, ""); // bold markers: the text is shown plain
}

export function segments(text: string | null | undefined): Segment[] {
  if (!text) return [];
  const out: Segment[] = [];
  for (const part of cleanText(text).split(TOKEN)) {
    if (!part) continue;
    if (part === "⚠") out.push({ kind: "warn", value: part });
    else if (CITE.test(part)) out.push({ kind: "cite", value: part.slice(1, -1) });
    else out.push({ kind: "text", value: part });
  }
  return out;
}

/** The URL if it is https on an allowlisted host (or same-origin relative), else null. */
export function safeLink(url: string | null | undefined, origin = "http://localhost"): string | null {
  if (!url) return null;
  let u: URL;
  try {
    u = new URL(url, origin);
  } catch {
    return null;
  }
  if (u.origin === new URL(origin).origin && url.startsWith("/")) return u.pathname + u.search;
  if (u.protocol !== "https:") return null;
  const host = u.hostname.toLowerCase();
  return ALLOWED_HOSTS.some((h) => host === h || host.endsWith(`.${h}`)) ? u.toString() : null;
}
