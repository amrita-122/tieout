// Types mirror the FastAPI response models in src/tieout/api/app.py.

export interface Filing {
  id: number;
  title: string;
  doc_type: string;
  fiscal_period: string | null;
  period_end: string | null;
  filed_date: string | null;
  status: string;
  source_url: string | null;
  changes: number;
  has_report: boolean;
}

export interface Entity {
  id: number;
  name: string;
  ticker: string | null;
  entity_type: string;
  n_filings: number;
  latest_filing: Filing | null;
  flagged_changes: number;
}

export interface ChangeLine {
  id: number;
  change_type: string;
  concept_or_item: string;
  old_value: string | null;
  new_value: string | null;
  pct_change: string | null;
  unit: string | null;
  status: string;
  badge: string;
  explanation: string | null;
  new_doc_id: number;
  old_doc_id: number | null;
}

export interface Report {
  document: Filing;
  previous: Filing | null;
  entity: string;
  changes: ChangeLine[];
}

export interface Box {
  page_no: number;
  l: number;
  t: number;
  r: number;
  b: number;
}

export interface PageRef {
  page_id: number;
  document: string;
  page_no: number;
  width: number;
  height: number;
  image_url: string;
  boxes: Box[];
}

export interface Citation {
  id: string;
  document: string;
  page: number;
  page_id: number | null;
  boxes: Box[];
}

export interface Claim {
  text: string;
  kind: string;
  status: string;
  warning: boolean;
  checked_against: string[];
  corrected_text: string | null;
  note: string | null;
}

export interface Evidence {
  change: ChangeLine;
  entity: string;
  old_document: Filing | null;
  new_document: Filing;
  old_page: PageRef | null;
  new_page: PageRef | null;
  explanation: string | null;
  citations: Citation[];
  claims: Claim[];
  facts: { id: string; concept: string; period: string; value: string; unit: string; tag: string; accession_no: string }[];
  calculations: { id: string; formula: string; result: string }[];
  detail: Record<string, unknown>;
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(`/api${path}`);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText} for ${path}`);
  return (await r.json()) as T;
}

export interface SessionInfo {
  role: string;
  roles: string[];
  switching: boolean;
}

async function setRole(role: string): Promise<{ role: string }> {
  const r = await fetch("/api/session/role", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role }),
  });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText} switching role`);
  return (await r.json()) as { role: string };
}

export interface MetricsSnapshot {
  requests: Record<string, number>;
  latency_p50_s: Record<string, number | null>;
  latency_p95_s: Record<string, number | null>;
  ask: {
    total: number;
    answered: number;
    abstained: number;
    refused: number;
    budget_stopped: number;
    errors: number;
    abstention_rate: number | null;
    refusal_rate: number | null;
    cache_hit_rate: number | null;
    cost_usd_total: number;
    cost_usd_per_question: number | null;
    latency_p50_s: number | null;
    latency_p95_s: number | null;
  };
}

export type LabelSheetName = "numeric" | "risk" | "narrative";
export type LabelRow = Record<string, string> & { _i: string; _done: string };
export interface LabelSheet {
  columns: string[];
  editable: string[];
  rows: LabelRow[];
}

async function saveLabel(
  sheet: LabelSheetName,
  i: number,
  values: Record<string, string>,
): Promise<LabelRow> {
  const r = await fetch(`/api/label/${sheet}/${i}`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ values }),
  });
  if (!r.ok) {
    const d = (await r.json().catch(() => ({}))) as { detail?: string };
    throw new Error(d.detail ?? `save failed: ${r.status}`);
  }
  return (await r.json()) as LabelRow;
}

export const api = {
  labelSheet: (sheet: LabelSheetName) => get<LabelSheet>(`/label/${sheet}`),
  saveLabel,
  labelPage: (title: string, page: number) =>
    get<{ page_id: number; image_url: string }>(
      `/label/page/${encodeURIComponent(title)}/${page}`,
    ),
  metrics: () => get<MetricsSnapshot>("/metrics"),
  session: () => get<SessionInfo>("/session"),
  setRole,
  entities: () => get<Entity[]>("/entities"),
  documents: (entityId: number) => get<Filing[]>(`/entities/${entityId}/documents`),
  report: (docId: number) => get<Report>(`/documents/${docId}/changes`),
  evidence: (changeId: number) => get<Evidence>(`/changes/${changeId}/evidence`),
  page: (pageId: number, chunkId?: number | null) =>
    get<PageRef & { text: string }>(`/pages/${pageId}${chunkId ? `?chunk_id=${chunkId}` : ""}`),
  image: (url: string) => `/api${url}`,
};
