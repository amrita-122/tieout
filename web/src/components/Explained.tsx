import { segments } from "../sanitize";

/** Model text as plain text + citation chips; never HTML (see sanitize.ts). */
export function Explained({
  text,
  onCite,
  active,
}: {
  text: string | null;
  onCite?: (id: string) => void;
  active?: string | null;
}) {
  return (
    <>
      {segments(text).map((s, i) => {
        if (s.kind === "cite")
          return (
            <button
              key={i}
              type="button"
              className={`cite ${active === s.value ? "cite-active" : ""}`}
              onClick={() => onCite?.(s.value)}
              title={`Show ${s.value}`}
            >
              {s.value}
            </button>
          );
        if (s.kind === "warn")
          return (
            <span key={i} className="warn" title="Could not be verified">
              ⚠
            </span>
          );
        return <span key={i}>{s.value}</span>;
      })}
    </>
  );
}
