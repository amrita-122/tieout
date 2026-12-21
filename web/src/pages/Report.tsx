import { Link, useParams } from "react-router-dom";
import { api, type ChangeLine } from "../api";
import { useAsync } from "../components/useAsync";
import { STATUS_LABEL, TYPE_LABEL, conceptLabel, money, pct } from "../format";

const ORDER = ["numeric", "restatement", "risk_added", "risk_removed", "risk_changed"];

function Line({ c }: { c: ChangeLine }) {
  const numeric = c.change_type === "numeric" || c.change_type === "restatement";
  return (
    <li className="line">
      <span className={`badge badge-${c.status}`} title={STATUS_LABEL[c.status] ?? c.status}>
        {c.badge}
      </span>
      <Link to={`/changes/${c.id}`} className="line-main">
        {numeric ? (
          <>
            <span className="concept">{conceptLabel(c.concept_or_item)}</span>
            <span className="values">
              {money(c.old_value, c.unit)} → {money(c.new_value, c.unit)}
            </span>
            <span className={`pct ${Number(c.pct_change) < 0 ? "down" : "up"}`}>{pct(c.pct_change)}</span>
          </>
        ) : (
          <span className="concept">{c.concept_or_item}</span>
        )}
      </Link>
    </li>
  );
}

export function Report() {
  const { docId } = useParams();
  const { data, error, loading } = useAsync(() => api.report(Number(docId)), [docId]);
  if (loading) return <p className="muted">Loading report…</p>;
  if (error || !data) return <p className="error">Could not load the report: {error}</p>;
  const groups = ORDER.map((t) => [t, data.changes.filter((c) => c.change_type === t)] as const);
  return (
    <section>
      <p className="crumbs">
        <Link to="/">Watchlist</Link> / {data.entity}
      </p>
      <h1>
        {data.entity}: {data.document.doc_type} {data.document.fiscal_period}
      </h1>
      <p className="muted">
        Changes since {data.previous ? `${data.previous.doc_type} ${data.previous.fiscal_period}` : "—"}.
        Numbers are computed from XBRL facts by code. Badges: ✓ verified · ⚠ unverified · — unexplained · ·
        not explained yet.
      </p>
      {data.changes.length === 0 && <p>No material changes found.</p>}
      {groups.map(([t, cs]) =>
        cs.length ? (
          <div key={t} className="group">
            <h2>
              {TYPE_LABEL[t]} <span className="muted">({cs.length})</span>
            </h2>
            <ul className="lines">
              {cs.map((c) => (
                <Line key={c.id} c={c} />
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </section>
  );
}
