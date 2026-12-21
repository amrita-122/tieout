import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type LabelRow, type LabelSheetName } from "../api";

/** Local labelling page for the eval sheets: the stage-4 change sheets
 * (evals/changes/README.md) and the stage-7 municipal narrative drafts (ADR 0063).
 * Saves straight into the CSVs. Shows no system output, so it can't bias the labels. */
export function Label() {
  const [sheet, setSheet] = useState<LabelSheetName>("numeric");
  const [rows, setRows] = useState<LabelRow[] | null>(null);
  const [loaded, setLoaded] = useState<LabelSheetName | null>(null);
  const [idx, setIdx] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setRows(null);
    setLoaded(null);
    api.labelSheet(sheet).then(
      (s) => {
        setRows(s.rows);
        setLoaded(sheet);
        const first = s.rows.findIndex((r) => r._done !== "True");
        setIdx(first < 0 ? 0 : first);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [sheet]);

  const save = useCallback(
    async (values: Record<string, string>) => {
      if (!rows) return;
      try {
        const r = await api.saveLabel(sheet, idx, values);
        setRows((old) => old && old.map((x, i) => (i === idx ? r : x)));
        setError(null);
      } catch (e) {
        setError((e as Error).message);
      }
    },
    [rows, sheet, idx],
  );

  const nDone = rows ? rows.filter((r) => r._done === "True").length : 0;
  const go = useCallback(
    (d: number) => rows && setIdx((i) => Math.min(rows.length - 1, Math.max(0, i + d))),
    [rows],
  );
  const nextOpen = useCallback(() => {
    if (!rows) return;
    for (let k = 1; k <= rows.length; k++) {
      const j = (idx + k) % rows.length;
      if (rows[j]._done !== "True") return setIdx(j);
    }
  }, [rows, idx]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (["INPUT", "TEXTAREA"].includes((e.target as HTMLElement).tagName)) return;
      if (e.key === "ArrowRight") go(1);
      else if (e.key === "ArrowLeft") go(-1);
      else if (e.key === "u") nextOpen();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, nextOpen]);

  if (error && !rows) return <p className="error">{error} (start the API with LABEL_UI=true)</p>;
  // rows belong to the sheet that loaded them: never draw one sheet's row with the other's view
  if (!rows || loaded !== sheet) return <p className="muted">Loading…</p>;
  const row = rows[idx];

  return (
    <>
      <h1>{sheet === "narrative" ? "Review the municipal narrative questions" : "Label the change eval set"}</h1>
      <p className="muted">
        Instructions: <code>evals/changes/README.md</code>. Every click saves to the CSV.
        Keys: ← → move, <kbd>u</kbd> next unlabelled
        {sheet === "numeric" ? (
          <>
            , <kbd>o</kbd> ok, <kbd>n</kbd> n/a (for the selected value)
          </>
        ) : null}
        .
      </p>
      <div className="label-bar">
        <button className={sheet === "numeric" ? "on" : ""} onClick={() => setSheet("numeric")}>
          Numbers
        </button>
        <button className={sheet === "risk" ? "on" : ""} onClick={() => setSheet("risk")}>
          Risk factors
        </button>
        <button className={sheet === "narrative" ? "on" : ""} onClick={() => setSheet("narrative")}>
          Municipal narrative
        </button>
        <span className="spacer" />
        <strong>
          {nDone} / {rows.length} done
        </strong>
        <button onClick={() => go(-1)}>← prev</button>
        <span className="muted">
          row {idx + 1}
        </span>
        <button onClick={() => go(1)}>next →</button>
        <button onClick={nextOpen}>next unlabelled</button>
      </div>
      {error ? <p className="error">{error}</p> : null}
      <p>
        {sheet === "narrative" ? (
          <>
            <span className="muted">{row.id} · </span>
            <strong>{row.entity}</strong>
          </>
        ) : (
          <>
            <span className="muted">{row.split} · </span>
            <strong>{row.pair.replace("__vs__", "  vs  ")}</strong>
          </>
        )}
        {row._done === "True" ? <span className="badge ok"> ✓ done</span> : null}
      </p>
      {sheet === "numeric" ? (
        <NumericRow key={`n${idx}`} row={row} save={save} />
      ) : sheet === "risk" ? (
        <RiskRow key={`r${idx}`} row={row} save={save} />
      ) : (
        <NarrativeRow key={`q${idx}`} row={row} save={save} />
      )}
    </>
  );
}

const VALUES = [
  ["new_current", "New filing, its own year", 0, "new_period_end"],
  ["new_prior", "New filing, prior-year column", 0, "old_period_end"],
  ["old_current", "Old filing, its own year", 1, "old_period_end"],
] as const;

