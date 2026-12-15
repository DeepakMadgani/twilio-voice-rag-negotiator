import { useEffect, useState } from "react";
import { api } from "../api";
import type { DisputeCase, SmsReceipt } from "../types";

export function CallLedgerPage() {
  const [cases, setCases] = useState<DisputeCase[]>([]);
  const [receipts, setReceipts] = useState<SmsReceipt[]>([]);

  useEffect(() => {
    api.ledger().then((res) => {
      setCases(res.cases);
      setReceipts(res.receipts);
    });
  }, []);

  return (
    <div className="page-wrap">
      <div className="page-kicker">AUDIT & COMMUNICATIONS</div>
      <h1 className="page-title">Call ledger.</h1>
      <p className="page-subtitle">
        Every approved settlement, redacted audit record, and Twilio SMS confirmation receipt.
      </p>

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="card-title">Twilio SMS delivery receipts</div>
        <p className="card-sub">Sent automatically only after 4-digit PIN authorization.</p>
        {receipts.length === 0 ? (
          <div style={{ fontSize: 13.5, color: "var(--ink-muted)" }}>
            No SMS receipts yet. Approve a settlement inside the Negotiation Desk to generate one.
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>SMS SID</th>
                <th>Case</th>
                <th>Recipient</th>
                <th>Status</th>
                <th>Message Body</th>
                <th>Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {receipts.map((r) => (
                <tr key={r.id}>
                  <td className="mono" style={{ fontSize: 12 }}>{r.sid}</td>
                  <td className="mono" style={{ fontSize: 12 }}>{r.case_id}</td>
                  <td className="mono" style={{ fontSize: 12 }}>{r.recipient}</td>
                  <td>
                    <span className="pill green">{r.status}</span>
                  </td>
                  <td style={{ fontSize: 12.5, maxWidth: 420 }}>{r.body}</td>
                  <td className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>{r.created_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <div className="card-title">Case outcome ledger</div>
        <table className="table">
          <thead>
            <tr>
              <th>Case ID</th>
              <th>Provider</th>
              <th>Call SID</th>
              <th>Proposed</th>
              <th>Guard Status</th>
            </tr>
          </thead>
          <tbody>
            {cases.map((c) => (
              <tr key={c.case_id}>
                <td className="mono" style={{ fontSize: 12 }}>{c.case_id}</td>
                <td>{c.provider}</td>
                <td className="mono" style={{ fontSize: 12 }}>{c.call_sid || "—"}</td>
                <td className="mono">{c.proposed_amount ? `$${c.proposed_amount.toFixed(2)}` : "—"}</td>
                <td>
                  <span className={`pill ${c.settlement_status === "approved" ? "green" : ""}`}>
                    {c.settlement_status}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
