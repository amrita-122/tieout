import { useEffect, useState } from "react";
import { api, type MetricsSnapshot } from "../api";

const pct = (x: number | null) => (x == null ? "–" : `${(x * 100).toFixed(1)}%`);
const sec = (x: number | null) =>
  x == null ? "–" : x < 1 ? `${(x * 1000).toFixed(0)} ms` : `${x.toFixed(1)} s`;
const usd = (x: number | null) => (x == null ? "–" : `$${x.toFixed(4)}`);

/** Live metrics of the API process (GET /metrics), since the server started. */
export function Metrics() {
  const [m, setM] = useState<MetricsSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const load = () => api.metrics().then(setM, (e: Error) => setError(e.message));
    load();
    const t = window.setInterval(load, 10_000);
    return () => window.clearInterval(t);
  }, []);
  if (error) return <p className="error">{error}</p>;
  if (!m) return <p className="muted">Loading…</p>;
  const a = m.ask;
  const tiles: [string, string][] = [
    ["Questions", String(a.total)],
    ["Cost / question", usd(a.cost_usd_per_question)],
    ["Total cost", usd(a.cost_usd_total)],
    ["Latency p50", sec(a.latency_p50_s)],
    ["Latency p95", sec(a.latency_p95_s)],
    ["Cache hit rate", pct(a.cache_hit_rate)],
    ["Abstained", pct(a.abstention_rate)],
    ["Refused", pct(a.refusal_rate)],
  ];
  const routes = Object.keys(m.latency_p50_s).sort();
  return (
    <>
      <h1>Metrics</h1>
      <p className="muted">This API process, since it started. Refreshes every 10 s.</p>
      <div className="tiles">
        {tiles.map(([k, v]) => (
          <div key={k} className="tile">
            <div className="muted">{k}</div>
            <div className="tile-value">{v}</div>
          </div>
        ))}
      </div>
      <h2>Routes</h2>
      <table className="grid">
        <thead>
          <tr>
            <th>Route</th>
            <th>p50</th>
            <th>p95</th>
          </tr>
        </thead>
        <tbody>
          {routes.map((r) => (
            <tr key={r}>
              <td>{r}</td>
              <td>{sec(m.latency_p50_s[r])}</td>
              <td>{sec(m.latency_p95_s[r])}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
