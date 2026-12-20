import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type PageRef } from "../api";
import { askStream, citedIds, questionForChange, scoped, type AskAnswer, type AskMode } from "../ask";
import { Claims } from "../components/Claims";
import { Explained } from "../components/Explained";
import { Facts } from "../components/Facts";
import { PageView } from "../components/PageView";
import { useAsync } from "../components/useAsync";

const STAGE: Record<string, string> = {
  guard: "Checking the question",
  route: "Planning",
  facts: "Looking up reported values",
  retrieve: "Searching the filings",
  generate: "Drafting",
  verify: "Verifying every number and claim",
};

/** Measured on the locked test split (evals/ABLATION.md, runs 65 and 91). */
const MODES: Record<AskMode, { label: string; note: string }> = {
  plain: {
    label: "Pipeline",
    note: "Fixed steps: plan, look up, search, draft, verify. Test: 73% correct, about 23 s at worst.",
  },
  agent: {
    label: "Agent",
    note: "Chooses its own lookups (up to 8). Test (run 91, 6 lookups): 75% correct, the same within noise; about 25% more cost and 27 s at worst.",
  },
};

function badge(a: AskAnswer): { cls: string; mark: string; label: string } {
  if (a.refused) return { cls: "unexplained", mark: "—", label: "Not answered: outside what TieOut does" };
  if (a.abstained) return { cls: "unexplained", mark: "—", label: "No verified answer found" };
  const warned = a.answer.includes("⚠") || a.claims.some((c) => c.warning);
  if (warned) return { cls: "unverified", mark: "⚠", label: "Some claims could not be verified" };
  if (!a.claims.some((c) => c.status === "verified" || c.status === "corrected"))
    return { cls: "unexplained", mark: "—", label: "Nothing in this answer was checked against a filing" };
  return { cls: "verified", mark: "✓", label: "Every checked claim is verified" };
}

/** Drill-down questions (BRIEF › Chat tab). Single-turn: each question stands alone (ADR 0057). */
export function Chat() {
  const [params] = useSearchParams();
  const changeId = Number(params.get("change")) || null;
  const entities = useAsync(() => api.entities(), []);
  const change = useAsync(() => (changeId ? api.evidence(changeId) : Promise.resolve(null)), [changeId]);
  const [question, setQuestion] = useState("");
  const [company, setCompany] = useState("");
  const [mode, setMode] = useState<AskMode>("plain");
  const [asked, setAsked] = useState<string | null>(null);
  const [stage, setStage] = useState<string | null>(null);
  const [answer, setAnswer] = useState<AskAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [cited, setCited] = useState<{ id: string; page: PageRef } | null>(null);
  const running = useRef<AbortController | null>(null);

  const ctx = change.data;
  useEffect(() => {
    if (!ctx) return;
    setQuestion(questionForChange(ctx));
    setCompany(ctx.entity);
  }, [ctx]);
  useEffect(() => () => running.current?.abort(), []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const q = scoped(question, company);
    if (!q || stage) return;
    const ctl = new AbortController();
    running.current = ctl;
    setAsked(q);
    setAnswer(null);
    setError(null);
    setCited(null);
    setActive(null);
    setStage("guard");
    try {
      setAnswer(await askStream(q, setStage, ctl.signal, mode));
    } catch (err) {
      if (!ctl.signal.aborted) setError((err as Error).message);
    } finally {
      setStage(null);
    }
  };

  const showCite = async (id: string) => {
    setActive(id);
    const c = answer?.citations.find((x) => x.id === id);
    if (!c?.page_id) return setCited(null); // F#/K# ids are marked in the facts table
    try {
      setCited({ id, page: await api.page(c.page_id, c.chunk_id) });
    } catch (err) {
      setError(`Could not open ${id}: ${(err as Error).message}`);
    }
  };

  const ids = citedIds(answer?.answer ?? "");
  const b = answer && badge(answer);
  return (
    <section>
      <h1>Ask the filings</h1>
      <p className="muted">
        Each question is answered on its own, so name the company and the period. Answers cite filing pages, and
        every number is checked.
      </p>
      {change.error && <p className="error">Could not load the change: {change.error}</p>}
      {ctx && (
        <p className="ask-context">
          About a change in <Link to={`/reports/${ctx.new_document.id}`}>{ctx.new_document.title}</Link> ·{" "}
          <Link to={`/changes/${ctx.change.id}`}>see its evidence</Link>
        </p>
      )}
      <form className="ask" onSubmit={submit}>
        <textarea
          aria-label="Question"
          rows={3}
          maxLength={900}
          value={question}
          placeholder="What drove the change in net sales in FY2023?"
          onChange={(e) => setQuestion(e.target.value)}
        />
        <div className="ask-bar">
          <label>
            Company{" "}
            <select value={company} onChange={(e) => setCompany(e.target.value)}>
              <option value="">any</option>
              {entities.data?.map((x) => (
                <option key={x.id}>{x.name}</option>
              ))}
            </select>
          </label>
          <fieldset className="mode">
            <legend className="sr-only">Answer with</legend>
            {(Object.keys(MODES) as AskMode[]).map((m) => (
              <label key={m} title={MODES[m].note}>
                <input
                  type="radio"
                  name="mode"
                  value={m}
                  checked={mode === m}
                  disabled={stage !== null}
                  onChange={() => setMode(m)}
                />{" "}
                {MODES[m].label}
              </label>
            ))}
          </fieldset>
          <button type="submit" disabled={!question.trim() || stage !== null}>
            Ask
          </button>
          <span className="muted" role="status">
            {stage && `${STAGE[stage] ?? "Working"}…`}
          </span>
        </div>
      </form>
      <p className="muted mode-note">{MODES[mode].note}</p>
      {error && <p className="error">{error}</p>}
      {answer && b && (
        <>
          <h2>
            {asked} <span className="muted mode-tag">· {MODES[answer.mode ?? "plain"].label.toLowerCase()}</span>
          </h2>
          <div className="explain">
            <p>
              <span className={`badge badge-${b.cls}`}>{b.mark}</span> <span className="muted">{b.label}</span>
            </p>
            <p className="answer">
              <Explained text={answer.answer} onCite={showCite} active={active} />
            </p>
            <Claims claims={answer.claims} onCite={showCite} />
          </div>
          {cited && (
            <div className="cited">
              <h2>
                Cited excerpt {cited.id}{" "}
                <button type="button" className="link" onClick={() => setCited(null)}>
                  close
                </button>
              </h2>
              <PageView page={cited.page} label={cited.id} />
            </div>
          )}
          <Facts
            facts={answer.facts.filter((f) => ids.has(f.id))}
            calculations={answer.calculations.filter((k) => ids.has(k.id))}
            active={active}
          />
        </>
      )}
    </section>
  );
}
