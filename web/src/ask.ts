/** Chat tab logic without React: the /ask stream, and questions pre-filled from a change. */
import type { Claim, Evidence } from "./api";
import { conceptLabel } from "./format";
import { segments } from "./sanitize";

export interface AskCitation {
  id: string;
  document: string;
  page: number; // 0-based
  chunk_id: number | null;
  page_id?: number;
}

export type AskMode = "plain" | "agent";

export interface AskAnswer {
  mode?: AskMode;
  answer: string;
  claims: Claim[];
  citations: AskCitation[];
  facts: Evidence["facts"];
  calculations: Evidence["calculations"];
  abstained: boolean;
  refused: boolean;
  cached: boolean;
}

export interface SseEvent {
  event: string;
  data: unknown;
}

/** Complete events in `buffer`, and the unfinished tail to keep for the next chunk. */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SseEvent[] = [];
  for (const b of blocks) {
    let event = "message";
    let data = "";
    for (const line of b.split("\n")) {
      if (line.startsWith("event: ")) event = line.slice(7);
      else if (line.startsWith("data: ")) data += line.slice(6);
    }
    if (data) events.push({ event, data: JSON.parse(data) });
  }
  return { events, rest };
}

/** Ask one question. Only stage names arrive before the verified answer (ADR 0052). */
export async function askStream(
  question: string,
  onStage: (stage: string) => void,
  signal?: AbortSignal,
  mode: AskMode = "plain",
): Promise<AskAnswer> {
  const r = await fetch("/api/ask", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify({ question, mode }),
    signal,
  });
  if (r.status === 429) throw new Error("Too many questions. Wait a moment and try again.");
  if (r.status === 413) throw new Error("That question is too long.");
  if (!r.ok || !r.body) throw new Error(`The question could not be sent (${r.status}).`);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const parsed = parseSse(buffer + value);
    buffer = parsed.rest;
    for (const e of parsed.events) {
      if (e.event === "progress") onStage((e.data as { stage: string }).stage);
      else if (e.event === "answer") return e.data as AskAnswer;
      else if (e.event === "error") throw new Error("Something went wrong while answering.");
    }
  }
  throw new Error("The connection closed before an answer arrived.");
}

/** The question a change line opens the chat with: company, periods and change filled in. */
export function questionForChange(ev: Pick<Evidence, "change" | "entity" | "old_document" | "new_document">): string {
  const c = ev.change;
  const now = ev.new_document.fiscal_period ?? "the latest period";
  const before = ev.old_document?.fiscal_period ?? "the prior period";
  const what = conceptLabel(c.concept_or_item).replace(/^[A-Z](?=[a-z])/, (x) => x.toLowerCase());
  if (c.change_type === "numeric") return `Why did ${ev.entity}'s ${what} change from ${before} to ${now}?`;
  if (c.change_type === "restatement")
    return `Why was ${ev.entity}'s ${before} ${what} restated in the ${now} filing?`;
  const title = c.concept_or_item.length > 200 ? `${c.concept_or_item.slice(0, 200)}…` : c.concept_or_item;
  const period = c.change_type === "risk_removed" ? before : now;
  return `What does ${ev.entity}'s ${period} filing say about this risk: "${title}"?`;
}

/** Names the chosen company in the question, so the filters and the cache see it. */
export function scoped(question: string, company: string): string {
  const q = question.trim();
  return !company || q.toLowerCase().includes(company.toLowerCase()) ? q : `${company}: ${q}`;
}

/** Ids the answer text really cites; the rest of the evidence is not listed. */
export function citedIds(text: string): Set<string> {
  return new Set(segments(text).flatMap((s) => (s.kind === "cite" ? [s.value] : [])));
}
