import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type PageRef } from "../api";
import { Explained } from "../components/Explained";
import { PageView } from "../components/PageView";
import { useAsync } from "../components/useAsync";
import { STATUS_LABEL, TYPE_LABEL, conceptLabel, money, pct } from "../format";
import { safeLink } from "../sanitize";

const CLAIM_LABEL: Record<string, string> = {
  verified: "✓ verified",
  corrected: "✓ corrected to the filed value",
  unverified: "⚠ could not be checked",
  unsupported: "⚠ not supported by the cited text",
  reasoning: "reasoning, not from the filings", // ADR 0027
  removed: "removed",
};

export function EvidenceView() {
  const { changeId } = useParams();
  const { data, error, loading } = useAsync(() => api.evidence(Number(changeId)), [changeId]);
  const [cited, setCited] = useState<{ id: string; page: PageRef } | null>(null);
  if (loading) return <p className="muted">Loading evidence…</p>;
  if (error || !data) return <p className="error">Could not load the evidence: {error}</p>;
  const c = data.change;
  const numeric = c.change_type === "numeric" || c.change_type === "restatement";

  const showCite = async (id: string) => {
    const cit = data.citations.find((x) => x.id === id);
    if (!cit?.page_id) return; // F#/K# ids point at the facts table below
    const page = await api.page(cit.page_id);
    setCited({ id, page: { ...page, boxes: cit.boxes } });
  };
  const src = safeLink(data.new_document.source_url);

  return (
    <section>
      <p className="crumbs">
        <Link to="/">Watchlist</Link> / <Link to={`/reports/${data.new_document.id}`}>{data.entity}</Link> /
        evidence
      </p>
      <h1>
        <span className={`badge badge-${c.status}`}>{c.badge}</span>{" "}
        {numeric ? conceptLabel(c.concept_or_item) : TYPE_LABEL[c.change_type]}
      </h1>
      {numeric ? (
        <p className="headline">
          {money(c.old_value, c.unit)} → {money(c.new_value, c.unit)}{" "}
          <span className={`pct ${Number(c.pct_change) < 0 ? "down" : "up"}`}>{pct(c.pct_change)}</span>
          <span className="muted">
            {" "}
            · {TYPE_LABEL[c.change_type]} · {data.old_document?.fiscal_period} → {data.new_document.fiscal_period}
          </span>
        </p>
      ) : (
        <p className="headline">{c.concept_or_item}</p>
      )}

      <div className="explain">
        <h2>Why it changed</h2>
        {data.explanation ? (
          <p>
            <Explained text={data.explanation} onCite={showCite} active={cited?.id} />
          </p>
        ) : (
          <p className="muted">{STATUS_LABEL[c.status] ?? c.status}.</p>
        )}
        {data.claims.length > 0 && (
          <ul className="claims">
            {data.claims.map((cl, i) => (
              <li key={i} className={`claim claim-${cl.status}`}>
                <span className="claim-status">{CLAIM_LABEL[cl.status] ?? cl.status}</span>
                <span className="claim-text">
                  <Explained text={cl.corrected_text ?? cl.text} onCite={showCite} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="pages">
        <PageView page={data.old_page} label={`Before · ${data.old_document?.title ?? ""}`} />
        <PageView page={data.new_page} label={`After · ${data.new_document.title}`} />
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

      {(data.facts.length > 0 || data.calculations.length > 0) && (
        <div className="facts">
          <h2>Facts and calculations (computed by code)</h2>
          <table className="grid">
            <tbody>
              {data.facts.map((f) => (
                <tr key={f.id}>
                  <td className="mono">{f.id}</td>
                  <td>
                    {conceptLabel(f.concept)} {f.period}
                  </td>
                  <td className="num">{money(f.value, f.unit)}</td>
                  <td className="muted mono">
                    {f.tag} · {f.accession_no}
                  </td>
                </tr>
              ))}
              {data.calculations.map((k) => (
                <tr key={k.id}>
                  <td className="mono">{k.id}</td>
                  <td colSpan={3} className="mono">
                    {k.formula}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {src && (
        <p className="muted">
          Source filing:{" "}
          <a href={src} rel="noreferrer noopener" target="_blank">
            {src}
          </a>
        </p>
      )}
    </section>
  );
}
