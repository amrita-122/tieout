import type { Evidence } from "../api";
import { conceptLabel, money } from "../format";

/** XBRL facts [F#] and calculations [K#] behind an answer; `active` marks a clicked id. */
export function Facts({
  facts,
  calculations,
  active,
}: Pick<Evidence, "facts" | "calculations"> & { active?: string | null }) {
  if (facts.length === 0 && calculations.length === 0) return null;
  const cls = (id: string) => (id === active ? "row-active" : undefined);
  return (
    <div className="facts">
      <h2>Facts and calculations (computed by code)</h2>
      <table className="grid">
        <tbody>
          {facts.map((f) => (
            <tr key={f.id} className={cls(f.id)}>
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
          {calculations.map((k) => (
            <tr key={k.id} className={cls(k.id)}>
              <td className="mono">{k.id}</td>
              <td colSpan={3} className="mono">
                {k.formula}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
