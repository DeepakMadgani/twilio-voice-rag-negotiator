import { useState } from "react";
import { ArrowRight, Plus } from "lucide-react";
import { api } from "../api";
import type { DisputeCase, PresetScenario } from "../types";

interface Props {
  cases: DisputeCase[];
  presets: PresetScenario[];
  onOpenDesk: (caseId: string) => void;
  onRefresh: () => Promise<void>;
}

export function OverviewPage({ cases, presets, onOpenDesk, onRefresh }: Props) {
  const [creating, setCreating] = useState(false);
  const [showCustom, setShowCustom] = useState(false);
  const [title, setTitle] = useState("");
  const [provider, setProvider] = useState("");
  const [goal, setGoal] = useState("");
  const [targetAmount, setTargetAmount] = useState("50");
  const [policyText, setPolicyText] = useState("");

  const settledCases = cases.filter((c) => c.settlement_status === "approved");
  const totalRecovered = settledCases.reduce(
    (sum, c) => sum + (c.proposed_amount ?? c.target_amount),
    0
  );
  const pendingGuards = cases.filter((c) => c.settlement_status === "pending").length;

  async function launchPreset(presetId: string) {
    setCreating(true);
    try {
      const created = await api.createCase({ preset_id: presetId });
      await onRefresh();
      onOpenDesk(created.case_id);
    } finally {
      setCreating(false);
    }
  }

  async function submitCustom(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !goal.trim()) return;
    setCreating(true);
    try {
      const created = await api.createCase({
        title,
        provider: provider || "Service Provider",
        goal,
        target_amount: Number(targetAmount) || 50,
        policy_title: `${provider || "Custom"} Agreement`,
        policy_text:
          policyText.trim() ||
          "§1.1 General Billing Terms: Verified billing errors or duplicate charges qualify for a full refund.",
      });
      setShowCustom(false);
      setTitle("");
      setProvider("");
      setGoal("");
      setPolicyText("");
      await onRefresh();
      onOpenDesk(created.case_id);
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="page-wrap">
      <div className="row-between">
        <div>
          <div className="page-kicker">MISSION CONTROL</div>
          <h1 className="page-title">Dispute overview.</h1>
          <p className="page-subtitle">
            Dispatch an outbound voice advocate grounded in contract clauses, steer live, and authorize settlements by PIN.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => setShowCustom((v) => !v)}>
          <Plus size={15} />
          New custom case
        </button>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Active Cases</div>
          <div className="kpi-value">{cases.length}</div>
          <div className="kpi-foot">Indexed in SQLite ledger</div>
        </div>
        <div className="card">
          <div className="kpi-label">Settled Claims</div>
          <div className="kpi-value">{settledCases.length}</div>
          <div className="kpi-foot">Human PIN verified</div>
        </div>
        <div className="card">
          <div className="kpi-label">Recovered Value</div>
          <div className="kpi-value">${totalRecovered.toFixed(0)}</div>
          <div className="kpi-foot">Confirmed via SMS receipt</div>
        </div>
        <div className="card">
          <div className="kpi-label">Guardrail Queue</div>
          <div className="kpi-value">{pendingGuards}</div>
          <div className="kpi-foot">Awaiting operator PIN</div>
        </div>
      </div>

      {showCustom && (
        <form className="card stack-sm" style={{ marginBottom: 20 }} onSubmit={submitCustom}>
          <div className="card-title">Create custom dispute case</div>
          <div className="two-col">
            <input
              className="input"
              placeholder="Case title (e.g. Gym membership cancellation fee)"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
            <input
              className="input"
              placeholder="Provider name (e.g. Metro Fitness)"
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
            />
          </div>
          <div className="two-col">
            <input
              className="input"
              placeholder="Target outcome (e.g. Waive $60 early termination fee)"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              required
            />
            <input
              className="input mono"
              type="number"
              min="1"
              placeholder="Target amount ($)"
              value={targetAmount}
              onChange={(e) => setTargetAmount(e.target.value)}
            />
          </div>
          <textarea
            className="textarea"
            rows={3}
            placeholder="Paste contract clauses (e.g. §2.1 Cancellation Notice: ...)"
            value={policyText}
            onChange={(e) => setPolicyText(e.target.value)}
          />
          <div style={{ display: "flex", gap: 10 }}>
            <button className="btn btn-primary" type="submit" disabled={creating}>
              Create & open desk
            </button>
            <button className="btn" type="button" onClick={() => setShowCustom(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="card-title">Judge quick-start presets</div>
        <p className="card-sub">
          Pre-loaded disputes with real indexed contract sections so you can test a live voice call in one click.
        </p>
        <div className="preset-grid" style={{ marginBottom: 0 }}>
          {presets.map((p) => (
            <div className="preset-card" key={p.id}>
              <div>
                <div className="pill" style={{ marginBottom: 8 }}>{p.category}</div>
                <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 6 }}>{p.title}</div>
                <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.45 }}>
                  {p.goal}
                </div>
              </div>
              <div className="row-between">
                <span className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                  Target ${p.target_amount}
                </span>
                <button
                  className="btn btn-sm btn-primary"
                  disabled={creating}
                  onClick={() => launchPreset(p.id)}
                >
                  Launch <ArrowRight size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="card">
        <div className="card-title">Recent dispute queue</div>
        <p className="card-sub">Select any case to inspect live RAG clauses, transcripts, or place a test call.</p>
        <table className="table">
          <thead>
            <tr>
              <th>Case ID</th>
              <th>Dispute</th>
              <th>Provider</th>
              <th>Target</th>
              <th>Settlement</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {cases.map((c) => (
              <tr key={c.case_id}>
                <td className="mono" style={{ fontSize: 12.5 }}>{c.case_id}</td>
                <td style={{ fontWeight: 500 }}>{c.title}</td>
                <td style={{ color: "var(--ink-secondary)" }}>{c.provider}</td>
                <td className="mono">${c.target_amount.toFixed(0)}</td>
                <td>
                  <span
                    className={`pill ${
                      c.settlement_status === "approved"
                        ? "green"
                        : c.settlement_status === "pending"
                        ? "amber"
                        : c.settlement_status === "rejected"
                        ? "red"
                        : ""
                    }`}
                  >
                    {c.settlement_status === "none" ? c.status : c.settlement_status}
                  </span>
                </td>
                <td style={{ textAlign: "right" }}>
                  <button className="btn btn-sm" onClick={() => onOpenDesk(c.case_id)}>
                    Open desk
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
