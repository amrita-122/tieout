import type { Claim } from "../api";
import { Explained } from "./Explained";

const CLAIM_LABEL: Record<string, string> = {
  verified: "✓ verified",
  corrected: "✓ corrected to the filed value",
  unverified: "⚠ could not be checked",
  unsupported: "⚠ not supported by the cited text",
  reasoning: "reasoning, not from the filings", // ADR 0027
  removed: "removed",
};

/** Each claim of an answer with the verifier's result. */
export function Claims({ claims, onCite }: { claims: Claim[]; onCite?: (id: string) => void }) {
  if (claims.length === 0) return null;
  return (
    <ul className="claims">
      {claims.map((cl, i) => (
        <li key={i} className={`claim claim-${cl.status}`}>
          <span className="claim-status">{CLAIM_LABEL[cl.status] ?? cl.status}</span>
          <span className="claim-text">
            <Explained text={cl.corrected_text ?? cl.text} onCite={onCite} />
          </span>
        </li>
      ))}
    </ul>
  );
}
