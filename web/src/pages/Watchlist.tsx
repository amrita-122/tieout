import { Link } from "react-router-dom";
import { api } from "../api";
import { useAsync } from "../components/useAsync";

export function Watchlist() {
  const { data, error, loading } = useAsync(api.entities, []);
  if (loading) return <p className="muted">Loading watchlist…</p>;
  if (error) return <p className="error">Could not load the watchlist: {error}</p>;
  const rows = data ?? [];
  const withReport = rows.filter((e) => e.latest_filing?.has_report);
  const without = rows.filter((e) => !e.latest_filing?.has_report);
  return (
    <section>
      <h1>Watchlist</h1>
      <p className="muted">
        Tracked companies, their latest filing with a change report, and how many changes it flags.
      </p>
      <table className="grid">
        <thead>
          <tr>
            <th>Company</th>
            <th>Latest report</th>
            <th>Period end</th>
            <th className="num">Flagged changes</th>
          </tr>
        </thead>
        <tbody>
          {withReport.map((e) => (
            <tr key={e.id}>
              <td>
                <strong>{e.name}</strong> {e.ticker && <span className="muted">{e.ticker}</span>}
              </td>
              <td>
                <Link to={`/reports/${e.latest_filing!.id}`}>
                  {e.latest_filing!.doc_type} {e.latest_filing!.fiscal_period}
                </Link>
              </td>
              <td>{e.latest_filing!.period_end}</td>
              <td className="num">{e.flagged_changes}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {without.length > 0 && (
        <details className="later">
          <summary>
            {without.length} more companies: no comparable earlier filing in the corpus yet
          </summary>
          <p className="muted">{without.map((e) => e.name).join(", ")}</p>
        </details>
      )}
    </section>
  );
}
