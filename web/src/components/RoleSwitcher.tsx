import { useEffect, useState } from "react";
import { api, type SessionInfo } from "../api";

/** Demo roles (ADR 0044). The server signs the role into a cookie and maps it to ACL
 *  scopes; this control only asks for a role. The page reloads so every view refetches. */
export function RoleSwitcher() {
  const [info, setInfo] = useState<SessionInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.session().then(setInfo, (e: Error) => setError(e.message));
  }, []);
  if (error) return <span className="error">{error}</span>;
  if (!info) return null;
  if (!info.switching) return <span className="muted">role: {info.role}</span>;
  return (
    <label className="muted role">
      role{" "}
      <select
        value={info.role}
        onChange={(e) =>
          api.setRole(e.target.value).then(
            () => window.location.reload(),
            (err: Error) => setError(err.message),
          )
        }
      >
        {info.roles.map((r) => (
          <option key={r} value={r}>
            {r}
          </option>
        ))}
      </select>
    </label>
  );
}
