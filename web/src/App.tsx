import { Link, Route, Routes } from "react-router-dom";
import { RoleSwitcher } from "./components/RoleSwitcher";
import { Chat } from "./pages/Chat";
import { EvidenceView } from "./pages/EvidenceView";
import { Label } from "./pages/Label";
import { Metrics } from "./pages/Metrics";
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
        <Link to="/chat">ask</Link>
        <Link to="/metrics">metrics</Link>
        <RoleSwitcher />
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Watchlist />} />
          <Route path="/reports/:docId" element={<Report />} />
          <Route path="/changes/:changeId" element={<EvidenceView />} />
          <Route path="/chat" element={<Chat />} />
          <Route path="/metrics" element={<Metrics />} />
          <Route path="/label" element={<Label />} />
          <Route path="*" element={<p>Not found. <Link to="/">Back to the watchlist</Link></p>} />
        </Routes>
      </main>
    </>
  );
}