function scaleText(s: string) {
  return s === "1000000" ? "in millions" : s === "1000" ? "in thousands" : "as shown";
}

function NumericRow({ row, save }: { row: LabelRow; save: (v: Record<string, string>) => void }) {
  const titles = row.pair.split("__vs__");
  const firstOpen = VALUES.findIndex(([k]) => !row[`check_${k}`]);
  const [active, setActive] = useState(firstOpen < 0 ? 0 : firstOpen);
  const [k, label, side, period] = VALUES[active];

  const set = useCallback(
    (which: string, v: string) => {
      save({ [`check_${which}`]: v });
      const next = VALUES.findIndex(([kk], i) => i > active && !row[`check_${kk}`]);
      if (next >= 0) setActive(next);
    },
    [save, active, row],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (["INPUT", "TEXTAREA"].includes((e.target as HTMLElement).tagName)) return;
      if (e.key === "o") set(k, "ok");
      else if (e.key === "n") set(k, "na");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [set, k]);

  return (
    <div className="label-grid">
      <div>
        <h2>
          {row.concept} <span className="muted">({row.unit}, {scaleText(row.scale)})</span>
        </h2>
        {VALUES.map(([key, text, s, per], i) => {
          const cur = row[`check_${key}`];
          return (
            <div
              key={key}
              className={`label-value ${i === active ? "active" : ""}`}
              onClick={() => setActive(i)}
            >
              <div className="muted">
                {text} · period ending {row[per]} · {titles[s]} p. {row[`${key}_pdf_page`] || "–"}
              </div>
              <div className="tile-value">{row[`xbrl_${key}`] || <em>no XBRL value</em>}</div>
              <Units value={row[`xbrl_${key}`]} scale={row.scale} />
              <div className="label-actions">
                <button className={cur === "ok" ? "on" : ""} onClick={() => set(key, "ok")}>
                  ok
                </button>
                <button className={cur === "na" ? "on" : ""} onClick={() => set(key, "na")}>
                  n/a
                </button>
                <NumberInput
                  value={cur && cur !== "ok" && cur !== "na" ? cur : ""}
                  onSave={(v) => set(key, v)}
                />
                {cur ? <span className="muted">saved: {cur}</span> : null}
              </div>
            </div>
          );
        })}
        <label className="muted">
          note{" "}
          <input
            defaultValue={row.note}
            onBlur={(e) => e.target.value !== row.note && save({ note: e.target.value })}
            style={{ width: "100%" }}
          />
        </label>
      </div>
      <div>
        <p className="muted">
          {label} ({row[period]}): {titles[side]}, PDF page {row[`${k}_pdf_page`] || "–"}
        </p>
        <PageImg title={titles[side]} page={row[`${k}_pdf_page`]} />
      </div>
    </div>
  );
}

function NumberInput({ value, onSave }: { value: string; onSave: (v: string) => void }) {
  const [v, setV] = useState(value);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (v.trim()) onSave(v.trim());
      }}
    >
      <input
        placeholder="different value…"
        value={v}
        onChange={(e) => setV(e.target.value)}
        size={14}
      />
    </form>
  );
}

function RiskRow({ row, save }: { row: LabelRow; save: (v: Record<string, string>) => void }) {
  const titles = row.pair.split("__vs__");
  const [partner, setPartner] = useState(
    row.gold_partner.startsWith("old:") || row.gold_partner.startsWith("new:")
      ? row.gold_partner
      : "",
  );
  const g = row.gold_partner;
  const paired =
    g.startsWith("old:") || g.startsWith("new:") || (g === "ok" && !!row.old_idx && !!row.new_idx);
  return (
    <>
      <p>
        Proposed: <strong>{row.proposed}</strong>
        {row.score ? <span className="muted"> · match score {row.score}</span> : null}
      </p>
      <div className="label-actions">
        <span>Partner:</span>
        <button className={g === "ok" ? "on" : ""} onClick={() => save({ gold_partner: "ok" })}>
          ok (proposal right)
        </button>
        <button className={g === "none" ? "on" : ""} onClick={() => save({ gold_partner: "none" })}>
          none (not the same risk)
        </button>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (partner.trim()) save({ gold_partner: partner.trim() });
          }}
        >
          <input
            placeholder="old:<idx> or new:<idx>"
            value={partner}
            onChange={(e) => setPartner(e.target.value)}
            size={18}
          />
        </form>
      </div>
      <div className="label-actions">
        <span className={paired ? "" : "muted"}>Change:</span>
        {(["unchanged", "minor", "material"] as const).map((c) => (
          <button
            key={c}
            disabled={!paired}
            className={row.gold_change === c ? "on" : ""}
            onClick={() => save({ gold_change: c })}
          >
            {c}
          </button>
        ))}
        {!paired ? <span className="muted">only when the item has a partner</span> : null}
      </div>
      <div className="label-grid even">
        <div>
          <h2>
            Old #{row.old_idx || "–"}: {row.old_title || <em>none</em>}
          </h2>
          <p className="muted">
            {titles[1]}, PDF page {row.old_pdf_page || "–"}
          </p>
          <PageImg title={titles[1]} page={row.old_pdf_page} />
        </div>
        <div>
          <h2>
            New #{row.new_idx || "–"}: {row.new_title || <em>none</em>}
          </h2>
          <p className="muted">
            {titles[0]}, PDF page {row.new_pdf_page || "–"}
          </p>
          <PageImg title={titles[0]} page={row.new_pdf_page} />
        </div>
      </div>
    </>
  );
}

