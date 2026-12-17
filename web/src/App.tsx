import { Link, Route, Routes } from "react-router-dom";
import { RoleSwitcher } from "./components/RoleSwitcher";
import { EvidenceView } from "./pages/EvidenceView";
import { Report } from "./pages/Report";
import { Watchlist } from "./pages/Watchlist";

export function App() {
  return (
    <>
      <header className="top">
        <Link to="/" className="brand">
          TieOut
        </Link>
        <span className="muted">verified filing change monitor</span>
        <span className="spacer" />
        <RoleSwitcher />
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Watchlist />} />
          <Route path="/reports/:docId" element={<Report />} />
          <Route path="/changes/:changeId" element={<EvidenceView />} />
          <Route path="*" element={<p>Not found. <Link to="/">Back to the watchlist</Link></p>} />
        </Routes>
      </main>
    </>
  );
}
