import { useCallback, useEffect, useState } from "react";
import { FileText, Headphones, LayoutGrid, ReceiptText } from "lucide-react";
import { api } from "./api";
import { CallLedgerPage } from "./pages/CallLedgerPage";
import { NegotiationDeskPage } from "./pages/NegotiationDeskPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PolicyVaultPage } from "./pages/PolicyVaultPage";
import type { DisputeCase, HealthStatus, PresetScenario } from "./types";

type NavPage = "overview" | "vault" | "desk" | "ledger";

export function App() {
  const [page, setPage] = useState<NavPage>("overview");
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [cases, setCases] = useState<DisputeCase[]>([]);
  const [presets, setPresets] = useState<PresetScenario[]>([]);
  const [activeCaseId, setActiveCaseId] = useState<string>("");

  const refreshAll = useCallback(async () => {
    const [h, c, p] = await Promise.all([api.health(), api.listCases(), api.presets()]);
    setHealth(h);
    setCases(c);
    setPresets(p);
    setActiveCaseId((prev) => prev || c[0]?.case_id || "");
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  function openDesk(caseId: string) {
    setActiveCaseId(caseId);
    setPage("desk");
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">advocate.call</div>
          <div className="brand-sub">Voice Negotiation OS</div>
        </div>

        <div className="nav-label">Workspace</div>
        <nav className="nav-list">
          <button
            className={`nav-item ${page === "overview" ? "active" : ""}`}
            onClick={() => setPage("overview")}
          >
            <LayoutGrid size={16} /> Overview
          </button>
          <button
            className={`nav-item ${page === "vault" ? "active" : ""}`}
            onClick={() => setPage("vault")}
          >
            <FileText size={16} /> Policy vault
          </button>
          <button
            className={`nav-item ${page === "desk" ? "active" : ""}`}
            onClick={() => setPage("desk")}
          >
            <Headphones size={16} /> Negotiation desk
          </button>
          <button
            className={`nav-item ${page === "ledger" ? "active" : ""}`}
            onClick={() => setPage("ledger")}
          >
            <ReceiptText size={16} /> Call ledger
          </button>
        </nav>

        <div className="sidebar-footer">
          <div>Track 1 · Twilio Voice AI</div>
          <div className="mono" style={{ marginTop: 4 }}>
            LLM: {health?.llm_provider || "mock"}
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-meta">
            CONVERSATION RELAY · SPOKEN-PREFIX BARGE-IN · PIN SETTLEMENT GUARD
          </div>
          <div className="topbar-right">
            <span className={`pill ${health?.twilio_configured ? "green" : "amber"}`}>
              {health?.twilio_configured ? "Twilio Live Ready" : "Simulator Mode (Add .env Keys)"}
            </span>
          </div>
        </header>

        {page === "overview" && (
          <OverviewPage
            cases={cases}
            presets={presets}
            onOpenDesk={openDesk}
            onRefresh={refreshAll}
          />
        )}
        {page === "vault" && (
          <PolicyVaultPage
            cases={cases}
            activeCaseId={activeCaseId}
            onSelectCase={setActiveCaseId}
          />
        )}
        {page === "desk" && (
          <NegotiationDeskPage caseId={activeCaseId} presets={presets} />
        )}
        {page === "ledger" && <CallLedgerPage />}
      </div>
    </div>
  );
}

export default App;