/** One drafted question: approve it, reject it, or edit it (fill only what changes). */
function NarrativeRow({ row, save }: { row: LabelRow; save: (v: Record<string, string>) => void }) {
  const d = row.decision;
  const page = row.page_final || row.pdf_page;
  return (
    <div className="label-grid">
      <div>
        <p className="muted">Question (draft)</p>
        <h2>{row.question}</h2>
        <p className="muted">Gold answer (draft)</p>
        <p>{row.draft_answer}</p>
        <p className="muted">
          Evidence: {row.doc_title}, PDF page {row.pdf_page}
          {row.page_final ? ` → your page ${row.page_final}` : ""}
          {row.more_pages ? ` · also ${row.more_pages.replaceAll(";", ", ")} (not shown)` : ""}
        </p>
        <div className="label-actions">
          {(["approve", "edit", "reject"] as const).map((c) => (
            <button key={c} className={d === c ? "on" : ""} onClick={() => save({ decision: c })}>
              {c}
            </button>
          ))}
        </div>
        {d === "edit" ? (
          <>
            <p className="muted">Fill only what changes; blank keeps the draft. Saved on leaving a box.</p>
            <EditField label="question" field="question_final" row={row} save={save} />
            <EditField label="gold answer" field="answer_final" row={row} save={save} long />
            <EditField label="PDF page" field="page_final" row={row} save={save} />
          </>
        ) : null}
        <EditField label="note" field="note" row={row} save={save} />
      </div>
      <div>
        <PageImg title={row.doc_title} page={page} />
      </div>
    </div>
  );
}

function EditField({
  label,
  field,
  row,
  save,
  long,
}: {
  label: string;
  field: string;
  row: LabelRow;
  save: (v: Record<string, string>) => void;
  long?: boolean;
}) {
  const onBlur = (v: string) => v !== row[field] && save({ [field]: v });
  return (
    <label className="muted" style={{ display: "block" }}>
      {label}{" "}
      {long ? (
        <textarea
          defaultValue={row[field]}
          onBlur={(e) => onBlur(e.target.value)}
          rows={4}
          style={{ width: "100%" }}
        />
      ) : (
        <input
          defaultValue={row[field]}
          onBlur={(e) => onBlur(e.target.value)}
          style={{ width: "100%" }}
        />
      )}
    </label>
  );
}

function PageImg({ title, page }: { title: string; page: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const n = useMemo(() => parseInt(page, 10), [page]);
  useEffect(() => {
    setUrl(null);
    setErr(null);
    if (!n) return;
    api.labelPage(title, n).then(
      (p) => setUrl(api.image(p.image_url)),
      (e: Error) => setErr(e.message),
    );
  }, [title, n]);
  if (!n) return <p className="muted">No page given.</p>;
  if (err) return <p className="error">{err}</p>;
  if (!url) return <p className="muted">Loading page…</p>;
  return <img src={url} alt={`${title} page ${n}`} className="label-page" />;
}

/** The same value in each unit a filing may print it in, so it can be matched at a glance. */
function Units({ value, scale }: { value: string; scale: string }) {
  const v = parseFloat(value);
  const s = parseFloat(scale);
  if (!value || Number.isNaN(v) || Number.isNaN(s) || s === 1) return null;
  const full = v * s;
  const fmt = (x: number) => x.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return (
    <div className="muted">
      = {fmt(full / 1e6)} in millions · {fmt(full / 1e3)} in thousands · {fmt(full)} in dollars
    </div>
  );
}
